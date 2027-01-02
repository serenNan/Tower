"""提醒插件（remind）开关、与 notify 解耦及待办兜底验证。"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from feature_file import FeatureFile  # noqa: E402
from test_mirror_server import Base  # noqa: E402

from tower_app.features.notify.reminders import mirror_remind_file as rfile  # noqa: E402
from tower_plugins.todo import mirror_backlog  # noqa: E402
from tower_plugins.remind import mirror_remind, mirror_remind_store as store  # noqa: E402


class RemindPluginTests(Base, FeatureFile):
    def setUp(self):
        FeatureFile.setUp(self)
        Base.setUp(self)
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_TODO_FILE": str(self.tmp / "todo.md"),
            "TOWER_REMIND_STATE": str(self.tmp / "todo.reminders.json"),
        }))
        rfile.clear_cache()

    def test_remind_on_and_off_routes_ui_and_todo_fallback(self):
        # 开着：/reminders 200，页面带 remind-runtime
        self.assertEqual(self.req("GET", "/reminders")[0], 200)
        page = self.req("GET", "/s")[1]
        self.assertIn('id="remind-runtime"', page)

        # 关掉：/reminders 404，页面不带 remind-runtime，/todo 仍能读写
        self.set('{"remind": false}')
        self.assertEqual(self.req("GET", "/reminders")[0], 404)
        off_page = self.req("GET", "/s")[1]
        self.assertNotIn('id="remind-runtime"', off_page)
        self.assertEqual(self.req("GET", "/todo")[0], 200)
        self.assertTrue(mirror_backlog.change("add", text="买牛奶"))
        items = mirror_backlog.items()
        self.assertEqual(len(items), 1)
        self.assertIn("买牛奶", items[0][2])

    def test_due_reminder_still_visible_when_notify_is_off(self):
        # 通知插件关掉时，提醒到点仍记入页面快照，但不会外推
        self.set('{"notify": false}')
        now = time.time()
        store.create("喝水", now - 5, now=now - 60)
        with mock.patch("tower_plugins.notify.mirror_native_notify.notify") as native:
            mirror_remind.tick(now=now)
        native.assert_not_called()
        snap = json.loads(self.req("GET", "/reminders")[1])
        self.assertTrue(any(it["text"] == "喝水" and it["due"] for it in snap["items"]))

    def test_failed_popup_is_retried_and_success_is_not_repeated(self):
        now = time.time()
        store.create("喝水", now - 5, now=now - 60)
        self.addCleanup(mirror_remind._RETRY.clear)
        with mock.patch("tower_plugins.notify.mirror_native_notify.notify", side_effect=[False, True]) as native:
            for later in (0, 10, 31, 90):
                mirror_remind.tick(now=now + later)
        self.assertEqual(native.call_count, 2)  # 第一次没弹出来，30 秒后补一次，成了就不再弹

    def test_todo_editor_keeps_its_look_without_remind(self):
        for off in ("{}", '{"remind": false}'):
            self.set(off)
            page = self.req("GET", "/todo?embed=1")[1]
            for rule in (".rm-overlay{position:fixed", ".td-editor input,.td-editor textarea{", ".rm-actions button.primary{", "--remind:"):
                self.assertIn(rule, page, off)

    def test_header_buttons_keep_their_order(self):
        from tower_plugins.notify import hooks as bell
        from tower_plugins.remind import hooks as remind
        pane = {"id": "w1:p1"}
        self.assertLess(remind.chat_buttons(pane, "t", False)[0], 0)
        self.assertTrue(0 < bell.chat_buttons(pane, "t", False)[0] < 50)

    def test_remind_stop_halts_background_loop(self):
        with mock.patch.object(mirror_remind, "_loop"):
            t = mirror_remind.start()
            self.assertIsNotNone(t)
            stop_ev = mirror_remind._STOP
            self.assertFalse(stop_ev.is_set())
            mirror_remind.stop()
            self.assertTrue(stop_ev.is_set())
            self.assertIsNone(mirror_remind._THREAD)


if __name__ == "__main__":
    unittest.main()
