"""原屏补充只复用已有只读visible reader，拒绝无pane和未知状态。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_screen as screen


class TestScreen(unittest.TestCase):
    def test_raw_read_only_screen_and_timestamp(self):
        pane = dict(id="w1:p1", sid="s1")
        with mock.patch.object(screen, "read_screen", return_value="queued message\npassword=hunter2") as read:
            code, out = screen.get(pane)
        self.assertEqual(code, 200)
        self.assertEqual(out["state"], "ok")
        self.assertEqual(out["text"], "queued message\npassword=hunter2")
        self.assertTrue(out["at"])
        read.assert_called_once_with("w1:p1", cached=True)

    def test_invalid_pane_does_not_read(self):
        with mock.patch.object(screen, "read_screen") as read:
            code, out = screen.get(None)
        self.assertEqual((code, out["state"]), (404, "missing"))
        read.assert_not_called()

    def test_unavailable_screen_is_not_blank_success(self):
        with mock.patch.object(screen, "read_screen", return_value=None):
            code, out = screen.get(dict(id="w1:p1", sid="s1"))
        self.assertEqual((code, out["state"]), (502, "unavailable"))
        self.assertIn("error", out)


if __name__ == "__main__":
    unittest.main()
