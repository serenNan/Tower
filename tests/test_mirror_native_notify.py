"""原生通知桥只调用可信 App，全部子进程 mock，不产生真实通知。"""
import json
import subprocess
import sys
import tempfile
import unittest
import plistlib
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_plugins.notify.mirror_native_notify as native


class NativeNotifyTests(unittest.TestCase):
    def setUp(self):
        self.item = {"id": "r-123", "text": "看一下 $(touch /tmp/no)",
                     "pane": "w3M:pAA", "name": "#1 测试", "created": 123}

    def test_uses_exact_installed_bundle_argv_and_requires_receipt(self):
        with mock.patch.object(native, "_executable", return_value=Path("/trusted/Tower")), \
             mock.patch.object(native.subprocess, "run", return_value=subprocess.CompletedProcess(
                 [], 0, "tower-reminder-posted:r-123\n", "")) as run:
            self.assertTrue(native.notify(self.item))
        args, kwargs = run.call_args
        self.assertEqual(args[0][:2], ["/trusted/Tower", "--reminder-notify"])
        self.assertEqual(json.loads(args[0][2]), self.item)
        self.assertFalse(kwargs.get("shell", False))
        self.assertLessEqual(kwargs["timeout"], 12)

    def test_old_app_or_denied_notification_is_not_success(self):
        for code, output in [(0, ""), (3, ""), (0, "tower-reminder-posted:other")]:
            with self.subTest(code=code, output=output), \
                 mock.patch.object(native, "_executable", return_value=Path("/trusted/Tower")), \
                 mock.patch.object(native.subprocess, "run", return_value=subprocess.CompletedProcess(
                     [], code, output, "")):
                self.assertFalse(native.notify(self.item))

    def test_missing_bundle_never_starts_process(self):
        with mock.patch.object(native, "_executable", return_value=None), \
             mock.patch.object(native.subprocess, "run") as run:
            self.assertFalse(native.notify(self.item))
        run.assert_not_called()

    def test_timeout_or_oserror_returns_failure(self):
        for error in [subprocess.TimeoutExpired("Tower", 10), OSError("missing")]:
            with self.subTest(error=type(error).__name__), \
                 mock.patch.object(native, "_executable", return_value=Path("/trusted/Tower")), \
                 mock.patch.object(native.subprocess, "run", side_effect=error):
                self.assertFalse(native.notify(self.item))

    def test_old_app_cannot_be_accidentally_launched(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            contents = home / "Applications/Tower.app/Contents"
            contents.mkdir(parents=True)
            info = contents / "Info.plist"
            info.write_bytes(plistlib.dumps({"CFBundleIdentifier": "com.serennan.towermirror"}))
            with mock.patch.object(native.Path, "home", return_value=home), \
                 mock.patch.object(native.subprocess, "run") as run:
                self.assertFalse(native.notify(self.item))
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
