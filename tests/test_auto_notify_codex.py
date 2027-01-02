"""Codex Stop hook 复用 auto_notify：读 last_assistant_message、可脱离会话后台发送、异常落日志。"""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "skills/central-hub/scripts"))

import auto_notify  # noqa: E402

CODEX_STOP = {"session_id": "ses_cx", "turn_id": "t1", "cwd": "/repo", "hook_event_name": "Stop",
              "last_assistant_message": "做完了\nNOTIFY: leader 已交付 abc123"}


class TestCodexStop(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.log = Path(tmp) / "auto-notify.log"
        self.enterContext(patch.object(auto_notify, "LOG_PATH", self.log))

    def _run(self, payload, argv=()):
        stdin = io.StringIO(json.dumps(payload, ensure_ascii=False))
        return auto_notify.main(list(argv), stdin)

    def test_codex_last_assistant_message_is_parsed(self):
        with patch.object(auto_notify, "send") as send:
            self.assertEqual(self._run(CODEX_STOP), 0)
        send.assert_called_once_with(("leader", "已交付 abc123"), "ses_cx", "/repo", turn="turn:t1")

    def test_no_notify_line_does_nothing(self):
        payload = {**CODEX_STOP, "last_assistant_message": "普通收尾"}
        with patch.object(auto_notify, "send") as send, \
                patch.object(auto_notify.subprocess, "Popen") as popen:
            self.assertEqual(self._run(payload, ["--detach"]), 0)
        send.assert_not_called()
        popen.assert_not_called()
        self.assertFalse(self.log.exists())

    def test_detach_hands_off_to_background_process(self):
        child = MagicMock()
        with patch.object(auto_notify, "send") as send, \
                patch.object(auto_notify.subprocess, "Popen", return_value=child) as popen:
            self.assertEqual(self._run(CODEX_STOP, ["--detach"]), 0)
        send.assert_not_called()
        args, kwargs = popen.call_args
        self.assertTrue(kwargs["start_new_session"])
        self.assertNotIn("--detach", args[0])
        handed = json.loads(child.stdin.write.call_args.args[0])
        self.assertEqual((handed["session_id"], handed["repo"]), ("ses_cx", "/repo"))
        self.assertIn("NOTIFY: leader", handed["text"])
        self.assertEqual(handed["turn"], "turn:t1")
        child.wait.assert_not_called()

    def test_errors_are_logged_and_exit_zero(self):
        with patch.object(auto_notify, "parse_notify", side_effect=RuntimeError("boom")):
            self.assertEqual(self._run(CODEX_STOP), 0)
        self.assertIn("boom", self.log.read_text())
        with patch.object(auto_notify.subprocess, "Popen", side_effect=OSError("no python")):
            self.assertEqual(self._run(CODEX_STOP, ["--detach"]), 0)
        self.assertIn("no python", self.log.read_text())


if __name__ == "__main__":
    unittest.main()
