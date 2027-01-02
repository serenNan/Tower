"""停放整链（真 HTTP）：真起 mirror_server、真写 .local/parking、假 herdr 与假台账。

核的事：/parking 与 /parking/m 要 CSRF 头也照样能读（GET 不需 token）；三个 POST 必须过完整防护链
（Host -> Origin -> X-Board-Token），不合就 403/404，且不产生任何作业文件。
"""
import http.client
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
_spec = importlib.util.spec_from_file_location("mirror_server", SD / "mirror_server.py")
srv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(srv)

KEY = "park-key"
PARK_ID = "11111111-2222-3333-4444-555555555555"


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = d = Path(t.name)
        (d / "out").mkdir()
        (d / "parking").mkdir()
        (d / "jobs").mkdir()
        self.keyf = d / "key"
        self.keyf.write_text(KEY)
        self.tok = srv.csrf(KEY)
        self.tasks = d / "tasks.json"
        self.tasks.write_text(json.dumps({"version": 1, "next_id": 9, "tasks": [
            {"id": 7, "title": "货代规则修复", "state": "running", "hub": "work", "space": "w3J",
             "company": "乙方", "cat": "fix", "pane": "w3J:p1", "model": "opus", "effort": "medium"}]}),
            encoding="utf-8")
        env = {"TOWER_BOARD_OUT": str(d / "out"), "TOWER_MIRROR_KEY_FILE": str(self.keyf),
               "TOWER_MIRROR_ROOTS": "{}", "TOWER_TASKS_FILE": str(self.tasks),
               "TOWER_BOARD_STATUS_DIR": str(d / "nostatus"), "TOWER_MIRROR_PINS": str(d / "pins.json"),
               "TOWER_USAGE_CACHE": str(d / "q.json"), "TOWER_MIRROR_TIMING": str(d / "t.log"),
               "TOWER_DOCS_SEEN": str(d / "seen.json"), "TOWER_ISSUES_DIR": str(d / "issues"),
               "TOWER_COMPANIES_FILE": str(d / "c.md"), "TOWER_COMPANIES_DIR": str(d / "c"),
               "TOWER_PARKING_ROOT": str(d / "parking"), "TOWER_PARKING_JOBS": str(d / "jobs"),
               "TOWER_AGENT_MESSAGES_DB": str(d / "none.sqlite3")}
        for p in (mock.patch.dict(os.environ, env),
                  mock.patch.object(srv.sess, "_SESSION_CACHE", None),
                  mock.patch.object(srv.sess.pb, "_herdr", lambda *a: None),
                  mock.patch.object(srv.sess.appr, "read_screen", return_value=None)):
            p.start()
            self.addCleanup(p.stop)
        self.s = srv.ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        self.host = f"127.0.0.1:{self.s.server_address[1]}"
        self.s.hosts = {self.host}
        threading.Thread(target=self.s.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True).start()  # 默认 0.5s 轮询，shutdown 要多等半拍
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)

    def req(self, method, path, body=None, **hdr):
        c = http.client.HTTPConnection(self.host, timeout=10)
        data = None if body is None else json.dumps(body)
        h = {"Origin": f"http://{self.host}"}
        h.update(hdr)
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        out = r.status, r.read().decode(errors="replace"), r
        c.close()
        return out

    def post(self, path, body=None, tok=True):
        hdr = {"X-Board-Token": self.tok} if tok else {}
        return self.req("POST", path, body if body is not None else {"confirm": True}, **hdr)


class TestParkingRoutes(Base):
    def test_parking_page_loads_without_token(self):
        code, page, r = self.req("GET", "/parking")
        self.assertEqual(code, 302, page[:200])
        self.assertEqual(r.getheader("Location"), "/ledger?view=parked")
        code, page, r = self.req("GET", r.getheader("Location"))
        self.assertEqual(code, 200, page[:200])
        self.assertIn("pk-list", page)
        self.assertIn("connect-src", r.getheader("Content-Security-Policy") or "")

    def test_parking_page_allows_self_fetch(self):
        # /parking 自己 fetch('/parking/m')：CSP 落成 connect-src 'none' 页面就常亮离线红条
        code, page, r = self.req('GET', '/ledger?view=parked')
        self.assertEqual(code, 200)
        csp = r.getheader('Content-Security-Policy') or ''
        self.assertIn("connect-src 'self'", csp)
        self.assertNotIn("connect-src 'none'", csp)

    def test_parking_page_uses_short_html_cache_whitelist(self):
        code, page, r = self.req("GET", "/parking")
        self.assertEqual(code, 302)
        self.assertEqual(r.getheader("Location"), "/ledger?view=parked")
        self.assertEqual(r.getheader("Cache-Control"), "no-store",
                         "旧停放跳转不可缓存，以免保留过时入口")

    def test_feed_is_json(self):
        code, body, _ = self.req("GET", "/parking/m")
        self.assertEqual(code, 200)
        got = json.loads(body)
        self.assertIn("rows", got)
        self.assertIn("html", got)

    def test_status_unknown_is_404_and_leaks_nothing(self):
        code, body, _ = self.req("GET", f"/parking/{PARK_ID}/status")
        self.assertEqual(code, 404)
        self.assertNotIn("nonce", body)

    def test_post_park_requires_csrf_token(self):
        code, body, _ = self.post("/s/w3J:p1/park", tok=False)
        self.assertEqual(code, 403, body)
        self.assertEqual(list((self.tmp / "jobs").iterdir()), [])

    def test_post_park_requires_same_origin(self):
        hdr = {"X-Board-Token": self.tok, "Origin": "http://evil.example"}
        code, body, _ = self.req("POST", "/s/w3J:p1/park", {"confirm": True}, **hdr)
        self.assertEqual(code, 403, body)

    def test_post_park_refuses_extra_keys(self):
        code, body, _ = self.post("/s/w3J:p1/park", {"confirm": True, "pane": "w3J:p1"})
        self.assertEqual(code, 400, body)

    def test_post_park_unknown_pane_404(self):
        code, body, _ = self.post("/s/w3J:pQ/park")
        self.assertEqual(code, 404, body)
        self.assertEqual(list((self.tmp / "jobs").iterdir()), [])

    def test_post_resume_body_and_unknown_id(self):
        self.assertEqual(self.post(f"/parking/{PARK_ID}/resume", {"confirm": False})[0], 400)
        self.assertEqual(self.post(f"/parking/{PARK_ID}/resume")[0], 404)
        self.assertEqual(self.post("/parking/not-a-uuid/resume")[0], 404)

    def test_parking_paths_not_in_post_allowlist_404(self):
        self.assertEqual(self.post("/parking")[0], 404)
        self.assertEqual(self.post("/parking/m")[0], 404)


if __name__ == "__main__":
    unittest.main()
