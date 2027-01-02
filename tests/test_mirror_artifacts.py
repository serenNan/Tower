"""会话产物归集：讲解页 + 对话里交付的文件/图片 -> 一张去重、按时间倒序、只走白名单的只读清单。"""
import json
import os
import re
import sys
import tempfile
import unittest
import tower_app.features.web.chat.mirror_panel as _docs_panel
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_artifacts as arts
import tower_app.features.web.chat.mirror_panel as mirror_panel
from tower_app.features.web.chat import session_files

PNG = b"\x89PNG\r\n\x1a\n" + bytes(40)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))
        self.handoff, self.delivery, self.up = self.tmp / "handoff", self.tmp / "delivery", self.tmp / "up"
        for d in (self.handoff, self.delivery, self.up / "20260101"):
            d.mkdir(parents=True)
        key = self.tmp / "key"
        key.write_text("k" * 32)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_KEY_FILE": str(key),
                                                       "TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.handoff)})}))
        roots = {"uploads": self.up, "handoff": self.handoff, "delivery": self.delivery, "exports": self.tmp / "none"}
        self.enterContext(mock.patch.object(session_files, "_roots", return_value=roots))
        self.enterContext(mock.patch.object(session_files, "main_repo", return_value=self.tmp))
        arts._META.clear()

    def bubble(self, *paths, role="ai"):
        cards = "".join(session_files.cards(f"[下载]({p})") for p in paths)
        return ("b1", f'<div class="b {role}" data-id="b1"><div class="in">{cards}</div></div>')

    def write(self, folder, name, body=b"x", mt=None):
        f = folder / name
        f.write_bytes(body if isinstance(body, bytes) else body.encode())
        if mt:
            os.utime(f, (mt, mt))
        return f


class DocItems(Base):
    def test_old_versions_dropped_and_fields_complete(self):
        page = self.write(self.handoff, "方案.html", "<p>x</p>")
        docs = [{"key": "tower/方案.html", "url": "/f/tower/%E6%96%B9%E6%A1%88.html", "title": "方案", "old": False, "unread": True, "mt": 100},
                {"key": "tower/旧.html", "url": "/f/tower/x", "title": "旧", "old": True, "unread": False, "mt": 200}]
        with mock.patch.object(arts.mirror_docs, "locate", return_value=str(page)):
            out = arts.doc_items(docs)
        self.assertEqual([x["id"] for x in out], ["d:tower/方案.html"])
        d = out[0]
        self.assertEqual((d["kind"], d["title"], d["unread"], d["mt"], d["ext"], d["size"]), ("doc", "方案", True, 100, "html", 8))
        self.assertEqual(d["reader_url"], "/docs/r?doc=tower%2F%E6%96%B9%E6%A1%88.html")
        self.assertTrue(d["url"].startswith("/f/tower/"))

    def test_display_path_collapses_home(self):
        home = os.path.expanduser("~")
        self.assertEqual(arts.tilde(home + "/Projects/x.md"), "~/Projects/x.md")
        self.assertEqual(arts.tilde("/opt/x.md"), "/opt/x.md")
        self.assertNotIn(home, arts.tilde(home + "/a"))

    def test_unlocatable_doc_still_listed_with_key_as_path(self):
        docs = [{"key": "tower/x.md", "url": "/f/tower/x.md", "title": "x", "mt": 1}]
        with mock.patch.object(arts.mirror_docs, "locate", return_value=None):
            out = arts.doc_items(docs)
        self.assertEqual((out[0]["path"], out[0]["size"]), ("tower/x.md", None))


