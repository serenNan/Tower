"""Claude Code 会把多行输入包成 <pasted_content id=…>：直发信封被包住时照样认出，用户自己的消息只去壳。

夹具取自真实 transcript（2026-11-19 组长会话）：包装前有两个换行、后有一个换行，id 每个会话固定一个。
"""
import json
import unittest

import tests.test_mirror_sessions as S
import tower_plugins.live_progress.mirror_todo_tail as tail
from tower_plugins.messages import say as say

REAL_WRAPPED = (
    '\n\n<pasted_content id="2bc7">\n来自 E Tower 整体完善任务书执行（w3J:pZ5）：\n'
    '审核完成（独立审核 #2）：结论「需改」，2 条必改：①宽屏右栏 Codex 页签内容不在可滚半区里会被裁\n'
    '— 回复：python3 ~/Projects/Tower/msg.py say w3J:pZ5 "<正文>"\n</pasted_content id="2bc7">\n')
REAL_BODY = "审核完成（独立审核 #2）：结论「需改」，2 条必改：①宽屏右栏 Codex 页签内容不在可滚半区里会被裁"
REAL_USER = ('\n\n<pasted_content id="2bc7">\n我要的不是整个项目的进度，而是当前会话的终极目标。\n\n'
             '再比如会话K，也就是番茄钟那个。\n</pasted_content id="2bc7">\n')


def wrap(inner, pid="2bc7"):
    return f'<pasted_content id="{pid}">\n{inner}\n</pasted_content id="{pid}">'


class ParseWrappedEnvelopeTest(unittest.TestCase):
    def test_real_wrapped_envelope_is_parsed(self):
        self.assertEqual(say.parse_envelope(REAL_WRAPPED),
                         {"name": "E Tower 整体完善任务书执行", "pane": "w3J:pZ5", "body": REAL_BODY})

    def test_any_paste_id_and_no_surrounding_whitespace(self):
        inner = say.envelope("组长", "干活", "w3J:pW7")
        for pid in ("0f05", "a", "ABCD12"):
            with self.subTest(pid=pid):
                self.assertEqual(say.parse_envelope(wrap(inner, pid)), {"name": "组长", "pane": "w3J:pW7", "body": "干活"})

    def test_wrapped_plain_text_is_not_an_envelope(self):
        """用户自己粘贴的内容（含恰好以「来自」开头但抬头不全的）仍是用户输入。"""
        for inner in ("我要的不是整个项目的进度\n第二行", "来自 组长：这句没有换行\n"):
            with self.subTest(inner=inner):
                self.assertIsNone(say.parse_envelope(wrap(inner)))

    def test_mismatched_or_unclosed_wrapper_is_left_alone(self):
        inner = say.envelope("组长", "干活", "w3J:pW7")
        for text in (f'<pasted_content id="1">\n{inner}\n</pasted_content id="2">',
                     f'<pasted_content id="1">\n{inner}',
                     f'前言<pasted_content id="1">\n{inner}\n</pasted_content id="1">'):
            with self.subTest(text=text[:30]):
                self.assertIsNone(say.parse_envelope(text))


class UnwrapPasteTest(unittest.TestCase):
    def test_strips_only_a_whole_message_wrapper(self):
        self.assertEqual(say.unwrap_paste(REAL_USER),
                         "我要的不是整个项目的进度，而是当前会话的终极目标。\n\n再比如会话K，也就是番茄钟那个。")
        self.assertEqual(say.unwrap_paste("没有包装"), "没有包装")
        self.assertEqual(say.unwrap_paste("提到 <pasted_content 字样"), "提到 <pasted_content 字样")
        self.assertIsNone(say.unwrap_paste(None))

    def test_image_markers_before_the_wrapper_stay(self):
        self.assertEqual(say.unwrap_paste("[Image #9]\n\n" + wrap("第一行\n第二行")), "[Image #9]\n\n第一行\n第二行")

    def test_attachment_tail_inside_wrapper_stays(self):
        self.assertEqual(say.unwrap_paste(wrap("看图\n[附 1 个文件]\n/tmp/a.png")), "看图\n[附 1 个文件]\n/tmp/a.png")


class MultiShellTest(unittest.TestCase):
    """真实 transcript 里偶有一条含两个壳（同 id）：逐个去壳按序拼接；壳外有字就整条不动。"""

    def test_two_shells_same_id_are_both_stripped(self):
        self.assertEqual(say.unwrap_paste(wrap("A") + "\n" + wrap("B")), "A\nB")

    def test_two_shells_different_ids_are_both_stripped(self):
        self.assertEqual(say.unwrap_paste(wrap("A", "4a36") + "\n\n" + wrap("B", "9c1d")), "A\nB")

    def test_image_marker_stays_before_first_shell(self):
        self.assertEqual(say.unwrap_paste("[Image #2]\n" + wrap("A") + "\n" + wrap("B")), "[Image #2]\nA\nB")

    def test_text_outside_the_shells_leaves_message_untouched(self):
        for text in (wrap("A") + "\n中间有字\n" + wrap("B"), wrap("A") + "\n" + wrap("B") + "\n尾字",
                     "前言" + wrap("A") + "\n" + wrap("B")):
            with self.subTest(text=text[-12:]):
                self.assertEqual(say.unwrap_paste(text), text)

    def test_multi_shell_is_never_an_envelope(self):
        env = say.envelope("组长", "干活", "w3J:pW7")
        for text in (wrap(env) + "\n" + wrap(env), wrap(env, "a") + "\n" + wrap("补充", "b"), wrap("补充") + "\n" + wrap(env)):
            with self.subTest(text=text[:20]):
                self.assertIsNone(say.parse_envelope(text))

    def test_multi_shell_message_is_me_on_the_board(self):
        env = say.envelope("组长", "干活", "w3J:pW7")
        ms = parsed(wrap(env) + "\n" + wrap(env))
        self.assertEqual([m[0] for m in ms], ["me"])
        self.assertNotIn("pasted_content", ms[0][2])

    def test_multi_shell_message_is_human_input(self):
        env = say.envelope("组长", "干活", "w3J:pW7")
        row = {"type": "user", "timestamp": "2026-11-19T12:26:04.218Z",
               "message": {"role": "user", "content": wrap(env) + "\n" + wrap(env)}}
        self.assertTrue(tail._human(row))


