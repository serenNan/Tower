"""Codex 终端发送：发前确认空框、发后确认提交、未知结果如实回报。

屏幕样本取本机真实 Codex pane 的 `herdr pane read --ansi` 输出（tests/fixtures/codex_pane_idle_*.ansi）；
herdr 的写入、读屏全部 mock。
"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_send as send

FIX = Path(__file__).parent / "fixtures"
EMPTY = (FIX / "codex_pane_idle_empty.ansi").read_text()
DRAFT = (FIX / "codex_pane_idle_draft.ansi").read_text()
TEXT = "帮我看下这条"
PASTED = (FIX / "codex_pane_idle_pasted.ansi").read_text()
PANE = {"id": "w3J:pK0", "name": "测试", "agent": "codex", "status": "空闲"}
WORKING = (
    "\x1b[0m\x1b[1m\x1b[48;2;49;48;54m›\x1b[0m\x1b[48;2;49;48;54m \x1b[0m"
    "\x1b[2m\x1b[48;2;49;48;54mAsk Codex to do anything\x1b[0m\x1b[48;2;49;48;54m \x1b[0m\n"
    "\x1b[0m\x1b[48;2;49;48;54m                           \x1b[0m\n"
    "  \x1b[0m\x1b[38;2;246;226;183mgpt-6.3-astra medium\x1b[0m\x1b[38;2;150;149;153m ·\x1b[0m\n"
    "  \x1b[0m\x1b[38;2;171;223;167mTower\x1b[0m\x1b[38;2;150;149;153m · \x1b[0m"
    "\x1b[38;2;143;179;239mmain\x1b[0m\x1b[38;2;150;149;153m · \x1b[0m\x1b[38;2;242;181;144mContext\x1b[0m\n"
    "  \x1b[0m\x1b[38;2;242;181;144m57% used\x1b[0m\n"
    "  \x1b[0m\x1b[1m\x1b[38;2;237;236;238m←\x1b[0m\x1b[38;2;150;149;153m for agents\x1b[0m    ⚠ 3 · f2"
)


class TestCodexSend(unittest.TestCase):
    def test_browsing_image_is_rejected_without_typing(self):
        screen = '\x1b[2m›\x1b[0m\x1b[2m Ask Codex to do a\x1b[0m\n  Browsing · esc'
        self.assertIsNone(ai.fact("codex", "input_text")(screen))
        result, calls = self.run_send([screen] * 3, '[附 1 个文件]\n/tmp/example.png')
        self.assertEqual(result[0], 409)
        self.assertIn('未发送', result[1])
        self.assertFalse(calls)

    def test_narrow_colored_footer_is_not_a_draft(self):
        footer = '\n\x1b[48;5;236m    \x1b[0m\n  \x1b[38;5;223mgpt-5.4 default\x1b[0m\n  · /Users/example/\n  Projects/…\n  ← for agents'
        for draft in ('', '草稿', '第一行\n第二行'):
            self.assertEqual(ai.fact("codex", "input_text")('› ' + draft + footer), draft)

    def run_send(self, screens, text=TEXT, pane=None):
        send.mirror_draft._undone.clear()
        ok = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(send.pb, "_herdr", side_effect=screens), \
                mock.patch.object(send.time, "sleep"), \
                mock.patch.object(send.subprocess, "run", return_value=ok) as run:
            result = send.send(pane or PANE, text)
        return result, [call.args[0][1:] for call in run.call_args_list]

    def test_real_empty_fixture_is_read_as_empty_box(self):
        # 夹具本身必须被 Codex 解析器认成「确认空」，否则下面的判空全是假的
        self.assertEqual(ai.fact("codex", "input_text")(EMPTY), "")

    def test_working_wrapped_status_sends_once_without_scrubbing(self):
        result, calls = self.run_send([WORKING] * 4, pane=dict(PANE, status="在跑"))
        self.assertEqual(result[0], 202)
        self.assertEqual(calls, [["agent", "prompt", PANE["id"], TEXT]])

    def test_working_wrapped_status_keeps_multiline_draft(self):
        screen = WORKING.replace("›", "›第一行\n第二行")
        self.assertEqual(ai.fact("codex", "input_text")(screen), "第一行\n第二行")
        result, calls = self.run_send([screen] * 4, pane=dict(PANE, status="在跑"))
        self.assertEqual(result[0], 409)
        self.assertFalse(any(call[0] == "agent" for call in calls))

    def test_status_like_draft_before_real_footer_is_not_hidden(self):
        draft = "gpt-6.3-astra medium ·\nTower · main · Context\n57% used"
        screen = WORKING.replace("›", "›\n" + draft)
        self.assertEqual(ai.fact("codex", "input_text")(screen), draft)

    def test_no_composer_boundary_keeps_status_like_draft(self):
        draft = "gpt-6.3-astra medium ·\nTower · main · Context\n57% used"
        self.assertEqual(ai.fact("codex", "input_text")("›\n\n" + draft), draft)

    def test_colored_status_like_draft_without_footer_is_refused(self):
        draft = ["gpt-6.3-astra medium ·", "Tower · main · Context", "57% used"]
        colored = [f"\x1b[48;2;49;48;54m{line}\x1b[0m" for line in draft]
        screen = "\n".join([*WORKING.splitlines()[:2], *colored])
        self.assertEqual(ai.fact("codex", "input_text")(screen), "\n".join(draft))
        result, calls = self.run_send([screen] * 4, pane=dict(PANE, status="在跑"))
        self.assertEqual(result[0], 409)
        self.assertFalse(any(call[0] == "agent" for call in calls))

    def test_two_line_status_without_shortcut_hint(self):
        screen = "\n".join(WORKING.splitlines()[:2]) + "\n  gpt-6.3-astra medium · Tower ·\n  main · Context 57% used"
        self.assertEqual(ai.fact("codex", "input_text")(screen), "")

    def test_confirmed_submit_sends_once_without_extra_enter(self):
        result, calls = self.run_send([EMPTY, EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]])

    def test_foreign_draft_in_box_is_cleared_before_new_text(self):
        result, calls = self.run_send([DRAFT, DRAFT, EMPTY, EMPTY])  # 清一次 -> 复读为空 -> 发新文
        self.assertEqual(result[0], 202)
        self.assertEqual([c[:2] for c in calls], [["pane", "send-keys"], ["pane", "send-keys"], ["agent", "prompt"]])
        self.assertEqual(calls[0][-1], "ctrl+e")
        self.assertEqual(calls[-1][-1], TEXT)  # 只发新文，绝不把旧稿补回车

    def test_foreign_draft_that_never_clears_is_refused(self):
        result, calls = self.run_send([DRAFT] * 20)
        self.assertEqual(result[0], 409)
        self.assertEqual([c for c in calls if c[:2] == ["agent", "prompt"]], [])
        self.assertNotIn("Enter", [c[-1] for c in calls])

    def _pasted(self, marker):
        # 用真实草稿读屏结构（亮色正文，非 dim 占位）把正文换成折叠标记
        return DRAFT.replace(TEXT, marker)

    def test_folded_draft_is_never_auto_submitted_same_or_other_length(self):
        # 折叠稿只有标记没有正文：N 相等、N 不等、`[Pasted text]` 一律不补 Enter，报未确认。
        exact = self._pasted("[Pasted Content 6 chars]")   # 本条 6 字，长度相等
        other = self._pasted("[Pasted Content 42 chars]")  # 长度不等
        claude_style = self._pasted("[Pasted text #1 +11 lines]")
        for screen in (exact, other, claude_style):
            result, calls = self.run_send([EMPTY, screen, screen])
            self.assertEqual(result[0], 504)
            self.assertIn("未确认", result[1])
            self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]], "折叠稿被盲补了 Enter")

    def test_folder_fixture_pasted_still_reports_unconfirmed(self):
        # 既有 fixture 的 42 chars 折叠稿：不再当成自己那条补回车
        result, calls = self.run_send([EMPTY, PASTED, EMPTY])
        self.assertEqual(result[0], 504)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]])

    def test_full_text_residue_gets_one_enter_and_no_resend(self):
        # 明文能按完整内容校验，才允许补一次 Enter，正文绝不重发
        typed = DRAFT  # 同一份真实读屏结构，正文就是 TEXT 本身
        result, calls = self.run_send([EMPTY, typed, EMPTY])
        self.assertEqual(result[0], 202)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"], ["pane", "send-keys"]])
        self.assertEqual([c for c in calls if c[:2] == ["agent", "prompt"]], [["agent", "prompt", PANE["id"], TEXT]])

    def test_foreign_draft_with_short_text_still_untouched(self):
        # 正文短于 40 字时旧前缀判定会把别人的稿子当成本条；改全文比较后必须不碰
        text = "改"
        result, calls = self.run_send([EMPTY, DRAFT], text=text)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]])

    def test_text_still_in_box_after_retries_is_reported_unconfirmed(self):
        result, calls = self.run_send([EMPTY] + [DRAFT] * 4)  # 发后读 4 次：初读 + 3 次补回车后各读一次
        self.assertEqual(result[0], 504)
        self.assertIn("未确认", result[1])
        self.assertEqual([c[:2] for c in calls],
                         [["agent", "prompt"]] + [["pane", "send-keys"]] * 3)

    def test_unreadable_box_still_sends_but_makes_no_claim(self):
        result, calls = self.run_send([None, None, None])
        self.assertEqual(result[0], 502 if result[0] != 202 else 202)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]])

    def test_unreadable_after_submit_is_not_reported_as_confirmed(self):
        result, calls = self.run_send([EMPTY, None])
        self.assertEqual(result[0], 504)
        self.assertEqual([c[:2] for c in calls], [["agent", "prompt"]])

    def test_claude_residue_after_enters_is_reported_unsent(self):
        # Claude 路径补满三次回车仍没提交：如实报 409 没发出，并把终端残留清掉（不再报 202 交给回执卡）
        rule = "─" * 40
        empty = f"{rule}\n❯\n{rule}\n  [Opus 5.5] │ repo\n"
        typed = empty.replace("❯\n", f"❯ {TEXT}\n")
        claude = {"id": "w1:p1", "name": "测试", "agent": "claude", "status": "空闲"}
        result, calls = self.run_send([empty] + [typed] * 5 + [empty], pane=claude)  # 补回车读 4 次 + 清前复读 1 次 + 清后读空
        self.assertEqual(result[0], 409)
        self.assertIn("没发出", result[1])


if __name__ == "__main__":
    unittest.main()
