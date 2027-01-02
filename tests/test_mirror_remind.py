"""后台检测与内存快照，不触碰真实待办或系统通知。"""
import sys, threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.remind.mirror_remind as remind
import tower_plugins.remind.mirror_remind_api as api
from tests.test_mirror_remind_store import Env, NOW


class TestRuntime(Env):
    def test_ack_between_scan_and_notify_prevents_stale_notification(self):
        item = self.create()
        publish = remind.publish
        def acknowledge(now=None):
            remind.store.apply("ack", item["id"], now=NOW + 61)
            return publish(now)
        send = mock.Mock()
        with mock.patch.object(remind, "publish", acknowledge):
            remind.tick(NOW + 61, send)
        send.assert_not_called()

    def test_older_publish_cannot_overwrite_ack_snapshot(self):
        item = self.create()
        read, release, attempting, finished = (threading.Event() for _ in range(4))
        refresh = remind.store.refresh
        def paused(now=None):
            rows = refresh(now)
            if threading.current_thread().name == "old-publisher":
                read.set()
                release.wait(3)
            return rows
        def ack_publish():
            remind.store.apply("ack", item["id"], now=NOW + 62)
            attempting.set()
            remind.publish(NOW + 62)
            finished.set()
        with mock.patch.object(remind.store, "refresh", paused):
            first = threading.Thread(target=lambda: remind.publish(NOW + 61), name="old-publisher")
            second = threading.Thread(target=ack_publish)
            first.start()
            self.assertTrue(read.wait(3))
            second.start()
            self.assertTrue(attempting.wait(3))
            finished.wait(.05)
            release.set()
            first.join(3)
            second.join(3)
        self.assertFalse(remind.snapshot()["items"][0]["due"])

    def test_due_retry_ack_and_no_hot_reads(self):
        self.create()
        send = mock.Mock(side_effect=[False, True])
        remind.tick(NOW + 61, send)
        self.assertTrue(remind.snapshot()["items"][0]["due"])
        remind.tick(NOW + 62, send)
        self.assertEqual(send.call_count, 1)
        remind.tick(NOW + 92, send)
        self.assertEqual(send.call_count, 2)
        remind.tick(NOW + 130, send)
        self.assertEqual(send.call_count, 2)
        with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("hot path read")), mock.patch.object(Path, "stat", side_effect=AssertionError("hot path stat")):
            self.assertEqual(len(remind.snapshot()["items"]), 1)
            self.assertIsInstance(remind.stamp(), str)
        rid = remind.snapshot()["items"][0]["id"]
        code, _ = api.post({"op": "ack", "id": rid}, now=NOW + 131)
        self.assertEqual(code, 200)
        self.assertFalse(remind.snapshot()["items"][0]["due"])

    def test_api_validation_and_create(self):
        bad = (None, {}, {"op": "set", "note": "a", "at": True}, {"op": "set", "note": "a", "at": NOW + 60, "evil": 1}, {"op": "done", "id": ""})
        for data in bad:
            self.assertEqual(api.post(data, now=NOW)[0], 400)
        with mock.patch.object(api, "_pane", return_value={"id": "w1:p1", "name": "#7 测试", "task": 7}):
            self.assertEqual(api.post({"op": "set", "note": "备注", "pane": "w1:p1", "at": NOW + 60}, now=NOW)[0], 200)
        self.assertEqual(len(remind.snapshot()["items"]), 1)
        self.assertEqual(api.post({"op": "done", "id": "missing"}, now=NOW)[0], 409)


if __name__ == "__main__":
    unittest.main()