class WrappedEnvelopeNeedsReplyLineTest(unittest.TestCase):
    """整条粘贴别人的直发消息（没有本工具加的回复行）不能被当成 agent 消息；不带壳的规则不变。"""

    PASTED = "来自 组长（w3J:pW7）：\n干活\n还有一行"

    def test_wrapped_pane_envelope_without_reply_line_is_not_an_envelope(self):
        self.assertIsNone(say.parse_envelope(wrap(self.PASTED)))

    def test_wrapped_pane_envelope_with_reply_line_is_still_parsed(self):
        self.assertEqual(say.parse_envelope(wrap(say.envelope("组长", "干活", "w3J:pW7"))),
                         {"name": "组长", "pane": "w3J:pW7", "body": "干活"})

    def test_wrapped_paneless_envelope_still_parsed(self):
        self.assertEqual(say.parse_envelope(wrap(say.envelope("未知会话", "正文\n第二行"))),
                         {"name": "未知会话", "pane": "", "body": "正文\n第二行"})

    def test_bare_envelope_rule_unchanged(self):
        self.assertEqual(say.parse_envelope(self.PASTED), {"name": "组长", "pane": "w3J:pW7", "body": "干活\n还有一行"})

    def test_board_and_human_input_treat_pasted_foreign_message_as_user(self):
        ms = parsed(wrap(self.PASTED))
        self.assertEqual([(m[0], m[2]) for m in ms], [("me", self.PASTED)])
        row = {"type": "user", "timestamp": "2026-11-19T12:26:04.218Z", "message": {"role": "user", "content": wrap(self.PASTED)}}
        self.assertTrue(tail._human(row))


def parsed(*contents):
    return S.ms._parse([S.user(c) for c in contents], tools=False)


class BoardClassifyTest(unittest.TestCase):
    def test_wrapped_envelope_is_peer_not_you(self):
        ms = parsed(REAL_WRAPPED)
        self.assertEqual(len(ms), 1)
        self.assertEqual((ms[0][0], ms[0][1], ms[0][2], ms[0][5]),
                         ("peer", "E Tower 整体完善任务书执行", REAL_BODY, "w3J:pZ5"))


class UserPasteShellTest(unittest.TestCase):
    """用户自己的多行消息被包成粘贴：看板只显示里面的正文，仍是「你」，计入历史/上一问/预览。"""

    def test_wrapped_user_message_shows_inner_text_as_me(self):
        ms = parsed(REAL_USER)
        self.assertEqual([(m[0], m[2]) for m in ms],
                         [("me", "我要的不是整个项目的进度，而是当前会话的终极目标。\n\n再比如会话K，也就是番茄钟那个。")])

    def test_wrapped_user_message_with_image_marker_keeps_marker_out_of_the_shell(self):
        ms = parsed("[Image #9]\n\n" + wrap("看这张图\n第二行"))
        self.assertEqual(ms[0][0], "me")
        self.assertNotIn("pasted_content", ms[0][2])
        self.assertIn("看这张图\n第二行", ms[0][2])

    def test_wrapped_user_text_that_only_looks_like_an_envelope_stays_me(self):
        ms = parsed(wrap("来自 客户：这句没有换行\n第二行"))
        self.assertEqual([(m[0], m[2]) for m in ms], [("me", "来自 客户：这句没有换行\n第二行")])

    def test_history_uses_unwrapped_text(self):
        from tower_app.features.web.chat import mirror_hist
        self.assertEqual(mirror_hist.texts(parsed(REAL_USER, "你好")),
                         ["我要的不是整个项目的进度，而是当前会话的终极目标。\n\n再比如会话K，也就是番茄钟那个。", "你好"])


class HumanInputTest(unittest.TestCase):
    """待办卡隐藏、本轮起点只认真人输入：直发信封（包不包都一样）不是人打的字。"""

    def row(self, content):
        return {"type": "user", "timestamp": "2026-11-19T12:26:04.218Z", "message": {"role": "user", "content": content}}

    def test_envelope_is_not_human_input_wrapped_or_bare(self):
        bare = say.envelope("组长", "干活", "w3J:pW7")
        for content in (REAL_WRAPPED, bare, [{"type": "text", "text": bare}]):
            with self.subTest(content=str(content)[:20]):
                self.assertFalse(tail._human(self.row(content)))

    def test_user_text_is_still_human_input_wrapped_or_bare(self):
        for content in ("你好", REAL_USER, [{"type": "text", "text": "你好"}]):
            with self.subTest(content=str(content)[:20]):
                self.assertTrue(tail._human(self.row(content)))

    def test_last_user_at_skips_a_later_envelope(self):
        lines = [json.dumps(self.row("先做")), json.dumps(self.row(REAL_WRAPPED))]
        self.assertEqual(tail._last_user_at(lines), 0)


if __name__ == "__main__":
    unittest.main()
