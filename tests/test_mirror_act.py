import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
from unittest import mock
import tower_app.features.web.chat.mirror_act as ma  # noqa: E402


class TestStop(unittest.TestCase):
    def test_opencode_does_not_receive_claude_stop_key(self):
        with mock.patch.object(ma.subprocess, "run") as run:
            self.assertEqual(ma.stop({"id": "w1:p1", "agent": "opencode", "status": "在跑"})[0], 403)
        run.assert_not_called()

    def test_sends_only_esc_when_working(self):
        with mock.patch.object(ma.subprocess, "run", return_value=mock.Mock(returncode=0)) as r:
            self.assertEqual(ma.stop({"id": "w1:p1", "status": "在跑"}), (202, "已发送停止"))
        r.assert_called_once()
        self.assertEqual(r.call_args[0][0], ["herdr", "pane", "send-keys", "w1:p1", "esc"])

    def test_not_working_or_missing_sends_nothing(self):
        with mock.patch.object(ma.subprocess, "run") as r:
            for st in ("等确认", "做完", "空闲"):
                self.assertEqual(ma.stop({"id": "w1:p1", "status": st})[0], 409)
            self.assertEqual(ma.stop(None)[0], 404)
        r.assert_not_called()

    def test_herdr_failures(self):
        p = {"id": "w1:p1", "status": "在跑"}
        with mock.patch.object(ma.subprocess, "run", return_value=mock.Mock(returncode=1)):
            self.assertEqual(ma.stop(p)[0], 502)
        with mock.patch.object(ma.subprocess, "run", side_effect=OSError):
            self.assertEqual(ma.stop(p)[0], 502)


if __name__ == "__main__":
    unittest.main()
