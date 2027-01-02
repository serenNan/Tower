import io, json, os, sys, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_timing as mt  # noqa: E402
import mirror_server as srv  # noqa: E402
import tower_app.features.web.core.mirror_routes_s as routes  # noqa: E402


class TestTiming(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.log = Path(t.name) / "t.log"
        p = mock.patch.dict(os.environ, {"TOWER_MIRROR_TIMING": str(self.log)})
        p.start()
        self.addCleanup(p.stop)

    def lines(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def test_server_logs_pages_and_slow_skips_longpoll(self):
        mt.server("/s/w1%3Ap2", "/s/w1%3Ap2", 200, 66000, 0.1, "1.2.3.4")
        mt.server("/s/w1%3Ap2/m?wait=20&since=x", "/s/w1%3Ap2/m", 200, 10, 20.0, "1.2.3.4")  # 长轮询不记
        mt.server("/f/a/b.png", "/f/a/b.png", 200, 10, 0.01, "1.2.3.4")  # 快的静态文件不记
        mt.server("/s/w1%3Ap2/diff", "/s/w1%3Ap2/diff", 200, 10, 0.5, "1.2.3.4")  # 慢的记
        ls = self.lines()
        self.assertEqual(len(ls), 2)
        self.assertIn("srv    100ms 200   64KB 1.2.3.4", ls[0])
        self.assertTrue(ls[1].endswith("/s/w1%3Ap2/diff"))

    def test_client_validates(self):
        mt.client({"ms": ["158"], "p": ["/s/w1%3Ap2"], "w": ["s"]}, "1.2.3.4")
        mt.client({"ms": ["97"], "p": ["/s"], "w": ["n"]}, "1.2.3.4")
        mt.client({"ms": ["x"], "p": ["/s"], "w": ["s"]}, "1.2.3.4")
        mt.client({"ms": ["1"], "p": ["<script>"], "w": ["s"]}, "1.2.3.4")
        mt.client({"ms": ["1"], "p": ["/s"], "w": ["zz"]}, "1.2.3.4")
        ls = self.lines()
        self.assertEqual(len(ls), 2)
        self.assertIn("cli    158ms 切会话", ls[0])
        self.assertIn("整页打开", ls[1])

    def test_client_logs_cached_switch(self):
        mt.client({"ms": ["12"], "p": ["/s/w1%3Ap2"], "w": ["c"]}, "1.2.3.4")
        self.assertIn("cli     12ms 切会话秒显", self.lines()[0])

    def test_client_notes_home_screen_size(self):
        """从手机主屏图标打开的，日志里带上画面、屏幕、整页各多高：底部又空一截时看日志就知道差多少。"""
        for h in ("402x874/402x874/874", "402x874/402x874/874\n假的一行", "402x874"):
            mt.client({"ms": ["97"], "p": ["/s"], "w": ["n"], "h": [h]}, "1.2.3.4")
        self.assertEqual([line.split("1.2.3.4")[1].strip() for line in self.lines()], ["/s 画面/屏幕/整页 402x874/402x874/874", "/s", "/s"])  # 认不出的不写进日志

    def test_rotate(self):
        self.log.write_text("x" * (mt.MAX + 1))
        mt.client({"ms": ["1"], "p": ["/s"], "w": ["s"]}, "ip")
        self.assertTrue(self.log.with_suffix(".log.1").exists())
        self.assertEqual(len(self.lines()), 1)

    def test_post_logs_send_undo_and_model_without_slow_threshold(self):
        for route, code in (("send", 202), ("undo", 200), ("undo", 409), ("model", 200)):
            mt.post(f"/s/w1%3Ap2/{route}", code, 0.001, "1.2.3.4")
        ls = self.lines()
        self.assertEqual(len(ls), 4)
        for line, route, code in zip(ls, ("send", "undo", "undo", "model"), (202, 200, 409, 200)):
            self.assertRegex(line, r"^\d{2}-\d{2} \d{2}:\d{2}:\d{2} post")
            self.assertIn(f"1ms {code}", line)
            self.assertIn("pane=w1:p2", line)
            self.assertTrue(line.endswith(f"/s/w1%3Ap2/{route}"))

    def test_post_ignores_unrelated_or_invalid_routes(self):
        for path in ("/open", "/s/w1:p2/stop", "/s/invalid/send", "/s/w1:p2/send/extra"):
            mt.post(path, 200, 1, "1.2.3.4")
        self.assertEqual(self.lines(), [])

    def request(self, route, body=None, token=True, disconnect=None):
        handler = srv.Handler.__new__(srv.Handler)
        handler.command, handler.path = "POST", f"/s/w1%3Ap2/{route}?ignored=private-query"
        raw = json.dumps(body if body is not None else {"text": "private-message"}).encode()
        handler.headers = {"Host": "localhost", "Origin": "http://localhost", "Content-Length": str(len(raw)),
                           "X-Board-Token": srv.csrf("test-key") if token else "bad-token"}
        handler.server = SimpleNamespace(hosts={"localhost"})
        handler.client_address = ("1.2.3.4", 1234)
        handler.rfile, handler.wfile = io.BytesIO(raw), io.BytesIO()
        handler.send_response, handler.send_header, handler.end_headers = (mock.Mock() for _ in range(3))
        if disconnect == "body":
            handler.wfile = mock.Mock()
            handler.wfile.write.side_effect = BrokenPipeError("client disconnected")
        elif disconnect:
            getattr(handler, disconnect).side_effect = ConnectionResetError("client disconnected")
        handler._pane = mock.Mock(return_value={"id": "w1:p2"})
        with mock.patch.object(srv, "read_key", return_value="test-key"), \
                mock.patch.object(srv.sess, "send", return_value=(202, "private-message")), \
                mock.patch.object(routes.mirror_undo, "undo", return_value=(409, "private-response")):
            handler.do_POST()
        return handler.send_response.call_args.args[0]

    def test_handler_records_success_and_failure_without_message_or_query(self):
        self.assertEqual(self.request("send"), 202)
        self.assertEqual(self.request("undo"), 409)
        self.assertEqual(self.request("send", token=False), 403)
        self.assertEqual(self.request("undo", body={"bad": "private-body"}), 400)
        ls = self.lines()
        self.assertEqual(len(ls), 4)
        for line, code in zip(ls, (202, 409, 403, 400)):
            self.assertIn(str(code), line)
            self.assertIn("pane=w1:p2", line)
            self.assertNotIn("private", line)


if __name__ == "__main__":
    unittest.main()
