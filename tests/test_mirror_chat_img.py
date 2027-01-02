"""气泡里的本地图片预览：可读根内的图片变缩略图、去重、越界/不存在拒绝，HTTP 路由同样只放行可读根。
可读根 = docs 栏目根（含 worktree）+ 手机上传目录 + 机器本地产物根（tmp/vartmp/usertmp）；根清单与统一校验见
mirror_chat_img_roots，本文件同时覆盖「临时目录产物能渲染、根外/穿越/属主不符仍拒」。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_chat_img as chat_img
import tower_app.features.web.chat.mirror_chat_img_roots as roots
import tower_app.features.web.chat.mirror_md as md
import tower_plugins.docs.mirror_doclink as doclink
import tower_app.features.web.chat.mirror_bubbles as bub

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = Path(t.name)
        self.handoff = self.tmp / ".local" / "handoff"
        (self.handoff / "img").mkdir(parents=True)
        self.uploads = self.tmp / ".local" / "uploads"
        self.uploads.mkdir()
        self.png = self.handoff / "mac-menubar-preview.png"
        self.png.write_bytes(PNG)
        self.sub = self.handoff / "img" / "截图 1.webp"
        self.sub.write_bytes(b"RIFF")
        self.outside = self.tmp / "secret.png"
        self.outside.write_bytes(PNG)
        self.scratch = self.tmp / "scratch"  # 模拟机器本地产物根（真机是 /private/tmp、/private/var/tmp、$TMPDIR）
        self.scratch.mkdir()
        self.patch = mock.patch.dict(os.environ, {
            "TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.handoff)}),
            "TOWER_UPLOAD_DIR": str(self.uploads),
            "TOWER_CHAT_IMG_ROOTS": json.dumps({"tmp": str(self.scratch)}),
        })
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def render(self, text):
        """走真实气泡渲染路径（Markdown -> 图片预览）。"""
        return bub._bubble("ai", "", text, docs=True)[1]


class TestPreview(Base):
    def test_thumbnail_reserves_its_size_before_loading(self):
        self.png.write_bytes(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + (640).to_bytes(4, "big") + (480).to_bytes(4, "big"))
        for text in (f"看图：{self.png}", f"看图：`{self.png}`"):
            self.assertIn('<img style="--iw:640;--ih:480" loading="lazy" src="/i/tower/', self.render(text))
        self.png.write_bytes(PNG)  # 量不出宽高：照旧出图，不写尺寸
        self.assertIn('<img loading="lazy" src="/i/tower/', self.render(f"看图：{self.png}"))

    def test_whitelisted_path_becomes_thumbnail(self):
        out = self.render(f"看图：{self.png} 效果")
        self.assertIn('class="shot si"', out)
        self.assertIn('href="/i/tower/mac-menubar-preview.png"', out)
        self.assertIn('src="/i/tower/mac-menubar-preview.png?s=1"', out)
        self.assertIn('alt="mac-menubar-preview.png"', out)
        self.assertNotIn('class="shot"><img loading="lazy" src="/s/', out)

    def test_nested_and_spaced_name_quoted_per_segment(self):
        out = chat_img.preview(md.render(f"<code>{self.sub}</code>"))
        self.assertIn('href="/i/tower/img/%E6%88%AA%E5%9B%BE%201.webp"', out)

    def test_upload_dirs_allowed(self):
        up = self.uploads / "20260101" / "101010-shot.png"
        up.parent.mkdir()
        up.write_bytes(PNG)
        self.assertIn('href="/i/up/20260101/101010-shot.png"', self.render(f"手机传的 {up}"))

    def test_code_block_path_becomes_thumbnail(self):
        out = self.render(f"```\n{self.png}\n```")
        self.assertIn('class="shot si"', out)
        self.assertNotIn("&lt;", out)

    def test_duplicate_rendered_once(self):
        out = self.render(f"{self.png} 再来一次 {self.png}")
        self.assertEqual(out.count('class="shot si"'), 1)
        self.assertIn("再来一次 mac-menubar-preview.png", out)  # 第二次留文件名纯文本

    def test_missing_file_stays_text(self):
        text = f"没有这个 {self.handoff / 'nope.png'}"
        self.assertNotIn('class="shot', self.render(text))

    def test_non_image_suffix_stays_text(self):
        p = self.handoff / "note.md"
        p.write_text("x", encoding="utf-8")
        self.assertNotIn('class="shot', self.render(f"{p}"))

    def test_outside_whitelist_stays_text(self):
        for text in (f"{self.outside}", f"{self.handoff}/../secret.png", f"~/{self.outside.name}"):
            with self.subTest(text=text):
                self.assertNotIn('class="shot', self.render(text))

    def test_symlink_escape_rejected(self):
        link = self.handoff / "escape.png"
        link.symlink_to(self.outside)
        self.assertNotIn('class="shot', self.render(f"{link}"))
        self.assertEqual(chat_img.get("/i/tower/escape.png")[0], 404)

    def test_existing_links_and_attrs_untouched(self):
        link = '<a href="/i/tower/x.png">x</a>'
        self.assertEqual(chat_img.preview(link), link)  # 已有链接/属性不进普通文本分支
        for text in (f'<a href="{self.png}">{self.png}</a>', f'<span title="{self.png}">t</span>'):
            with self.subTest(text=text):
                self.assertEqual(chat_img.preview(text), text)

    def test_worktree_handoff_preview(self):
        repo = self.tmp / "repo"
        (repo / ".local" / "handoff").mkdir(parents=True)
        wt = repo / ".claude" / "worktrees" / "wt1" / ".local" / "handoff"
        wt.mkdir(parents=True)
        shot = wt / "preview.png"
        shot.write_bytes(PNG)
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(repo / ".local" / "handoff")})}):
            out = self.render(f"看 {shot}")
            self.assertIn("class=\"shot si\"", out)
            url = chat_img._real(str(shot))[0]
            self.assertEqual(chat_img.get(url)[0], 200)
            self.assertEqual(chat_img.get("/i/tower/@worktree/wt1/../../secret.png")[0], 404)

    def test_same_file_two_sources_once(self):
        text = f"{self.png} 和 {self.handoff / '.' / 'mac-menubar-preview.png'}"
        self.assertEqual(self.render(text).count('class="shot si"'), 1)


class TestScratchRoots(Base):
    """机器本地产物根（agent 的 $TMPDIR / 私有临时目录）：放行、仍挡住越界与敏感文件。"""

    def test_scratch_image_renders_and_serves(self):
        shot = self.scratch / "claude-501" / "abc" / "scratchpad" / "img" / "dump_1.png"
        shot.parent.mkdir(parents=True)
        shot.write_bytes(PNG)
        out = self.render(f"dump：{shot}")
        self.assertIn('href="/i/tmp/claude-501/abc/scratchpad/img/dump_1.png"', out)
        got = chat_img._real(str(shot))
        self.assertEqual(chat_img.get(got[0]), (200, PNG, "image/png"))

    def test_scratch_owner_mismatch_rejected(self):
        shot = self.scratch / "foreign.png"
        shot.write_bytes(PNG)
        fake = type("S", (), {"st_mode": 0o100644, "st_uid": os.getuid() + 1})()
        with mock.patch.object(roots.os, "stat", lambda p: fake if str(p).endswith("foreign.png") else os.stat(p)):
            self.assertNotIn('class="shot', self.render(f"{shot}"))
            self.assertEqual(chat_img.get("/i/tmp/foreign.png")[0], 404)

    def test_scratch_traversal_and_hidden_rejected(self):
        (self.scratch / ".secret").mkdir()
        (self.scratch / ".secret" / "x.png").write_bytes(PNG)
        (self.tmp / "outside.png").write_bytes(PNG)
        for text in (f"{self.scratch}/../outside.png", f"{self.scratch}/.secret/x.png"):
            with self.subTest(text=text):
                self.assertNotIn('class="shot', self.render(text))
        for path in ("/i/tmp/../outside.png", "/i/tmp/.secret/x.png", "/i/nosuchroot/x.png"):
            with self.subTest(path=path):
                self.assertEqual(chat_img.get(path)[0], 404)

    def test_scratch_symlink_escape_rejected(self):
        (self.tmp / "real.png").write_bytes(PNG)
        (self.scratch / "link.png").symlink_to(self.tmp / "real.png")
        self.assertNotIn('class="shot', self.render(f"{self.scratch / 'link.png'}"))
        self.assertEqual(chat_img.get("/i/tmp/link.png")[0], 404)

    def test_scratch_non_image_and_oversize(self):
        (self.scratch / "note.md").write_text("x", encoding="utf-8")
        (self.scratch / "big.png").write_bytes(PNG + b"\0" * chat_img.MAX)
        self.assertNotIn('class="shot', self.render(f"{self.scratch / 'note.md'}"))
        self.assertEqual(chat_img.get("/i/tmp/big.png")[0], 413)

    def test_scratch_roots_can_be_disabled_by_env(self):
        shot = self.scratch / "off.png"
        shot.write_bytes(PNG)
        with mock.patch.dict(os.environ, {"TOWER_CHAT_IMG_ROOTS": "{}"}):
            self.assertNotIn('class="shot', self.render(f"{shot}"))
            self.assertEqual(chat_img.get("/i/tmp/off.png")[0], 404)

    def test_default_scratch_roots_cover_tmpdir_variants(self):
        with mock.patch.dict(os.environ, {"TOWER_CHAT_IMG_ROOTS": "", "TMPDIR": "/private/tmp"}):
            os.environ.pop("TOWER_CHAT_IMG_ROOTS")
            names = roots.roots()
        self.assertEqual((names["tmp"], names["vartmp"], names["usertmp"]),
                         (("scratch", Path("/private/tmp")), ("scratch", Path("/private/var/tmp")),
                          ("scratch", Path("/private/tmp"))))

    def test_real_tmpdir_renders_without_env(self):
        """不设 TOWER_CHAT_IMG_ROOTS，走真默认根（$TMPDIR）：真写一张图，渲染与读字节都要通。"""
        env = {k: v for k, v in os.environ.items() if k != "TOWER_CHAT_IMG_ROOTS"}
        with mock.patch.dict(os.environ, env, clear=True):
            shot = Path(os.environ["TMPDIR"]) / "chat-img-default-root" / "real.png"
            shot.parent.mkdir(parents=True, exist_ok=True)
            self.addCleanup(lambda: shot.unlink(missing_ok=True))
            shot.write_bytes(PNG)
            out = self.render(f"{shot}")
            self.assertIn('class="shot si"', out)
            got = chat_img._real(str(shot))
            self.assertTrue(got[0].startswith("/i/usertmp/"), got)
            self.assertEqual(chat_img.get(got[0]), (200, PNG, "image/png"))

    def test_hidden_segments_and_absolute_rel_rejected(self):
        (self.scratch / "_tmp").mkdir()
        (self.scratch / "_tmp" / "x.png").write_bytes(PNG)
        for path in ("/i/tmp/_tmp/x.png", "/i/tmp//x.png", "/i/tmp/./.png"):
            with self.subTest(path=path):
                self.assertEqual(chat_img.get(path)[0], 404)
        self.assertIsNone(roots.locate("tmp", "/absolute.png"))

    def test_nested_roots_pick_most_specific(self):
        inner = self.scratch / "inner"
        inner.mkdir()
        shot = inner / "a.png"
        shot.write_bytes(PNG)
        spec = {"tmp": str(self.scratch), "deep": str(inner)}
        with mock.patch.dict(os.environ, {"TOWER_CHAT_IMG_ROOTS": json.dumps(spec)}):
            self.assertEqual(chat_img._real(str(shot))[0], "/i/deep/a.png")
            self.assertEqual(chat_img.get("/i/deep/a.png")[0], 200)

    def test_pinned_never_a_root(self):
        """收藏栏按 id 定位、不是路径：既有 docs 根里有同名键也不得进注册表。"""
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"pinned": str(self.handoff)})}):
            self.assertNotIn("pinned", roots.roots())
            self.assertEqual(chat_img.get("/i/pinned/mac-menubar-preview.png")[0], 404)

    def test_non_image_bytes_with_image_suffix_rejected(self):
        """只改后缀 / 硬链敏感文件（内容不是图片）不进缩略图、GET 也不吐字节。"""
        fake = self.scratch / "fake.png"
        fake.write_bytes(b"ssh-rsa AAAAB3NzaC1yc2E...")
        self.assertNotIn('class="shot', self.render(f"{fake}"))
        self.assertEqual(chat_img.get("/i/tmp/fake.png")[0], 404)
        (self.handoff / "fake.jpg").write_bytes(b"%PDF-1.4\n")
        self.assertEqual(chat_img.get("/i/tower/fake.jpg")[0], 404)

    def test_docs_root_does_not_require_owner(self):
        """栏目根与上传目录是本人目录树，不套属主校验（代建 / 别处拷入的合法文件仍能看）。"""
        real_stat = os.stat

        def fake_stat(p):
            st = real_stat(p)
            if not str(p).endswith("mac-menubar-preview.png"):
                return st
            return type("S", (), {"st_mode": st.st_mode, "st_size": st.st_size, "st_uid": os.getuid() + 1})()

        with mock.patch.object(roots.os, "stat", fake_stat):
            self.assertIn('class="shot si"', self.render(f"{self.png}"))
            self.assertEqual(chat_img.get("/i/tower/mac-menubar-preview.png")[0], 200)


class TestGet(Base):
    def test_serves_whitelisted_image(self):
        code, data, ctype = chat_img.get("/i/tower/mac-menubar-preview.png")
        self.assertEqual((code, ctype), (200, "image/png"))
        self.assertEqual(data, self.png.read_bytes())

    def test_rejects_outside_traversal_and_missing(self):
        for path in ("/i/tower/../secret.png", "/i/tower/%2e%2e/secret.png", "/i/tower/nope.png",
                     "/i/other/mac-menubar-preview.png", "/i/tower/", "/i/tower", "/i/tower//mac-menubar-preview.png"):
            with self.subTest(path=path):
                self.assertEqual(chat_img.get(path)[0], 404)

    def test_rejects_non_image_and_symlink(self):
        (self.handoff / "note.md").write_text("x", encoding="utf-8")
        (self.handoff / "escape.png").symlink_to(self.outside)
        for path in ("/i/tower/note.md", "/i/tower/escape.png"):
            with self.subTest(path=path):
                self.assertEqual(chat_img.get(path)[0], 404)

    def test_oversize_rejected(self):
        big = self.handoff / "big.png"
        big.write_bytes(PNG + b"\0" * chat_img.MAX)
        self.assertEqual(chat_img.get("/i/tower/big.png")[0], 413)


class TestNotBreakingOthers(Base):
    def test_filecard_still_rendered(self):
        pdf = self.handoff / "说明.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        out = self.render(f"文档 {pdf} 和截图 {self.png}")
        self.assertIn('class="fcard"', out)
        self.assertIn('class="shot si"', out)

    def test_doclink_card_still_rendered(self):
        page = self.handoff / "#A 看板 · 方案.md"
        page.write_text("<!-- 讲解页 -->\n# #A 看板 · 方案\n", encoding="utf-8")
        out = self.render(f"讲解页 {page} 和截图 {self.png}")
        self.assertIn('class="doclink"', out)
        self.assertIn('class="shot si"', out)
        self.assertEqual(len(doclink.extract_keys(out)), 1)

    def test_javascript_like_text_stays_text(self):
        out = self.render("onerror=alert(1) 和 <img src=x onerror=1>")
        self.assertNotIn("<img src=x", out)


class TestRoute(Base):
    """真的 Handler 路由（do_GET 全链）：/i/... 命中读字节，白名单外一律 404。"""

    def _handler(self, srv, path):
        import io

        class H(srv.Handler):
            def __init__(self):
                self.command, self.path, self.client_address = "GET", path, ("127.0.0.1", 1)
                self.headers = {"Host": "127.0.0.1:8792"}
                self.server = type("S", (), {"hosts": {"127.0.0.1:8792"}})()
                self.rfile, self.wfile = io.BytesIO(), io.BytesIO()
                self._code, self._hdrs = None, {}

            def send_response(self, code, message=None): self._code = code
            def send_header(self, k, v): self._hdrs[k] = v
            def end_headers(self): pass

        return H()

    def test_route_reaches_image_handler(self):
        import mirror_server as srv
        key = self.tmp / "ipad-mirror.key"
        key.write_text("test-secret-key", encoding="utf-8")
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_KEY_FILE": str(key)}):
            h = self._handler(srv, "/i/tower/mac-menubar-preview.png")
            h.do_GET()
            self.assertEqual(h._code, 200)
            self.assertEqual(h._hdrs["Content-Type"], "image/png")
            self.assertEqual(h.wfile.getvalue(), self.png.read_bytes())
            bad = self._handler(srv, "/i/tower/../secret.png")
            bad.do_GET()
            self.assertEqual(bad._code, 404)
            self.assertNotIn(self.outside.read_bytes(), bad.wfile.getvalue())

    def test_caption_and_gallery_and_lightbox_toolbar(self):
        from tower_app.features.web.core import mirror_ui_viewer as viewer

        out = self.render(f"看对比：{self.png}（A & B 改前）")
        self.assertIn('data-cap="A &amp; B 改前"', out)
        self.assertNotIn("&amp;amp;", out)
        self.assertIn('<span class="si-cap">A &amp; B 改前</span>', out)
        # 重复图不吞后续括号正文
        dup = self.render(f"{self.png}（首图）和 {self.png}（这里不该被吞）")
        self.assertIn("这里不该被吞", dup)
        # 括号包路径或超 36 字不误匹配为 caption
        wrapped = self.render(f"({self.png}) 与 {self.png}（{'长' * 40}）")
        self.assertNotIn('class="si-cap"', wrapped)
        shots = bub._shots("/s/p/img", "b1", 3, ())
        self.assertIn('class="shots" data-n="3"', shots)
        self.assertIn(".lb-head{", viewer.CSS)
        self.assertIn(".shot-bar{", viewer.CSS)
        self.assertIn("min-width:40px;height:40px", viewer.CSS)
        self.assertIn("tnImgAct", viewer.JS)

    def test_local_assets_dir_with_hash_and_spaces_renders_and_serves(self):
        """手机端看图：.local/素材/#X 带空格和 # 号的目录必须渲染成缩略图并经 /i/assets/ 正常返回字节。"""
        assets_dir = self.tmp / ".local" / "素材" / "#A 外观整体优化"
        assets_dir.mkdir(parents=True)
        img = assets_dir / "04-nav-preview.png"
        img.write_bytes(PNG)
        with mock.patch("tower_app.features.web.core.mirror_docs.main_repo", return_value=self.tmp):
            out = self.render(f"- {img}（#A 导航统一预览）")
            self.assertIn('class="shot si"', out)
            self.assertIn('data-cap="#A 导航统一预览"', out)
            self.assertIn("/i/assets/%23A%20", out)
            import re
            m = re.search(r'href="(/i/assets/[^"]+)"', out)
            self.assertIsNotNone(m)
            code, body, ctype = chat_img.get(m.group(1))
            self.assertEqual(code, 200)
            self.assertEqual(ctype, "image/png")
            self.assertEqual(body, PNG)


if __name__ == "__main__":
    unittest.main()
