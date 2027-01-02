"""launchd 草稿契约，不安装、不加载。"""
import unittest
from pathlib import Path

from tests.plist_render_helper import FAKE_HOME, FAKE_REPO, load_rendered

ROOT = Path(__file__).resolve().parents[1]
PLIST = ROOT / "skills/central-hub/launchd/com.tower.resident-restart.plist"


class LaunchdTests(unittest.TestCase):
    def test_daily_eight_and_explicit_environment(self):
        data = load_rendered(PLIST)
        self.assertEqual(data["StartCalendarInterval"], {"Hour": 8, "Minute": 0})
        self.assertFalse(data.get("RunAtLoad", False))
        self.assertFalse(data.get("KeepAlive", False))
        args = data["ProgramArguments"]
        self.assertEqual(args[0], "/opt/homebrew/bin/python3")
        self.assertEqual(args[1], f"{FAKE_REPO}/skills/central-hub/scripts/resident_restart.py")
        self.assertEqual(data["WorkingDirectory"], FAKE_REPO)
        env = data["EnvironmentVariables"]
        for required in ("/opt/homebrew/bin", f"{FAKE_HOME}/.local/bin"):
            self.assertIn(required, env["PATH"].split(":"))
        self.assertEqual(env["HERDR_ENV"], "1")
        self.assertEqual(env["HERDR_SOCKET_PATH"], f"{FAKE_HOME}/.config/herdr/herdr.sock")
        self.assertEqual(env["HOME"], FAKE_HOME)


if __name__ == "__main__":
    unittest.main()
