"""手机附件：POST /s/<pane>/upload 的校验与落盘，页面输入栏的附件件，send 正文格式。herdr 一律 mock。"""
import http.client, io, json, os, re, shutil, subprocess, tempfile, time, unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

from tests import test_mirror_server as T
import mirror_server as srv
import tower_app.features.web.chat.mirror_upload as up

PANE = "/s/w1%3Ap1/upload"
SESS = [("一号", [dict(id="w1:p1", name="n", status="空闲", color="#888", sid="s", agent="claude")])]


class TestUpload(T.Base):
    def setUp(self):
        super().setUp()
        self.dir = self.tmp / "uploads"
        for p in (mock.patch.dict(os.environ, {"TOWER_UPLOAD_DIR": str(self.dir)}),
                  mock.patch.object(srv.sess, "sessions", return_value=SESS)):
            p.start()
            self.addCleanup(p.stop)

    def post(self, body=b"hello", path=PANE, name="a.png", token="ok", origin="ok", **hdr):
        h = {"Content-Type": "application/octet-stream", "Origin": "http://" + self.host if origin == "ok" else origin}
        if token:
            h["X-Board-Token"] = srv.csrf(T.KEY) if token == "ok" else token
        if name is not None:
            h["X-Filename"] = quote(name)
        h.update(hdr)
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request("POST", path, body=body, headers=h)
        r = c.getresponse()
        out = r.status, r.read().decode()
        c.close()
        return out

    def files(self):
        return [p for p in self.dir.rglob("*") if p.is_file()] if self.dir.exists() else []

    def test_ok_saved_under_day_dir_with_time_prefix(self):
        code, body = self.post(b"\x89PNGdata", name="照片 1.png")
        path = Path(json.loads(body)["path"])
        self.assertEqual(code, 200)
        self.assertEqual(path.read_bytes(), b"\x89PNGdata")
        self.assertEqual(path.parent.parent, self.dir)
        self.assertEqual(path.parent.name, time.strftime("%Y%m%d"))
        self.assertRegex(path.name, r"^\d{6}-照片 1\.png$")

    def test_same_second_same_name_not_overwritten(self):
        a = json.loads(self.post(b"1", name="x.txt")[1])["path"]
        b = json.loads(self.post(b"2", name="x.txt")[1])["path"]
        self.assertEqual((Path(a).read_bytes(), Path(b).read_bytes()), (b"1", b"2"))
        self.assertEqual(len(self.files()), 2)

    def test_rejections_write_nothing(self):
        self.assertEqual(self.post(token=None)[0], 403)
        self.assertEqual(self.post(token="bad")[0], 403)
        self.assertEqual(self.post(origin="http://evil.com")[0], 403)
        self.assertEqual(self.post(Host="evil.example")[0], 404)
        self.assertEqual(self.post(path="/s/w9%3Ap9/upload")[0], 404)  # 列不到的会话
        self.assertEqual(self.post(path="/s/..%2f/upload")[0], 404)
        self.assertEqual(self.post(body=b"")[0], 400)
        self.assertEqual(self.files(), [])

    def test_truncated_body_is_rejected_and_cleaned(self):
        """Content-Length 说有 N 字节但实际读不满：回 400，不留半截文件（上传不限大小，不再有 413）。"""
        code, _ = up.handle({"Content-Length": "10", "X-Filename": "a.txt"}, io.BytesIO(b"x" * 4), True)
        self.assertEqual(code, 400)
        self.assertEqual(self.files(), [])

    def test_name_traversal_stays_inside(self):
        for name in ("../../x", "..\\..\\evil.sh", "/etc/passwd", "....//..//y.txt", ".hidden", "a\x00b\nc.txt", ""):
            code, body = self.post(name=name)
            p = Path(json.loads(body)["path"]).resolve()
            self.assertEqual(code, 200, name)
            self.assertTrue(str(p).startswith(str(self.dir.resolve()) + os.sep), name)
            self.assertNotIn("..", p.name)
            self.assertFalse(p.name.split("-", 1)[1].startswith("."), name)
        self.assertFalse((self.tmp / "x").exists())

    def test_safe_name_rules(self):
        self.assertEqual(up.safe_name("../../x"), "x")
        self.assertEqual(up.safe_name(".bashrc"), "bashrc")
        self.assertEqual(up.safe_name("a\x07b.txt"), "ab.txt")
        self.assertEqual(up.safe_name("   "), "file")
        n = up.safe_name("长" * 200 + ".pdf")
        self.assertEqual((len(n), n.endswith(".pdf")), (80, True))

    def test_default_dir_is_main_repo_local(self):
        with mock.patch.dict(os.environ, {"TOWER_UPLOAD_DIR": ""}):
            self.assertEqual(up.upload_dir(), up.docs.main_repo() / ".local" / "uploads")
            self.assertNotIn(".claude/worktrees", str(up.upload_dir()))


class TestSendBody(T.Base):
    """前端拼的正文：<文字>\\n\\n[附 N 个文件]\\n路径…，原样经 /send 交给 herdr。"""

    def test_page_has_attach_ui_and_format(self):
        from tower_app.features.web.chat.mirror_sessions_ui import JS, SAY
        html = SAY + JS
        for s in ('id="plus"', 'type="file" id="fil" multiple', 'id="atts"', "[附 ", "/upload", "body:file", "encodeURIComponent(file.name)"):
            self.assertIn(s, html)
        self.assertNotIn("[手机发来", html)  # 发出去的不用旧标签；引用旧消息时还认得它
        self.assertIn("connect-src 'self'", srv.CSP_BOARD)

    @unittest.skipUnless(shutil.which("node"), "没有 node")
    def test_page_js_parses(self):
        """内联 JS 语法错整页就死（曾因 \\n 转义写错）：用 node --check 守住。"""
        from tower_app.features.web.chat.mirror_sessions_ui import JS
        scripts = re.findall(r"<script\b[^>]*>(.*?)</script\s*>", JS, re.DOTALL | re.IGNORECASE)
        self.assertGreaterEqual(len(scripts), 1)
        with tempfile.TemporaryDirectory() as d:
            for i, script in enumerate(scripts):
                with self.subTest(script=i):
                    f = Path(d) / f"page-{i}.js"
                    f.write_text(script, encoding="utf-8")
                    r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
                    self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
