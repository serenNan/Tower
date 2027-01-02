"""OpenCode 会话是否在等回答：SQLite 有未答问题 + 屏幕底部是提问界面，两者都成立才为真。
只看 herdr 状态会滞后（答完还说等确认，消息就发不出去），所以必须双判。"""
import unittest
from unittest import mock

from tower_plugins.ai_opencode import question as questions
from tests.test_mirror_askq_multi import ap

PANE = {"id": "w3J:pB3", "agent": "opencode", "status": ap.BLOCKED, "sid": "ses_q"}
FOOTER = "↑↓ select  enter submit  esc dismiss"
QUESTION = {"id": "prt_1", "q": "要现在提交吗？", "header": "本线提交",
            "opts": [{"n": 1, "t": "现在提交"}, {"n": 2, "t": "先不提交"}]}
SCREEN = "\n".join(["  ┃  要现在提交吗？", "  ┃", "  ┃  1. 现在提交", "  ┃  2. 先不提交", "  ┃  " + FOOTER])


class OpenCodeWaitingTest(unittest.TestCase):
    def wait(self, pending=QUESTION, screen=SCREEN, pane=PANE):
        with mock.patch.object(questions, "pending", return_value=pending) as pend, \
                mock.patch.object(ap, "read_screen", return_value=screen):
            return ap.waiting_ask(pane), pend

    def test_pending_plus_question_screen_is_waiting(self):
        ok, _ = self.wait()
        self.assertTrue(ok)

    def test_completed_question_is_not_waiting_even_if_screen_left_over(self):
        ok, _ = self.wait(pending=None)
        self.assertFalse(ok)

    def test_screen_without_question_ui_is_not_waiting(self):
        self.assertFalse(self.wait(screen="\n".join(["Build · WorkBuddy", "  esc interrupt"]))[0])

    def test_footer_above_status_bar_still_counts(self):
        # 实测：脚注下面还有「• OpenCode 1.19.3」状态栏，别只认最后一行。
        screen = "\n".join(["  ┃  1. 选项A", "  ┃  " + FOOTER, "  ┃  • OpenCode 1.19.3"])
        self.assertTrue(self.wait(screen=screen)[0])

    def test_empty_screen_is_not_waiting(self):
        for screen in (None, "", "\n\n\n"):
            self.assertFalse(self.wait(screen=screen)[0])

    def test_only_reads_question_source_for_opencode(self):
        ok, pend = self.wait()
        pend.assert_called_once_with("ses_q")

    def test_opencode_without_sid_is_not_waiting(self):
        self.assertFalse(self.wait(pane={**PANE, "sid": None})[0])
        self.assertFalse(self.wait(pane={k: v for k, v in PANE.items() if k != "sid"})[0])

    def test_claude_path_does_not_touch_opencode_source(self):
        claude = {**PANE, "agent": "claude"}
        with mock.patch.object(questions, "pending", side_effect=AssertionError("不该读 OpenCode")) as pend, \
                mock.patch.object(ap.askq, "pending", return_value=None), \
                mock.patch.object(ap, "read_screen", return_value=SCREEN):
            self.assertFalse(ap.waiting_ask(claude))
        pend.assert_not_called()

    def test_source_error_is_not_waiting(self):
        with mock.patch.object(questions, "pending", side_effect=RuntimeError("boom")), \
                mock.patch.object(ap, "read_screen", return_value=SCREEN):
            self.assertFalse(ap.waiting_ask(PANE))


if __name__ == "__main__":
    unittest.main()
