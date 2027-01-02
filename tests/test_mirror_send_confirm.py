"""发送后回读校验：回车被吞要补救到底，补救不成就明说没发出并清掉终端残留；herdr 全部 mock。
画面夹具取自 2026-11-19 实机读屏（herdr pane read --ansi）。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_draft as draft
import tower_app.features.web.chat.mirror_send as send

RULE = "─" * 40
EMPTY = f"{RULE}\n❯\xa0\n{RULE}\n  [Haiku 5.5] │ tower-send\n  ⏵⏵ bypass permissions on\n"
TEXT = "只回复ok"
TYPED = EMPTY.replace("❯\xa0\n", f"❯\xa0{TEXT}\n")
MULTI = EMPTY.replace("❯\xa0\n", "❯\xa0第一行\n  第二行\n  第三行\n")  # Shift+Enter 换行：续行缩进两格
GHOST = EMPTY.replace("❯\xa0\n", "❯\xa0\x1b[0m\x1b[2m看下现在各路进度\x1b[0m\n")  # 空闲 Claude 的灰字建议
QUEUED = EMPTY.replace("❯\xa0\n", "❯\xa0\x1b[0m\x1b[2mPress up to edit queued messages\x1b[0m\n")  # 排队提示
BUSY_FOOT = "  ⏵⏵ bypass permissions on (shift+tab to cycle) · esc to interrupt · ← 3 agents\n"
BUSY_TYPED = TYPED.replace("  ⏵⏵ bypass permissions on\n", BUSY_FOOT)  # 会话在跑：页脚多了 esc to interrupt
BUSY_EMPTY = EMPTY.replace("  ⏵⏵ bypass permissions on\n", BUSY_FOOT)
PANE = {"id": "w1:p1", "name": "测试", "agent": "claude", "status": "空闲"}


def run_send(screens, text=TEXT, sent=None, still_current=None):
    draft._undone.clear()
    draft._sent.clear()  # 上一个用例发的字不能带进来
    if sent:
        draft.mark_sent(PANE["id"], sent)
    ok = mock.Mock(returncode=0, stdout="", stderr="")
    with mock.patch.object(send.pb, "_herdr", side_effect=screens), \
            mock.patch.object(send.time, "sleep"), \
            mock.patch.object(send.subprocess, "run", return_value=ok) as run:
        result = send.send(PANE, text, still_current=still_current)
    return result, [c.args[0][1:] for c in run.call_args_list]


def keys(calls):
    return [c[-1] for c in calls if c[:2] == ["pane", "send-keys"]]


class TestIdentityAtWrite(unittest.TestCase):
    def test_rotation_stops_at_each_terminal_write(self):
        from tests import test_mirror_send_attach as attach

        cases = [
            ("scrub", [BUSY_TYPED, BUSY_TYPED, BUSY_EMPTY, BUSY_EMPTY, BUSY_EMPTY],
             "第二条", TEXT, ["ctrl+e", "ctrl+u", "第二条"]),
            ("clear prefill", [TYPED, TYPED, EMPTY, EMPTY],
             "第二条", None, ["ctrl+e", "ctrl+u", "第二条"]),
            ("confirm and clean", [EMPTY] + [TYPED] * 5 + [EMPTY],
             TEXT, None, [TEXT] + ["Enter"] * 3 + ["ctrl+e", "ctrl+u"]),
            ("attachment", [attach.EMPTY, attach.EMPTY, attach.STUCK, attach.STUCK, attach.EMPTY],
             attach.TEXT, None, [attach.TEXT, "Enter", "Enter"]),
        ]
        for label, screens, text, previous, writes in cases:
            for stop in range(len(writes)):
                with self.subTest(path=label, stop=stop):
                    draft.clear_typed(PANE["id"])
                    if label == "clear prefill":
                        draft.mark_typed(PANE["id"], TEXT, PANE)
                        self.addCleanup(draft.clear_typed, PANE["id"])
                    current = mock.Mock(side_effect=[True] * stop + [None])
                    result, calls = run_send(screens, text, previous, current)
                    self.assertEqual([c[-1] for c in calls], writes[:stop])
                    self.assertEqual(result[0], 504 if text in writes[:stop] else 409)

    def test_identity_lookup_error_stops_before_prompt(self):
        result, calls = run_send([EMPTY], still_current=mock.Mock(side_effect=OSError()))
        self.assertEqual(calls, [])
        self.assertEqual(result[0], 409)


class TestGhostIsNotDraft(unittest.TestCase):
    def test_grey_suggestion_and_queue_hint_are_empty_in_ansi(self):
        for screen in (GHOST, QUEUED):
            self.assertEqual(draft.input_text(screen), "")

    def test_plain_read_cannot_tell_ghost_from_typed(self):
        plain = GHOST.replace("\x1b[0m\x1b[2m", "").replace("\x1b[0m", "")
        self.assertEqual(draft.input_text(plain), "看下现在各路进度")  # 所以发送路径必须读 --ansi

    def test_ghost_before_send_is_not_refused_and_gets_no_keys(self):
        result, calls = run_send([GHOST, EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys(calls), [])


class TestSwallowedEnter(unittest.TestCase):
    def test_third_enter_is_verified_by_a_final_read(self):
        result, calls = run_send([EMPTY, TYPED, TYPED, TYPED, EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys(calls), ["Enter"] * 3)

    def test_still_stuck_after_all_enters_says_unsent_and_clears_terminal(self):
        result, calls = run_send([EMPTY, TYPED, TYPED, TYPED, TYPED, TYPED, EMPTY])  # 倒数第二帧是清之前的复读
        self.assertEqual(result[0], 409)
        self.assertIn("没发出", result[1])
        self.assertEqual(keys(calls), ["Enter"] * 3 + ["ctrl+e", "ctrl+u"])
        self.assertEqual([c for c in calls if c[:2] == ["agent", "prompt"]], [["agent", "prompt", PANE["id"], TEXT]])  # 文字只发过一次

    def test_multiline_stuck_is_not_auto_cleared_and_says_whole_text_remains(self):
        text = "第一行\n第二行\n第三行"
        result, calls = run_send([EMPTY] + [MULTI] * 6, text)  # MULTI 取自 2026-11-19 实机读屏
        self.assertEqual(result[0], 409)
        self.assertEqual(keys(calls), ["Enter"] * 3)  # 不发 ctrl+e/ctrl+u：那只清得掉末行，会留残缺稿
        for word in ("整段原文", "终端", "回车", "不要在这里重发"):
            self.assertIn(word, result[1])

    def test_single_line_is_reread_before_clearing(self):
        other = EMPTY.replace("❯\xa0\n", "❯\xa0Mac 上刚改的字\n")
        result, calls = run_send([EMPTY, TYPED, TYPED, TYPED, TYPED, other])
        self.assertEqual(result[0], 409)
        self.assertEqual(keys(calls), ["Enter"] * 3)  # 清之前复读发现内容变了：一个清除键都不发

    def test_stuck_and_cannot_clear_tells_user_to_handle_in_terminal(self):
        result, calls = run_send([EMPTY] + [TYPED] * 12)
        self.assertEqual(result[0], 409)
        self.assertIn("终端", result[1])
        self.assertNotIn("已放回", result[1])

    def test_someone_elses_text_after_send_is_left_alone(self):
        other = EMPTY.replace("❯\xa0\n", "❯\xa0Mac 上刚写的另一句\n")
        result, calls = run_send([EMPTY, other])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys(calls), [])


class TestBusySessionQueues(unittest.TestCase):
    """Claude 在跑时输入会排队，终端 UI 来不及消化回车：输入框里还是我们刚发的字 = 已排队，不是没发出。"""
    def test_busy_text_still_in_box_after_all_enters_is_queued_not_unsent(self):
        result, calls = run_send([BUSY_EMPTY] + [BUSY_TYPED] * 12)
        self.assertEqual(result[0], 202)
        self.assertNotIn("ctrl+u", keys(calls))  # 不清输入框：清了反而可能把已排队的字冲掉
        self.assertEqual([c for c in calls if c[:2] == ["agent", "prompt"]], [["agent", "prompt", PANE["id"], TEXT]])

    def test_idle_text_still_in_box_stays_unsent(self):
        result, calls = run_send([EMPTY] + [TYPED] * 12)
        self.assertEqual(result[0], 409)

    def test_next_send_clears_our_own_inflight_text_instead_of_entering_it(self):
        # 第二条发出时输入框里还挂着第一条：清掉它再发第二条，绝不替第一条补回车（会误发 A）
        result, calls = run_send([BUSY_TYPED, BUSY_TYPED, BUSY_EMPTY, BUSY_EMPTY], "第二条", sent=TEXT)
        self.assertEqual(result[0], 202)
        self.assertEqual(keys(calls)[:2], ["ctrl+e", "ctrl+u"])
        self.assertNotIn("Enter", keys(calls)[:2])
        self.assertEqual([c[-1] for c in calls if c[:2] == ["agent", "prompt"]], ["第二条"])

    def test_busy_someone_elses_text_is_cleared_then_sent(self):
        other = BUSY_EMPTY.replace("❯\xa0\n", "❯\xa0Mac 上刚写的另一句\n")
        result, calls = run_send([other, other, BUSY_EMPTY, BUSY_EMPTY], sent=TEXT)
        self.assertEqual(result[0], 202)
        self.assertEqual(keys(calls)[:2], ["ctrl+e", "ctrl+u"])
        self.assertEqual([c[-1] for c in calls if c[:2] == ["agent", "prompt"]], [TEXT])

    def test_busy_own_text_that_never_clears_is_refused_without_sending(self):
        result, calls = run_send([BUSY_TYPED] * 8, sent=TEXT)
        self.assertEqual(result[0], 409)
        self.assertEqual([c for c in calls if c[0] == "agent"], [])

    def test_rewind_prefill_that_looks_like_last_send_is_never_submitted(self):
        draft.mark_typed(PANE["id"], TEXT, PANE)
        self.addCleanup(draft.clear_typed, PANE["id"])
        result, calls = run_send([BUSY_TYPED, BUSY_EMPTY, BUSY_EMPTY, BUSY_EMPTY], sent=TEXT)
        self.assertNotIn("Enter", keys(calls)[:1])  # 走原来的「清预填」路径，不会替用户把预填的字提交出去

    def test_short_prefix_or_appended_draft_is_cleared_not_submitted(self):
        for box in ("请", "请帮我改成英文，另外再加一句"):  # 用户自己打到一半 / 在我们那条后面续写
            screen = BUSY_EMPTY.replace("❯\xa0\n", f"❯\xa0{box}\n")
            result, calls = run_send([screen, screen, BUSY_EMPTY, BUSY_EMPTY], sent="请帮我改成英文")
            self.assertEqual(result[0], 202, box)
            self.assertEqual(keys(calls)[:2], ["ctrl+e", "ctrl+u"], box)
            self.assertEqual([c[-1] for c in calls if c[:2] == ["agent", "prompt"]], [TEXT], box)

    def test_long_text_matches_on_first_40_chars_only_when_both_long(self):
        long = "这是一段很长的稿子" * 6
        draft.mark_sent("w9:p9", long)
        self.assertTrue(draft.own_sent("w9:p9", long + "后面多出来"))
        self.assertFalse(draft.own_sent("w9:p9", long[:10]))

    def test_idle_own_text_that_never_clears_is_refused(self):
        result, calls = run_send([TYPED] * 20, sent=TEXT)
        self.assertEqual(result[0], 409)
        self.assertEqual([c for c in calls if c[:2] == ["agent", "prompt"]], [])
        self.assertNotIn("Enter", keys(calls))


class TestBusyFooterOnly(unittest.TestCase):
    def test_literal_in_conversation_area_is_not_busy(self):
        screen = "● 页脚会显示 esc to interrupt\n" + EMPTY
        self.assertFalse(draft.busy(screen))
        self.assertTrue(draft.busy(BUSY_EMPTY))

    def test_dialog_screens_are_never_busy(self):
        for tail in ("Enter to select · ↑/↓ to navigate · Esc to cancel", "Esc to cancel"):
            self.assertFalse(draft.busy(BUSY_EMPTY + tail + "\n"))


class TestRefusalWording(unittest.TestCase):
    def test_leftover_that_cannot_be_cleared_is_refused_with_actionable_text(self):
        result, calls = run_send([TYPED] * 20)
        self.assertEqual(result[0], 409)
        self.assertEqual([c for c in calls if c[0] == "agent"], [])
        for word in ("终端", "旧稿", "请勿按回车", "Tower"):
            self.assertIn(word, result[1])
        self.assertNotIn("先去处理", result[1])

    def test_transient_non_empty_read_does_not_refuse(self):
        result, calls = run_send([TYPED, EMPTY, EMPTY])  # 第二次复读已空：只是渲染瞬间
        self.assertEqual(result[0], 202)

    def test_cleared_prefill_then_stuck_is_still_verified(self):
        old = EMPTY.replace("❯\xa0\n", "❯\xa0旧原文\n")
        result, calls = run_send([old, old, EMPTY, TYPED, EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual(keys(calls).count("Enter"), 1)


if __name__ == "__main__":
    unittest.main()