class FileItems(Base):
    def test_delivery_file_image_and_user_bubble(self):
        pdf = self.write(self.delivery, "报价 (终).pdf", b"%PDF-1.4 ....", 1000)
        img = self.write(self.delivery, "截图.png", PNG, 2000)
        got = arts.file_items([self.bubble(pdf, img)])
        by = {x["title"]: x for x in got}
        self.assertEqual(set(by), {"报价 (终).pdf", "截图.png"})
        f, i = by["报价 (终).pdf"], by["截图.png"]
        self.assertEqual((f["kind"], f["ext"], f["size"], f["unread"], f["reader_url"]), ("file", "pdf", 13, False, ""))
        self.assertEqual((i["kind"], i["mt"]), ("image", 2000))
        self.assertTrue(f["url"].startswith("/session-file/") and "?" not in f["url"])
        self.assertTrue(i["url"].endswith("?preview=1"))
        self.assertTrue(f["path"].endswith("delivery/报价 (终).pdf"))
        # 「你」的气泡里的上传件不算 AI 产物
        self.assertEqual(arts.file_items([self.bubble(pdf, role="me")]), [])

    def test_handoff_page_becomes_doc_with_reader_and_file_url(self):
        page = self.write(self.handoff, "奶粉增重比价.html", "<p>x</p>", 500)
        got = arts.file_items([self.bubble(page)])
        self.assertEqual(len(got), 1)
        d = got[0]
        self.assertEqual((d["kind"], d["id"]), ("doc", "d:tower/" + "奶粉增重比价.html"))
        self.assertTrue(d["reader_url"].startswith("/docs/r?doc=tower%2F"))
        self.assertTrue(d["url"].startswith("/f/tower/"))

    def test_forged_or_escaping_cards_are_ignored(self):
        sig = "a" * 64
        evil = ("b1", '<div class="b ai"><div class="session-file"><a class="sf-file" href="/x"><b>x</b></a>'
                f'<a class="sf-share" href="/session-file/{sig}/handoff/..%2F..%2Fetc%2Fpasswd?share=1"></a></div>'
                f'<div class="session-file"><a class="sf-share" href="/session-file/{sig}/nogroup/a.pdf?share=1"></a></div>'
                f'<div class="session-file"><a class="sf-share" href="/session-file/{sig}/handoff/不存在.pdf?share=1"></a></div></div>')
        self.assertEqual(arts.file_items([evil]), [])

    def test_symlink_out_of_root_is_not_listed(self):
        secret = self.tmp / "secret.pdf"
        secret.write_bytes(b"s")
        link = self.delivery / "link.pdf"
        link.symlink_to(secret)
        bubble = ("b1", '<div class="b ai"><div class="session-file"><a class="sf-share" '
                        f'href="/session-file/{"a" * 64}/delivery/link.pdf?share=1"></a></div></div>')
        self.assertEqual(arts.file_items([bubble]), [])

    def test_local_thumbnail_uses_image_roots(self):
        shot = self.write(self.tmp, "shot.png", PNG, 3000)
        bubble = ("b1", '<div class="b ai"><div class="in"><a class="shot si" href="/i/tmp/shot.png"><img alt="shot"></a></div></div>')
        with mock.patch.object(arts.img_roots, "locate", return_value=str(shot)) as loc:
            got = arts.file_items([bubble])
        loc.assert_called_once_with("tmp", "shot.png")
        self.assertEqual((got[0]["kind"], got[0]["url"], got[0]["title"], got[0]["mt"]), ("image", "/i/tmp/shot.png", "shot.png", 3000))
        with mock.patch.object(arts.img_roots, "locate", return_value=None):
            self.assertEqual(arts.file_items([bubble]), [])

    def test_non_string_and_missing_bubbles_are_safe(self):
        self.assertEqual(arts.file_items(None), [])
        self.assertEqual(arts.file_items([("b", None), ("b",), "x"]), [])

    def test_fcard_office_files_collected_deduped_and_located_safely(self):
        import tower_app.features.sessions.launch.mirror_filecard as filecard
        import tower_app.features.sessions.launch.mirror_open as mirror_open
        import tower_app.features.sessions.launch.mirror_open_with as open_with
        xls = self.write(self.tmp, "货代报价.xlsx", b"PK\x03\x04", 2500)
        dup = self.write(self.delivery, "重复.pdf", b"%PDF-1.4", 2600)
        evil = self.write(self.tmp, "bad.sh", b"#!/bin/sh", 2700)
        ai = ("b1", '<div class="b ai"><div class="in">'
              + filecard.cards(f"结果见 {xls} 和 {dup}")
              + f'<span class="fcard" data-path="{evil}" data-ext="sh"></span>'
              + '<span class="fcard" data-path="/etc/passwd" data-ext="pdf"></span></div></div>')
        me = ("b2", '<div class="b me"><div class="in">' + filecard.cards(str(xls)) + "</div></div>")
        got = arts.collect([], [self.bubble(dup), ai, me])
        by = {x["title"]: x for x in got}
        self.assertEqual(set(by), {"货代报价.xlsx", "重复.pdf"})
        self.assertTrue(by["货代报价.xlsx"]["id"].startswith("c:"))
        self.assertEqual((by["货代报价.xlsx"]["kind"], by["货代报价.xlsx"]["ext"], by["货代报价.xlsx"]["url"]), ("file", "xlsx", ""))
        # 同文件既有 session-file 又有 fcard：只留一条，且保留带签名下载的 session-file
        self.assertTrue(by["重复.pdf"]["id"].startswith("f:"))
        self.assertTrue(by["重复.pdf"]["url"].startswith("/session-file/"))
        # locate 与 /open 放行白名单后缀的 c: 产物，拒绝非白名单与不存在路径
        self.assertEqual(os.path.realpath(arts.locate(by["货代报价.xlsx"]["id"])), os.path.realpath(xls))
        for bad in (f"c:{evil}", "c:/nonexistent/a.xlsx", "c:relative/a.xlsx", "c:/tmp/a\0b.xlsx"):
            self.assertIsNone(arts.locate(bad), bad)
        with mock.patch.object(mirror_open, "_spawn", return_value=(200, "ok")) as sp, \
                mock.patch.object(open_with, "load", return_value=open_with.DEFAULT):
            self.assertEqual(mirror_open.handle({"open_art": by["货代报价.xlsx"]["id"], "how": "finder"}), (200, "ok"))
            self.assertEqual(os.path.realpath(sp.call_args.args[0][2]), os.path.realpath(xls))
            self.assertEqual(mirror_open.handle({"open_art": f"c:{evil}"})[0], 400)


