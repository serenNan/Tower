"""通知插件（notify）开关行为与核心解耦验证。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from feature_file import FeatureFile  # noqa: E402
from test_mirror_server import Base, srv  # noqa: E402

from tower_app.features.web.core import mirror_features as features, mirror_plugins as plugins, mirror_settings  # noqa: E402
from tower_plugins.notify import mirror_bark, tg_bark  # noqa: E402


class NotifyPluginTests(Base, FeatureFile):
    def setUp(self):
        FeatureFile.setUp(self)
        Base.setUp(self)

    def test_notify_on_and_off_routes_and_ui(self):
        # 开着：接口 200，设置里有通知，页面注入 bark-runtime
        for path in ("/bark-panes", "/desktop-panes", "/bark-switch", "/notify-inbox"):
            self.assertEqual(self.req("GET", path)[0], 200, path)
        page = self.req("GET", "/s")[1]
        self.assertIn('id="bark-runtime"', page)
        self.assertIn('id="ntSet"', page)

        # 关掉：接口 404，设置里隐藏通知分类，页面不再注入 bark-runtime 和铃铛脚本，不推手机
        self.set('{"notify": false}')
        for path in ("/bark-panes", "/desktop-panes", "/bark-switch", "/notify-inbox"):
            self.assertEqual(self.req("GET", path)[0], 404, path)
        off_page = self.req("GET", "/s")[1]
        self.assertNotIn('id="bark-runtime"', off_page)
        self.assertNotIn('id="ntSet"', off_page)
        self.assertNotIn('data-cat="notify"', off_page)
        self.assertIsNone(tg_bark.key_for("chat"))

    def test_notify_events_dispatch_when_on_and_silent_when_off(self):
        called = []
        with mock.patch("tower_plugins.notify.mirror_native_notify.notify", side_effect=lambda it: called.append(it) or True):
            self.assertEqual(plugins.tell("remind_due", {"id": "r1", "title": "测试"}), 1)
            self.assertEqual(len(called), 1)
            self.set('{"notify": false}')
            self.assertEqual(plugins.tell("remind_due", {"id": "r2", "title": "测试2"}), 0)
            self.assertEqual(len(called), 1)

    def test_notify_stop_halts_background_loop(self):
        with mock.patch.object(mirror_bark, "_loop"):
            t = mirror_bark.start()
            self.assertIsNotNone(t)
            stop_ev = mirror_bark._STOP
            self.assertIsNotNone(stop_ev)
            self.assertFalse(stop_ev.is_set())
            mirror_bark.stop()
            self.assertTrue(stop_ev.is_set())
            self.assertIsNone(mirror_bark._THREAD)


if __name__ == "__main__":
    unittest.main()
