"""推送失败重试：手机没发出去就撤回登记、隔一会再试，最多 3 次；桌面不重复弹。去重表在临时目录。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.notify.mirror_bark_deliver as deliver  # noqa: E402
import tower_plugins.notify.mirror_bark_event as ev  # noqa: E402


class DeliverTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, TOWER_BARK_NOTIFIED=os.path.join(tmp, "n.json")))
        ev.reset_memory()
        self.event = ev.Event("sid", "approval", "允许 rm？", "等你确认")
        self.phone, self.desktop = mock.Mock(return_value=True), mock.Mock()

    def push(self, now):
        return deliver.push(self.event, now, desktop=self.desktop, phone=self.phone)

    def test_failed_push_is_retried_until_sent(self):
        """回放：网络抖一下推送失败，过去先登记后发送，这条就永久丢了。"""
        self.phone.side_effect = [False, True]
        self.assertFalse(self.push(1000))
        self.assertFalse(self.push(1005))  # 没到重试时间
        self.assertEqual(self.phone.call_count, 1)
        self.assertTrue(self.push(1010))
        self.assertTrue(self.push(1020))
        self.assertEqual((self.phone.call_count, self.desktop.call_count), (2, 1))

    def test_gives_up_after_three_retries(self):
        self.phone.return_value = False
        for now in range(1000, 3000, 10):
            self.push(now)
        self.assertEqual((self.phone.call_count, self.desktop.call_count), (4, 1))
        self.assertIsNone(deliver.unsent(self.event))  # 放弃后算已了结，不会无限重推

    def test_retry_continues_after_process_restart(self):
        """重试进度落盘：重启后接着试，桌面不再弹第二次，次数也不清零。"""
        self.phone.return_value = False
        for now in range(1000, 3000, 10):
            ev.reset_memory()
            self.push(now)
        self.assertEqual((self.phone.call_count, self.desktop.call_count), (4, 1))

    def test_disk_failure_does_not_lose_the_retry(self):
        """登记成功、改成「等重试」时写盘失败：过去会被当成已推过。"""
        real, writes = ev._write, []
        def flaky(path, data):
            writes.append(1)
            return len(writes) == 1 and real(path, data)
        self.phone.side_effect = [False, True]
        with mock.patch.object(ev, "_write", side_effect=flaky):
            self.assertFalse(self.push(1000))
            other = ev.Event("s2", "approval", "别的事", "x")
        self.assertTrue(ev.claim(other, 1001))  # 别的事件写盘成功，不能把这条的重试冲掉
        ev.reset_memory()
        self.assertTrue(self.push(1010))
        self.assertEqual(self.phone.call_count, 2)

    def test_process_killed_mid_send_is_sent_again(self):
        """认领后、发出前进程没了：过一会重新认领，不算推过。"""
        self.phone.side_effect = SystemExit
        with self.assertRaises(SystemExit):
            self.push(1000)
        ev.reset_memory()
        self.phone.side_effect = None
        self.assertFalse(self.push(1010))  # 可能别的进程正在发
        self.assertTrue(self.push(1000 + deliver.HOLD))
        self.assertEqual(self.phone.call_count, 2)

    def test_desktop_error_does_not_block_phone(self):
        self.desktop.side_effect = OSError
        self.assertTrue(self.push(1000))
        self.assertEqual(self.phone.call_count, 1)

    def test_stale_memory_never_overrides_newer_disk(self):
        """本进程写盘失败留在内存的旧状态，不能把别的进程已推成功的改回「等重试」。"""
        self.phone.return_value = False
        self.push(1000)
        with mock.patch.object(ev, "_write", return_value=False):
            self.push(1010)  # 重试又失败，「等重试」只留在内存
        mem = dict(ev._MEM)
        ev.reset_memory()  # 换另一个进程：按盘上记录重试成功
        self.assertTrue(deliver.push(self.event, 1080, phone=lambda: True))
        ev._MEM.update(mem)
        ev.claim(ev.Event("s2", "approval", "别的事", "x"), 1090)
        self.assertIsNone(deliver.unsent(self.event))

    def test_no_key_or_desktop_only_not_retried(self):
        self.phone.return_value = None  # 没配 Bark：不算失败
        self.assertTrue(self.push(1000))
        other = ev.Event("sid", "approval", "另一件", "等你确认")
        self.assertTrue(deliver.push(other, 1000, desktop=self.desktop))
        self.assertEqual((self.phone.call_count, self.desktop.call_count), (1, 2))


if __name__ == "__main__":
    unittest.main()