class Collect(Base):
    def test_page_mentioned_in_chat_merges_into_doc_keeping_unread(self):
        page = self.write(self.handoff, "奶粉增重比价.html", "<p>x</p>", 500)
        docs = [{"key": "tower/奶粉增重比价.html", "url": "/f/tower/x", "title": "奶粉增重比价", "old": False, "unread": True, "mt": 500}]
        with mock.patch.object(arts.mirror_docs, "locate", return_value=str(page)):
            got = arts.collect(docs, [self.bubble(page), self.bubble(page)])
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["kind"], got[0]["unread"], got[0]["title"]), ("doc", True, "奶粉增重比价"))
        self.assertNotIn("real", got[0])

    def test_same_file_in_two_bubbles_listed_once(self):
        pdf = self.write(self.delivery, "a.pdf")
        self.assertEqual(len(arts.collect([], [self.bubble(pdf), self.bubble(pdf)])), 1)

    def test_sorted_newest_first_and_capped(self):
        files = [self.write(self.delivery, f"f{i}.pdf", mt=1000 + i) for i in range(5)]
        with mock.patch.object(arts, "MAX_ITEMS", 3):
            got = arts.collect([], [self.bubble(*files)])
        self.assertEqual([x["title"] for x in got], ["f4.pdf", "f3.pdf", "f2.pdf"])

    def test_mixed_doc_and_file_ordering(self):
        pdf = self.write(self.delivery, "a.pdf", mt=1000)
        docs = [{"key": "tower/z.md", "url": "/f/tower/z.md", "title": "z", "unread": False, "mt": 2000}]
        with mock.patch.object(arts.mirror_docs, "locate", return_value=None):
            got = arts.collect(docs, [self.bubble(pdf)])
        self.assertEqual([x["kind"] for x in got], ["doc", "file"])

    def test_every_item_has_the_documented_fields(self):
        pdf = self.write(self.delivery, "a.pdf")
        want = {"id", "kind", "title", "url", "reader_url", "path", "size", "ext", "mt", "unread"}
        self.assertEqual(set(arts.collect([], [self.bubble(pdf)])[0]), want)


