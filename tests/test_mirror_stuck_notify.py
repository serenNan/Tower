"""卡住通知已停用；检测及红标由看板原有链路负责。"""
import os
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.notify.reminders.mirror_stuck_notify as notify


class NotificationsDisabledTest(unittest.TestCase):
    def test_start_does_not_launch_notification_worker(self):
        # 旧版启动守护线程，五分钟后会发 prompt 唤醒总管。
        with mock.patch.object(threading, "Thread") as thread, \
             mock.patch("tower_app.features.web.chat.mirror_sessions.sessions") as sessions, \
             mock.patch("tower_app.features.web.chat.mirror_sessions.send") as send, \
             mock.patch("subprocess.run") as run:
            for value in ("0", "1", ""):
                with self.subTest(switch=value), \
                     mock.patch.dict(os.environ, {"TOWER_STUCK_NOTIFY": value}):
                    notify.start()
        thread.assert_not_called()
        sessions.assert_not_called()
        send.assert_not_called()
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
