"""Magpie 模型声明表（窗口/思考档位）只读落盘：wb-local 不在 OpenCode 的 models.json 里，
窗口和 effort 只能从这里取。坏数据一律不覆盖旧文件。"""
import json, os, sys, tempfile, time, unittest, urllib.request
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_workbuddy_quota as wb

RAW = {"object": "list", "data": [
    {"id": "workbuddy-ai/deepseek-v4.1-flash", "display_name": "Deepseek-V4.1-Flash", "context_length": 1000000,
     "reasoning_levels": ["low", "high", "max"]},
    {"id": "auto/hy3", "context_length": 192000},
    {"id": 7},
    "not-a-row",
]}


class ModelsTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.path = self.dir / "magpie-models.json"
        p = mock.patch.dict(os.environ, {"TOWER_MAGPIE_MODELS": str(self.path)})
        p.start(); self.addCleanup(p.stop)
        wb._reset()
        self.addCleanup(wb._reset)

    def test_refresh_writes_declared_rows_only(self):
        with mock.patch.object(wb, "_fetch_models", return_value=RAW):
            self.assertTrue(wb.refresh_models())
        doc = json.loads(self.path.read_text())
        ids = [r["id"] for r in doc["data"]]
        self.assertEqual(ids, ["workbuddy-ai/deepseek-v4.1-flash", "auto/hy3"])
        self.assertEqual(doc["data"][0]["context_length"], 1000000)
        self.assertIn("fetched_at", doc)

    def test_bad_payload_keeps_previous_file(self):
        self.path.write_text(json.dumps({"data": [{"id": "keep", "context_length": 1}], "fetched_at": 1}))
        for bad in (None, {}, {"data": "x"}, {"data": [{"id": 3}]}, [1, 2]):
            with mock.patch.object(wb, "_fetch_models", return_value=bad):
                self.assertFalse(wb.refresh_models())
            self.assertEqual(json.loads(self.path.read_text())["data"][0]["id"], "keep")

    def test_failure_keeps_previous_file_and_never_writes_on_error(self):
        self.path.unlink(missing_ok=True)
        with mock.patch.object(wb, "_fetch_models", side_effect=OSError("down")):
            self.assertFalse(wb.refresh_models())
        self.assertFalse(self.path.exists())

    def test_refresh_is_throttled_by_window(self):
        with mock.patch.object(wb, "_fetch_models", return_value=RAW) as fetch:
            self.assertTrue(wb.refresh_models(now=1000.0))
            self.assertFalse(wb.refresh_models(now=1010.0))
            self.assertEqual(fetch.call_count, 1)
            self.assertTrue(wb.refresh_models(now=1000.0 + wb.MODELS_EVERY))

    def test_fetch_accepts_real_2xx_response(self):
        # 真实 HTTPResponse 没有 .status；只在 mock 上给它加属性能过、真实环境却全被丢掉的写法必须被抓出来。
        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def getcode(self):
                return 200

            def read(self, n=None):
                return json.dumps(RAW).encode()

        opener = mock.Mock()
        opener.open.return_value = Resp()
        with mock.patch.object(wb, "_opener", return_value=opener):
            self.assertEqual(wb._fetch_models()["data"][0]["id"], "workbuddy-ai/deepseek-v4.1-flash")

    def test_fetch_rejects_non_2xx_and_oversize(self):
        class Resp:
            def __init__(self, code=200, size=10):
                self.code, self.size = code, size

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def getcode(self):
                return self.code

            def read(self, n=None):
                return b"x" * self.size

        for resp, want in ((Resp(code=302), None), (Resp(code=500), None), (Resp(size=wb.MAX_BYTES + 1), None)):
            opener = mock.Mock()
            opener.open.return_value = resp
            with mock.patch.object(wb, "_opener", return_value=opener):
                self.assertIsNone(wb._fetch_models())

    def test_fetch_uses_no_proxy_no_redirect_and_timeout(self):
        with mock.patch.object(wb.urllib.request, "build_opener", wraps=wb.urllib.request.build_opener) as build:
            wb._opener()
        args = build.call_args.args
        self.assertTrue(any(isinstance(a, wb._NoRedirect) for a in args))
        self.assertEqual([a.proxies for a in args if isinstance(a, urllib.request.ProxyHandler)], [{}])
        self.assertEqual(wb.TIMEOUT, 2)
