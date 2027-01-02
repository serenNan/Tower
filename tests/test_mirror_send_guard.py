"""发消息前必须确认终端输入为空；所有 herdr 入口均 mock。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as sess

RULE = "─" * 40
EMPTY = f"{RULE}\n❯\n{RULE}\n  [Opus 5.5] │ repo\n"
PANE = {"id": "w1:p1", "name": "测试会话", "agent": "claude", "status": "空闲", "sid": "sid-1"}
RESTORED = (Path(__file__).parent / "fixtures/claude_esc_restored_input.txt").read_text()


class TestSendGuard(unittest.TestCase):
    def send(self, screen, then=None):
        """读屏按顺序给：screen 是发前那几次，then 是清完/发后复读用的（默认与 screen 同）。"""
        seen = {"n": 0}

        def read(*a, **k):
            seen["n"] += 1
            return screen if seen["n"] <= 2 or then is None else then

        with mock.patch.object(sess, "sessions", return_value=[("测试", [PANE])]), \
                mock.patch.object(sess.pb, "_herdr", side_effect=read), \
                mock.patch.object(sess.appr, "read_screen", side_effect=read), \
                mock.patch.object(sess.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="", stderr="")) as run:
            result = sess.send(PANE["id"], "换成怎么也删了")
        return result, run

    def setUp(self):
        sess.mirror_send.mirror_draft._undone.clear()
        sleep = mock.patch.object(sess.mirror_send.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)

    def test_unknown_input_after_undo_rejects_without_prompt_or_keys(self):
        sess.mirror_send.mirror_draft.mark_undo(PANE["id"])
        for screen in (None, "", "未知版式\n❯ 草稿但没有下边框"):
            with self.subTest(screen=screen):
                result, run = self.send(screen)
                self.assertEqual(result[0], 409)
                run.assert_not_called()

    def test_unknown_input_without_recent_undo_still_sends(self):
        for screen in (None, "", "未知版式\n❯ 草稿但没有下边框"):
            with self.subTest(screen=screen):
                result, run = self.send(screen)
                self.assertEqual(result[0], 202)
                self.assertEqual(run.call_count, 1)

    def test_original_esc_residue_is_cleared_before_next_message(self):
        """撤回来的原文留在终端：先清掉再发新消息，绝不能补回车把它发出去。"""
        result, run = self.send(RESTORED, then=EMPTY)
        self.assertEqual(result[0], 202)
        self.assertEqual([c.args[0][1:] for c in run.call_args_list],
                         [["pane", "send-keys", PANE["id"], "ctrl+e"], ["pane", "send-keys", PANE["id"], "ctrl+u"],
                          ["agent", "prompt", PANE["id"], "换成怎么也删了"]])

    def test_somebody_elses_draft_is_cleared_before_next_message(self):
        result, run = self.send(EMPTY.replace("❯\n", "❯ Mac 上正在写的另一句话\n"), then=EMPTY)
        self.assertEqual(result[0], 202)
        sent = [c.args[0][1:] for c in run.call_args_list]
        self.assertEqual(sent[:2], [["pane", "send-keys", PANE["id"], "ctrl+e"], ["pane", "send-keys", PANE["id"], "ctrl+u"]])
        self.assertEqual(sent[-1], ["agent", "prompt", PANE["id"], "换成怎么也删了"])
        self.assertNotIn("Enter", [s[-1] for s in sent])

    def test_draft_that_never_clears_is_refused_without_enter(self):
        result, run = self.send(RESTORED, then=RESTORED)
        self.assertEqual(result[0], 409)
        sent = [c.args[0][1:] for c in run.call_args_list]
        self.assertEqual([s for s in sent if s[1] == "agent"], [])
        self.assertNotIn("Enter", [s[-1] for s in sent])

    def test_confirmed_empty_input_sends_exactly_one_prompt(self):
        result, run = self.send(EMPTY)
        self.assertEqual(result[0], 202)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0], ["herdr", "agent", "prompt", PANE["id"], "换成怎么也删了"])


if __name__ == "__main__":
    unittest.main()