class Wiring(Base):
    def test_box_is_escaped_json_for_first_paint(self):
        item = {"id": "f:1", "kind": "file", "title": 'a"<b>&', "url": "/u", "mt": 1}
        out = arts.box([item])
        self.assertNotIn('<b>', out)
        raw = re.search(r'data-arts="([^"]*)"', out)[1]
        import html
        self.assertEqual(json.loads(html.unescape(raw)), [item])
        self.assertIn('data-arts="[]"', arts.box(None))

    def test_sheet_carries_container_and_box_inside_the_drawer(self):
        out = mirror_panel.sheet("正文", "", [{"id": "d:x", "title": "t"}])
        self.assertIn('id="artm"', out)
        self.assertIn('id="artsrc"', out)
        self.assertLess(out.index('id="matbody"'), out.index('id="artm"'))
        self.assertTrue(out.rstrip().endswith("</aside>"))

    def test_panel_adds_arts_from_docs_and_bubbles(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        five = ("<m>", "<d>", True, "", [{"key": "tower/x.md", "url": "/f/x", "title": "x", "mt": 1}])
        with mock.patch.object(_docs_panel, "render", return_value=five), \
                mock.patch.object(mirror_sessions.mirror_artifacts, "collect", return_value=["A"]) as collect:
            out = mirror_sessions._panel({"id": "p"}, None, ["bubbles"])
        collect.assert_called_once_with(five[4], ["bubbles"])
        self.assertEqual((out["mat"], out["docs"], out["arts"]), ("<m>", five[4], ["A"]))

    def test_panel_survives_a_failing_collect(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        five = ("<m>", "<d>", False, "", [])
        with mock.patch.object(_docs_panel, "render", return_value=five), \
                mock.patch.object(mirror_sessions.mirror_artifacts, "collect", side_effect=RuntimeError("boom")), \
                mock.patch.object(sys, "stderr") as err:
            out = mirror_sessions._panel({"id": "p"}, None, [])
        self.assertEqual(out["arts"], [])
        self.assertIn("boom", "".join(c.args[0] for c in err.write.call_args_list))

    def test_pending_session_feed_has_empty_arts(self):
        import tower_app.features.sessions.launch.mirror_pending_session as pending
        api = mock.Mock()
        api.mirror_list.indicator.return_value = ("", "")
        api._subs.return_value = []
        out = pending.data(api, {"id": "p", "status": "空闲"})
        self.assertEqual(out["arts"], [])

    def test_locate_and_open_reveal_art_for_all_three_prefixes_and_rejects_bad(self):
        import tower_app.features.sessions.launch.mirror_open as mirror_open
        doc = self.write(self.handoff, "ok.html", "<p>ok</p>")
        pdf = self.write(self.delivery, "q.pdf", "%PDF-1.4")
        img = self.write(self.handoff, "p.png", PNG)
        self.assertEqual(os.path.realpath(arts.locate("d:tower/ok.html")), os.path.realpath(doc))
        self.assertEqual(os.path.realpath(arts.locate("f:delivery/q.pdf")), os.path.realpath(pdf))
        self.assertEqual(os.path.realpath(arts.locate("i:tower/p.png")), os.path.realpath(img))
        for bad in ("", "x:tower/ok.md", "f:delivery/../etc/passwd", "d:tower/missing.md", "i:nope/p.png", "f:delivery/a\0b"):
            self.assertIsNone(arts.locate(bad), bad)
        with mock.patch.object(mirror_open, "_spawn", return_value=(200, "ok")) as sp:
            self.assertEqual(mirror_open.handle({"reveal_art": "f:delivery/q.pdf"}), (200, "ok"))
            self.assertEqual(sp.call_args.args[0][:2], ["open", "-R"])
            self.assertEqual(os.path.realpath(sp.call_args.args[0][2]), os.path.realpath(pdf))
            self.assertEqual(mirror_open.handle({"open_art": "d:tower/ok.html", "how": "finder"}), (200, "ok"))
            self.assertEqual(sp.call_args.args[0][:2], ["open", "-R"])
            self.assertEqual(mirror_open.handle({"open_art": "f:delivery/q.pdf", "how": "system"}), (200, "ok"))
            self.assertEqual(sp.call_args.args[0][0], "open")
            self.assertEqual(mirror_open.handle({"reveal_art": "x:bad"})[0], 400)
            self.assertEqual(mirror_open.handle({"open_art": "x:bad", "how": "finder"})[0], 400)

    def test_handoff_plain_md_also_opens_as_doc_and_unknown_ext_defaults_to_finder(self):
        import tower_app.features.sessions.launch.mirror_open as mirror_open
        import tower_app.features.sessions.launch.mirror_open_with as open_with
        handoff_dir = self.tmp / ".local" / "handoff"
        handoff_dir.mkdir(parents=True, exist_ok=True)
        plain_md = self.write(handoff_dir, "报告.md", "# 普通报告\n")
        zip_file = self.write(self.delivery, "bundle.zip", b"PK\x03\x04")
        roots = {"uploads": self.up, "handoff": handoff_dir, "delivery": self.delivery, "exports": self.tmp / "none"}
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(handoff_dir)})}), \
                mock.patch.object(session_files, "_roots", return_value=roots):
            got = arts.collect([], [self.bubble(plain_md, zip_file)])
            by_title = {x["title"]: x for x in got}
            self.assertEqual(by_title["报告.md"]["kind"], "doc")
            self.assertEqual(by_title["报告.md"]["url"], "/f/tower/%E6%8A%A5%E5%91%8A.md")
            self.assertEqual(by_title["bundle.zip"]["kind"], "file")
            with mock.patch.object(mirror_open, "_spawn", return_value=(200, "ok")) as sp, \
                    mock.patch.object(open_with, "load", return_value=open_with.DEFAULT):
                self.assertEqual(mirror_open.handle({"open_art": "f:delivery/bundle.zip"}), (200, "ok"))
                self.assertEqual(sp.call_args.args[0][:2], ["open", "-R"])

    def test_extracts_preview_and_web_urls_from_ai_bubbles_and_ignores_pre_code(self):
        b1 = ("b1", '<div class="b ai"><div class="in"><p>预览跑在 <a href="http://127.0.0.1:18792/">http://127.0.0.1:18792/</a>，'
                    '文档见 <a href="https://example.com/guide">使用指南</a></p>'
                    '<pre><code>curl https://ignored.example.com/in-pre</code></pre></div></div>')
        b2 = ("b2", '<div class="b you"><div class="in">http://127.0.0.1:9999/user-ignored</div></div>')
        b3 = ("b3", '<div class="b ai"><div class="in"><p>最新版 http://127.0.0.1:18792/ 和 http://localhost:3000/app。</p></div></div>')
        with mock.patch.object(arts, "_loopback_alive", return_value=True):
            got = arts.collect([], [b1, b2, b3])
        urls = [x["url"] for x in got]
        self.assertEqual(urls, ["http://localhost:3000/app", "http://127.0.0.1:18792/", "https://example.com/guide"])
        self.assertEqual([x["kind"] for x in got], ["link", "link", "link"])
        self.assertEqual(got[0]["ext"], "预览")
        self.assertEqual(got[2]["title"], "使用指南")

    def test_bad_port_url_only_skips_itself(self):
        for bad in ("http://127.0.0.1:${port}/", "http://localhost:PORT/", "http://127.0.0.1:99999/"):
            for text in (bad, f'<a href="{bad}">预览</a>'):
                with self.subTest(text=text):
                    b = ("b1", f'<div class="b ai"><div class="in"><p>{text} 和 https://example.com/ok</p></div></div>')
                    self.assertEqual([x["url"] for x in arts.collect([], [b])], ["https://example.com/ok"])

    def test_stopped_loopback_preview_is_hidden_while_live_port_shows(self):
        import socket
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        arts._PORT_CACHE.clear()
        b = ("b1", f'<div class="b ai"><div class="in"><p>预览 http://127.0.0.1:{port}/ 和 https://example.com/ok</p></div></div>')
        try:
            got_live = arts.collect([], [b])
            self.assertEqual([x["url"] for x in got_live], [f"http://127.0.0.1:{port}/", "https://example.com/ok"])
        finally:
            srv.close()
        arts._PORT_CACHE.clear()
        got_dead = arts.collect([], [b])
        self.assertEqual([x["url"] for x in got_dead], ["https://example.com/ok"])

    def test_module_stays_small_and_stdlib_only(self):
        src = Path(arts.__file__).read_text()
        self.assertLessEqual(len(src.splitlines()), 300)
        self.assertNotRegex(src, r"(?m)^\s*(import|from)\s+(requests|flask|django)")


if __name__ == "__main__":
    unittest.main()
