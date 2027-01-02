"""tg_bark.py 的单测：mock urlopen，不真调网络。key 读取优先级、URL 编码、
异常吞掉写日志走 tg_topic_common._log（同一份，用 mock.patch.object 打）。"""
import http.server
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO / "skills/central-hub/scripts"
SCRIPT = REPO / "tower_plugins/notify/tg_bark.py"

sys.path.insert(0, str(SCRIPTS_DIR))  # tg_bark.py 依赖 tower_app.features.notify.tg.tg_topic_common
_spec = importlib.util.spec_from_file_location("tg_bark", SCRIPT)
bark = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bark)


class Base(unittest.TestCase):
    def _patch_env(self, key, value):
        old = os.environ.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
        self.addCleanup(lambda: (os.environ.pop(key, None) if old is None
                                  else os.environ.__setitem__(key, old)))

    def setUp(self):
        self._patch_env("BARK_KEY", None)
        self._patch_env("TOWER_BARK_ENV", None)


class TestLoadKey(Base):
    def test_env_var_wins(self):
        self._patch_env("BARK_KEY", "envkey")
        self.assertEqual(bark._load_key(), "envkey")

    def test_falls_back_to_env_file(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bark.env"
            p.write_text("BARK_KEY=filekey\n", encoding="utf-8")
            self._patch_env("TOWER_BARK_ENV", str(p))
            self.assertEqual(bark._load_key(), "filekey")

    def test_missing_key_returns_none(self):
        self._patch_env("TOWER_BARK_ENV", "/no/such/file.env")
        self.assertIsNone(bark._load_key())


class TestNotify(Base):
    def test_no_key_is_silent_noop(self):
        self._patch_env("TOWER_BARK_ENV", "/no/such/file.env")
        with mock.patch.object(bark, "_urlopen") as m:
            bark.bark_notify("title", "body")
        m.assert_not_called()

    def test_content_goes_in_the_request_body(self):
        self._patch_env("BARK_KEY", "k1")
        seen = {}

        class FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b""

        def fake_urlopen(req, timeout=None):
            seen.clear()
            seen.update(to=req.full_url, timeout=timeout, **json.loads(req.data))
            return FakeResp()

        with mock.patch.object(bark, "_urlopen", side_effect=fake_urlopen):
            bark.bark_notify("#1 标题", "正文 a/b?c")
        self.assertEqual(seen, {"to": "https://api.day.app/push", "timeout": bark.SEND_TIMEOUT, "device_key": "k1", "title": "#1 标题",
                                "body": "正文 a/b?c", "level": "timeSensitive", "group": "Tower"})
        with mock.patch.object(bark, "_urlopen", side_effect=fake_urlopen):
            bark.bark_notify("t", "b", "workbuddy", "/s?go=relogin")  # App 只认一整个 path 参数，里面的 ? 要转义
        self.assertEqual(seen["url"], "towermirror://open?path=%2Fs%3Fgo%3Drelogin")

    def test_long_message_reaches_a_server_that_limits_the_header(self):
        """真起一个和 Bark 一样限长的服务器（网址加请求头过 4096 字节就 431）：夜测那么长的中文消息也得整条收到。"""
        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def answer(self):
                size = len(self.raw_requestline) + len(str(self.headers).encode())
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if size <= 4096:
                    got.append(json.loads(body))
                self.send_response(431 if size > 4096 else 200)
                self.end_headers()
            do_GET = do_POST = answer

            def log_message(self, *_):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self._patch_env("BARK_KEY", "k1")
        text = "今天凌晨的全量测试坏了" * 70
        real, home = bark._urlopen, f"http://127.0.0.1:{server.server_port}"

        def local(req, timeout):
            if isinstance(req, str):  # 旧写法：内容全在网址里
                return real(req.replace("https://api.day.app", home), timeout)
            return real(urllib.request.Request(req.full_url.replace("https://api.day.app", home), req.data, dict(req.header_items())), timeout)
        with mock.patch.object(bark, "_urlopen", local), mock.patch.object(bark, "_log"):
            self.assertIs(bark.notify("Tower 每晚测试", text, "nightly", "", 5), True)
        self.assertEqual(got[0]["body"], text)

    def test_refusal_code_is_logged(self):
        self._patch_env("BARK_KEY", "k1")
        with tempfile.TemporaryDirectory() as td:
            self._patch_env("TG_TOPIC_LOG", f"{td}/a.log")
            err = urllib.error.HTTPError("u", 431, "", {}, None)
            self.addCleanup(err.close)
            with mock.patch.object(bark, "_urlopen", side_effect=err):
                self.assertIs(bark.bark_notify("t", "b"), False)
            self.assertIn("HTTPError 431", Path(td, "a.log").read_text())

    def test_urlopen_exception_does_not_raise_and_logs(self):
        self._patch_env("BARK_KEY", "k1")
        with mock.patch.object(bark, "_urlopen",
                                side_effect=urllib.error.URLError("boom")), \
             mock.patch.object(bark, "_log") as log_mock:
            self.assertIs(bark.notify("title", "body"), False)  # 不抛异常，但要让调用方知道没发出去
        log_mock.assert_called_once()
        self.assertEqual(log_mock.call_args[0][0], "bark")


class TestStripAndTruncate(unittest.TestCase):
    def test_strip_md2_escapes(self):
        self.assertEqual(bark._strip_md2_escapes(r"*#1 标题*\."), "*#1 标题*.")

    def test_no_backslash_is_noop(self):
        self.assertEqual(bark._strip_md2_escapes("普通文本 100%"), "普通文本 100%")

    def test_short_text_not_truncated(self):
        self.assertEqual(bark._truncate_bytes("短文本"), "短文本")

    def test_long_text_truncated_at_byte_boundary(self):
        text = "中" * 2000  # 每字 3 字节，远超 3000 字节上限
        out = bark._truncate_bytes(text, limit=3000)
        self.assertTrue(out.endswith("…"))
        self.assertLessEqual(len((out[:-1]).encode("utf-8")), 3000)


class TestNotifyText(Base):
    """notify()/notify_task()：正文=去转义+超限截断后的 TG 消息全文；恒不抛异常。"""

    def test_notify_passes_stripped_body_to_bark_notify(self):
        self._patch_env("BARK_KEY", "k1")
        with mock.patch.object(bark, "bark_notify") as m:
            bark.notify("总管", r"*一句话*\.")
        m.assert_called_once_with("总管", "*一句话*.", "tg", "", bark.SEND_TIMEOUT)

    def test_notify_task_builds_id_title(self):
        with mock.patch.object(bark, "bark_notify") as m:
            bark.notify_task({"id": 1, "title": "乙方回填"}, "已修好")
        m.assert_called_once_with("#1 乙方回填", "已修好", "tg", "", bark.SEND_TIMEOUT)

    def test_notify_exception_swallowed(self):
        with mock.patch.object(bark, "bark_notify", side_effect=RuntimeError("boom")):
            bark.notify("title", "body")  # 不应抛异常

    def test_cli_main_calls_notify(self):
        with mock.patch.object(bark, "notify") as m:
            bark._cli_main(["总管", "正文"])
        m.assert_called_once_with("总管", "正文")

    def test_cli_main_missing_args_noop(self):
        with mock.patch.object(bark, "notify") as m:
            bark._cli_main(["只有标题"])
        m.assert_not_called()


if __name__ == "__main__":
    unittest.main()
