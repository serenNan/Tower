import html
import http.client
import json
import re
from pathlib import Path

from tests import test_mirror_upload as uploads
from unittest import mock


class SessionFileTests(uploads.T.Base):
    post = uploads.TestUpload.post

    def setUp(self):
        super().setUp()
        self.dir = self.tmp / "uploads"
        self.enterContext(mock.patch.dict("os.environ", {"TOWER_UPLOAD_DIR": str(self.dir)}))
        self.enterContext(mock.patch.object(uploads.srv.sess, "sessions", return_value=uploads.SESS))

    def test_external_and_forged_paths_have_no_download(self):
        from tower_app.features.web.chat import session_files
        self.assertFalse(session_files.cards(str(self.keyf)))
        self.assertEqual(self.req("GET", "/session-file/fake/uploads/file")[0], 404)

    def test_assistant_delivery(self):
        from tower_app.features.web.chat import session_files
        folder = self.tmp / ".local/handoff"
        folder.mkdir(parents=True)
        file = folder / "复核 稿 (终版).zip"
        file.write_bytes(b"PK")
        with mock.patch.object(session_files, "main_repo", return_value=self.tmp):
            self.assertIn("分享原文件", session_files.cards(f"[下载]({file})"))

    def test_handoff_page_card_opens_reader_in_top_window(self):
        """讲解目录里的 .html/.md（有没有讲解页标记都算）：主链接走 /docs/r?doc=…并 target=_top，分享仍走签名原文件。"""
        from tower_app.features.web.chat import session_files
        folder = self.tmp / ".local/handoff"
        folder.mkdir(parents=True)
        for name, body in (("奶粉增重比价.html", "<p>x</p>"), ("#9 方案.md", "<!-- 讲解页 -->\n# 方案\n"), ("交接书.md", "# 交接书\n")):
            file = folder / name
            file.write_text(body, encoding="utf-8")
            with mock.patch.object(session_files, "main_repo", return_value=self.tmp), mock.patch.dict(
                    "os.environ", {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(folder)})}):
                out = session_files.cards(f"[下载]({file})")
            main = re.search(r'<a class="sf-file" href="([^"]+)"([^>]*)>', out)
            self.assertIsNotNone(main, name)
            self.assertTrue(main[1].startswith("/docs/r?doc=tower%2F"), main[1])
            self.assertNotIn("/session-file/", main[1])
            self.assertIn('target="_top"', main[2])
            share = re.search(r'<a class="sf-share" href="([^"]+)"', out)
            self.assertTrue(share[1].startswith("/session-file/"))
            self.assertTrue(share[1].endswith("?share=1"))

    def test_non_page_files_keep_signed_download_link(self):
        """讲解目录里的 PDF、下划线开头的内部稿，和讲解目录外的 html/md 仍是 /session-file/ ，不加 target。"""
        from tower_app.features.web.chat import session_files
        folder = self.tmp / ".local/handoff"
        folder.mkdir(parents=True)
        pdf = folder / "报价单.pdf"
        pdf.write_bytes(b"%PDF")
        brief = folder / "_brief.md"
        brief.write_text("# 内部稿\n", encoding="utf-8")
        html = self.dir / "20240101/x.html"
        html.parent.mkdir(parents=True, exist_ok=True)
        html.write_text("<p>x</p>", encoding="utf-8")
        note = self.dir / "20240101/笔记.md"
        note.write_text("# 笔记\n", encoding="utf-8")
        with mock.patch.object(session_files, "main_repo", return_value=self.tmp), mock.patch.dict(
                "os.environ", {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(folder)})}):
            for file in (pdf, brief, html, note):
                out = session_files.cards(f"[下载]({file})")
                main = re.search(r'<a class="sf-file" href="([^"]+)"([^>]*)>', out)
                self.assertTrue(main[1].startswith("/session-file/"), main[1])
                self.assertNotIn("target=", main[2])
                self.assertIn('class="sf-share"', out)

    def test_file_card_icon_uses_colored_kind_key(self):
        from tower_app.features.web.chat import session_files
        import tower_app.features.sessions.launch.mirror_filecard as fc
        folder = self.tmp / ".local/handoff"
        folder.mkdir(parents=True)
        for name, want in (("说明.html", "doc"), ("报价.pdf", "pdf"), ("清单.xlsx", "excel"), ("合同.docx", "word"), ("归档.zip", "file")):
            f = folder / name
            f.write_bytes(b"ok")
            with mock.patch.object(session_files, "main_repo", return_value=self.tmp):
                out = session_files.cards(f"[下载]({f})")
            self.assertIn(f'class="sf-icon" data-ak="{want}"', out, name)
            self.assertNotIn("--sf-blue", out)
        self.assertNotIn("--sf-blue", fc.CSS)
        self.assertIn(".session-file:has(.sf-file)", fc.CSS)
        self.assertIn(".session-file:has(.sf-file) .sf-share{display:none}", fc.CSS)

    def test_inline_picture_and_file_row_without_machine_paths(self):
        from tower_app.features.web.chat.mirror_bubbles import _bubble
        png = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + (640).to_bytes(4, "big") + (480).to_bytes(4, "big") + bytes(50)
        first = json.loads(self.post(png, name="照片.png")[1])["path"]
        second = json.loads(self.post(bytes(2048), name="告诉管家.shortcut")[1])["path"]
        msg = _bubble("me", "", f"请查收\n[附 2 个文件]\n{first}\n{second}", pane="p")[1]
        visible = msg.split('<div class="in">')[1]
        self.assertNotIn(str(self.dir), visible)
        self.assertNotIn("[附 2 个文件]", visible)
        self.assertIn('class="sf-photo shot"', visible)
        self.assertIn('<img style="--iw:640;--ih:480" loading="lazy" src="/session-file/', visible)
        self.assertIn("2 KB", visible)
        self.assertEqual(visible.count('class="sf-file"'), 1)
        picture = re.search(r'<img[^>]*src="([^"]+\?preview=1)"', visible)[1]
        c = http.client.HTTPConnection(self.host)
        c.request("GET", html.unescape(picture))
        r = c.getresponse()
        self.assertEqual((r.status, r.getheader("Content-Type"), r.read()), (200, "image/png", png))
        c.close()

    def test_upload_card_download(self):
        from tower_app.features.web.chat.mirror_bubbles import _bubble
        for name in ("无扩展名", "一 份.xyz", "图.png"):
            payload = b"\x00\xfforiginal"
            path = json.loads(self.post(payload, name=name)[1])["path"]
            for role in ("me", "ai"):
                rendered = _bubble(role, "", "[附 1 个文件]\n" + path, pane="w1:p1")[1]
                link = re.search(r'href="(/session-file/[^"]+)"', rendered)
                self.assertIsNotNone(link)
                self.assertIn("分享原文件", rendered)
                url = html.unescape(link[1])
                conn = http.client.HTTPConnection(self.host)
                conn.request("GET", url)
                res = conn.getresponse()
                self.assertEqual((res.status, res.read()), (200, payload))
                self.assertIn("attachment;", res.getheader("Content-Disposition"))
                conn.close()
            original = Path(path)
            original.write_bytes(b"new version")
            self.assertEqual(self.req("GET", url)[0], 404)
            original.unlink()
            original.symlink_to(__file__)
            conn = http.client.HTTPConnection(self.host)
            conn.request("GET", url)
            self.assertEqual(conn.getresponse().status, 404)
            conn.close()
