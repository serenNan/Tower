"""发消息/切模型是「先锁窗格、再刷新会话列表」，刷新会话列表时又要读屏（要窗格锁）：两边撞在同一个窗格上，不许互等到死。"""
import threading
import time
import unittest
from unittest import mock

from tests.test_mirror_server import srv  # noqa: F401 备好导入路径
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.web.chat.mirror_draft as draft
import tower_app.features.web.core.mirror_approve as appr

PID = "w1:lock"


class LockOrder(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(sess, "_SESSION_CACHE", None), mock.patch.object(sess, "_overlay_titles"),
                  mock.patch.object(appr, "_screen_cache", type(appr._screen_cache)())):
            p.start()
            self.addCleanup(p.stop)
        self.reads = mock.patch.object(appr.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="新画面"))
        self.run_ = self.reads.start()
        self.addCleanup(self.reads.stop)

    def test_sending_while_the_list_is_being_refreshed_never_deadlocks(self):
        locked, refreshing, seen, done = threading.Event(), threading.Event(), [], []

        def discover():  # 真的刷新会在这里读每个窗格的屏
            refreshing.set()
            locked.wait(5)
            seen.append(appr.read_screen(PID, cached=True))
            return []

        def send():
            with draft.pane_lock(PID):
                locked.set()
                refreshing.wait(5)
                sess.sessions(force=True)
                done.append("sent")
        with mock.patch.object(sess, "_sessions", side_effect=discover):
            ts = [threading.Thread(target=f, daemon=True) for f in (sess.sessions, send)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(6)
        self.assertEqual(done, ["sent"])
        self.assertFalse(any(t.is_alive() for t in ts))

    def test_a_busy_pane_shows_its_last_screen_and_actions_still_wait_for_the_lock(self):
        with appr._screen_guard:
            appr._screen_cache[appr._screen_key(PID, None)] = (time.monotonic() - 99, "上一帧")
        free, got = threading.Event(), []
        holding = threading.Event()

        def hold():
            with draft.pane_lock(PID):
                holding.set()
                free.wait(10)
        t = threading.Thread(target=hold, daemon=True)
        t.start()
        holding.wait(5)
        self.assertEqual(appr.read_screen(PID, cached=True), "上一帧")
        self.run_.assert_not_called()
        act = threading.Thread(target=lambda: got.append(appr.read_screen(PID)), daemon=True)  # 要写终端的那条路仍须排队读真画面
        act.start()
        act.join(1.5)
        self.assertEqual(got, [])
        free.set()
        act.join(5)
        self.assertEqual(got, ["新画面"])
        self.assertEqual(appr.read_screen(PID, cached=True), "新画面")


if __name__ == "__main__":
    unittest.main()
