"""forecast 插件：开关切换、/observer/m 404、HTML 片段消失、核心会话态独立可用。"""
import unittest
from pathlib import Path
from unittest import mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from feature_file import FeatureFile  # noqa: E402
from test_mirror_server import Base, srv  # noqa: E402

from tower_app.features.web.chat import mirror_sessions_ui as ui  # noqa: E402
from tower_app.features.web.core import mirror_plugins as plugins, small_model  # noqa: E402
from tower_app.features.web.home import session_state  # noqa: E402
from tower_plugins.forecast import observer_estimate  # noqa: E402


class ForecastPluginTest(FeatureFile):
    def test_manifest_and_hooks_toggle(self):
        one = next(p for p in plugins.ALL if p.id == "forecast")
        self.assertEqual((one.name, one.category, one.icon), ("进度预测", "tasks", "hourglass"))
        self.set("{}")
        self.assertIn(".obs-estimate", ui.page_css())
        self.assertIn("/observer/m", plugins.ask("forecast.html", default="", safe=True))
        self.assertIn("data-observer=", plugins.ask("forecast.form_attrs", {"id": "p1"}, False, default="", safe=True))
        self.set('{"forecast": false}')
        self.assertNotIn(".obs-estimate", ui.page_css())
        self.assertEqual(plugins.ask("forecast.html", default="", safe=True), "")
        self.assertEqual(plugins.ask("forecast.form_attrs", {"id": "p1"}, False, default="", safe=True), "")

    def test_core_session_state_is_independent(self):
        self.assertEqual(session_state.state_of({"id": "p1", "status": "在跑"}), "推进中")
        self.assertEqual(session_state.state_of({"id": "p1", "status": "等确认"}), "等你点选")
        self.assertEqual(session_state.state_of({"id": "p1", "status": "空闲", "line": "you"}), "待你指示")
        self.assertEqual(session_state.state_of({"id": "p1", "status": "空闲"}), "空闲")

    def test_classify_keeps_default_url_model(self):
        import json, os, tempfile
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_SMALL_MODEL_FILE": str(tmp / "small-model.json"),
            "TOWER_SMALL_MODEL_URL": "",
            "TOWER_SMALL_MODEL_MODEL": "",
            "TOWER_SMALL_MODEL_KEY": "",
            "TOWER_TODO_DS_URL": "",
            "TOWER_TODO_DS_MODEL": "",
            "TOWER_TODO_DS_KEY": "",
        }))
        seen = {}
        class _Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self):
                body = json.dumps({"0": {"stage": "开发", "percent": 40, "eta": "1–3分钟", "confidence": "高"}}, ensure_ascii=False)
                return json.dumps({"choices": [{"message": {"content": body}}], "usage": {}}).encode()
        def fake_open(req, timeout=None):
            seen["url"] = req.full_url
            seen["body"] = json.loads(req.data.decode())
            return _Resp()
        with mock.patch.object(small_model.urllib.request, "urlopen", side_effect=fake_open):
            res = observer_estimate.classify([{"req_text": "改个样式", "ops_total": 2, "ops": ["读"]}])
        self.assertEqual(res, [("开发", 40, "1–3分钟")])
        self.assertEqual(seen["url"], "http://127.0.0.1:3425/v1/chat/completions")
        self.assertEqual(seen["body"]["model"], "auto/deepseek-v4.1-flash")


class ForecastRouteTest(Base, FeatureFile):
    def setUp(self):
        Base.setUp(self)
        FeatureFile.setUp(self)

    def test_observer_route_404_when_off(self):
        self.set("{}")
        with mock.patch.object(srv.sess, "sessions", return_value=[]):
            self.assertEqual(self.req("GET", "/observer/m")[0], 200)
        self.set('{"forecast": false}')
        self.assertEqual(self.req("GET", "/observer/m")[0], 404)


if __name__ == "__main__":
    unittest.main()
