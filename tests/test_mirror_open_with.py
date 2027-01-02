"""「打开方式」配置（后缀→打开方式）、/open 的 file/open/url 三种 body、文件卡片检测。子进程一律 mock。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.launch.mirror_open as mo  # noqa: E402
import tower_app.features.sessions.launch.mirror_open_apps as apps  # noqa: E402
import tower_app.features.sessions.launch.mirror_open_with as ow  # noqa: E402
import tower_app.features.sessions.launch.mirror_filecard as fc  # noqa: E402
from tests.test_mirror_open_apps import make_app  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        (self.root / "Applications").mkdir()
        self.cfg = self.root / "open-with.json"
        env = {"TOWER_OPEN_WITH_FILE": str(self.cfg), "TOWER_OPEN_APP_DIRS": str(self.root / "Applications"),
               "TOWER_OPEN_ICON_DIR": str(self.root / "cache")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)


class TestConfig(Base):
    def test_defaults_when_no_file(self):
        self.assertEqual(ow.rule_for("docx"), {"how": "app", "app": "wps"})
        self.assertEqual(ow.rule_for("PDF"), {"how": "app", "app": "wps"})  # 大小写不敏感
        self.assertEqual(ow.rule_for("md")["how"], "reader")
        self.assertEqual(ow.rule_for("html")["how"], "browser_in")
        self.assertEqual(ow.rule_for("htm")["how"], "browser_in")
        self.assertEqual(ow.rule_for("url")["how"], "browser_in")
        self.assertEqual(ow.rule_for("zzz")["how"], "system")  # 其余

    def test_user_rules_win_and_star_is_fallback(self):
        self.cfg.write_text(json.dumps({"version": 1, "rules": [
            {"ext": ["docx"], "how": "finder"}, {"ext": ["*"], "how": "browser_out"}, {"ext": ["md"], "how": "app", "app": "cursor"}]}))
        make_app(self.root / "Applications", "Cursor")
        self.assertEqual(ow.rule_for("docx"), {"how": "finder"})
        self.assertEqual(ow.rule_for("md"), {"how": "app", "app": "cursor"})
        self.assertEqual(ow.rule_for("zip"), {"how": "browser_out"})
        self.assertEqual(ow.rule_for("pdf"), {"how": "browser_out"})  # 配置里没写 pdf：走 *，不回落到内置默认

    def test_edit_takes_effect_without_restart(self):
        self.assertEqual(ow.rule_for("md")["how"], "reader")
        self.cfg.write_text(json.dumps({"rules": [{"ext": ["md"], "how": "finder"}]}))
        os.utime(self.cfg, (os.stat(self.cfg).st_atime, os.stat(self.cfg).st_mtime + 5))
        self.assertEqual(ow.rule_for("md")["how"], "finder")

    def test_bad_file_falls_back_to_defaults_and_logs(self):
        for raw in ("{not json", "[]", '"x"', json.dumps({"rules": "x"}), json.dumps({"rules": []})):
            self.cfg.write_text(raw)
            os.utime(self.cfg, (1, os.stat(self.cfg).st_mtime + 1))
            with mock.patch.object(ow, "_log") as log:
                self.assertEqual(ow.rule_for("docx")["app"], "wps", raw)
                log.assert_called()

    def test_bad_rules_dropped_good_ones_kept(self):
        self.cfg.write_text(json.dumps({"rules": [
            {"ext": ["md"], "how": "teleport"},  # 未知打开方式
            {"ext": ["../x"], "how": "finder"},  # 坏后缀
            {"ext": ["pdf"], "how": "app"},  # app 缺名
            {"ext": ["xls"], "how": "app", "app": "no-such-app"},  # 不在白名单
            "junk",
            {"ext": ["txt"], "how": "finder"}]}))
        with mock.patch.object(ow, "_log") as log:
            self.assertEqual(ow.rule_for("txt"), {"how": "finder"})
            self.assertEqual(ow.rule_for("md")["how"], "system")  # 坏规则被丢，不是回落到默认 reader（配置有效部分优先）
            self.assertGreaterEqual(log.call_count, 4)

    def test_save_validates_and_roundtrips(self):
        good = {"version": 1, "rules": [{"ext": ["docx", "doc"], "how": "app", "app": "wps"}, {"ext": ["md"], "how": "reader"}]}
        saved = ow.save(good)
        self.assertEqual(json.loads(self.cfg.read_text())["rules"], good["rules"])
        self.assertEqual(saved["rules"], good["rules"])
        for bad in ({"rules": [{"ext": ["md"], "how": "teleport"}]}, {"rules": [{"ext": [], "how": "finder"}]},
                    {"rules": [{"ext": ["a b"], "how": "finder"}]}, {"rules": [{"ext": ["md"], "how": "app", "app": "x"}]},
                    {"rules": "x"}, [], None, {"rules": [{"ext": ["md"], "how": "finder", "extra": 1}]},
                    {"rules": [{"ext": ["md"], "how": "finder"}] * 200}):
            with self.assertRaises(ValueError, msg=bad):
                ow.save(bad)
        self.assertEqual(json.loads(self.cfg.read_text())["rules"], good["rules"])  # 坏的没写进去

    def test_ext_of(self):
        self.assertEqual(ow.ext_of("/a/b/报告.DOCX"), "docx")
        self.assertEqual(ow.ext_of("/a/b/noext"), "")
        self.assertEqual(ow.ext_of("/a/.hidden"), "")

    def test_modes_enum_is_fixed(self):
        self.assertEqual([m for m, _ in ow.HOWS], ["reader", "browser_in", "browser_out", "app", "finder", "system"])

    def test_public_payload(self):
        make_app(self.root / "Applications", "wpsoffice")
        p = ow.public()
        self.assertEqual(p["hows"][0]["id"], "reader")
        self.assertIn("rules", p["config"])
        self.assertIn("wps", [a["id"] for a in p["apps"]])


class TestOpenHandle(Base):
    def setUp(self):
        super().setUp()
        d = self.d = self.root
        make_app(d / "Applications", "wpsoffice")
        make_app(d / "Applications", "Cursor")
        (d / "files").mkdir()
        for n in ("报告.docx", "表.xlsx", "x.pdf", "a.md", "b.html", "evil.sh", "c.txt"):
            (d / "files" / n).write_text("x")
        (d / "tower").mkdir()
        (d / "tower" / "#8 方案.html").write_text("x")
        env = {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(d / "tower")})}
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(mo, "_spawn", return_value=(202, "ok"))):
            p.start()
            self.addCleanup(p.stop)

    def f(self, n):
        return os.path.realpath(self.d / "files" / n)

    def test_file_default_rule_uses_wps(self):
        self.assertEqual(mo.handle({"file": str(self.d / "files" / "报告.docx")}), (202, "ok"))
        mo._spawn.assert_called_once_with(["open", "-a", str(self.d / "Applications" / "wpsoffice.app"), self.f("报告.docx")])

    def test_file_how_finder_and_app_override(self):
        mo.handle({"file": str(self.d / "files" / "x.pdf"), "how": "finder"})
        mo._spawn.assert_called_with(["open", "-R", self.f("x.pdf")])
        mo.handle({"file": str(self.d / "files" / "x.pdf"), "how": "app", "app": "cursor"})
        mo._spawn.assert_called_with(["open", "-a", str(self.d / "Applications" / "Cursor.app"), self.f("x.pdf")])
        mo.handle({"file": str(self.d / "files" / "x.pdf"), "how": "system"})
        mo._spawn.assert_called_with(["open", self.f("x.pdf")])

    def test_file_tilde_path(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.d)}):
            self.assertEqual(mo.handle({"file": "~/files/表.xlsx"})[0], 202)
        self.assertEqual(mo._spawn.call_args[0][0][-1], self.f("表.xlsx"))

    def test_file_only_whitelisted_ext_and_existing(self):
        for bad in (str(self.d / "files" / "evil.sh"), str(self.d / "files" / "c.txt"), str(self.d / "files" / "不存在.docx"),
                    "files/报告.docx", "../x.docx", str(self.d / "files"), "/etc/passwd", "", "~", "/a\0.docx",
                    str(self.d / "files" / "报告.docx") + "x", 5, None):
            with self.subTest(bad=bad):
                self.assertEqual(mo.handle({"file": bad})[0], 400)
        mo._spawn.assert_not_called()

    def test_file_symlink_to_disallowed_ext_rejected(self):
        (self.d / "files" / "link.docx").symlink_to(self.d / "files" / "evil.sh")
        self.assertEqual(mo.handle({"file": str(self.d / "files" / "link.docx")})[0], 400)  # realpath 后的扩展名才算
        mo._spawn.assert_not_called()

    def test_bad_how_or_app_rejected(self):
        p = str(self.d / "files" / "x.pdf")
        for body in ({"file": p, "how": "teleport"}, {"file": p, "how": "app"}, {"file": p, "how": "app", "app": "zed"},
                     {"file": p, "how": "app", "app": "/Applications/Evil.app"}, {"file": p, "how": 3},
                     {"file": p, "app": "cursor"}, {"file": p, "how": "finder", "x": 1}, {"how": "finder"}):
            with self.subTest(body=body):
                self.assertEqual(mo.handle(body)[0], 400)
        mo._spawn.assert_not_called()

    def test_missing_wps_falls_back_to_system_open(self):
        import shutil
        shutil.rmtree(self.d / "Applications" / "wpsoffice.app")
        mo.handle({"file": str(self.d / "files" / "报告.docx")})
        mo._spawn.assert_called_once_with(["open", self.f("报告.docx")])

    def test_open_key_follows_config_md_reader(self):
        (self.d / "tower" / "n.md").write_text("x")
        real = os.path.realpath(self.d / "tower" / "#8 方案.html")
        mo.handle({"open": "tower/#8 方案.html", "how": "finder"})
        mo._spawn.assert_called_with(["open", "-R", real])
        mo.handle({"open": "tower/#8 方案.html", "how": "reader"})
        self.assertEqual(mo._spawn.call_args[0][0], [mo.OPEN_IN_BOARD, real])

    def test_open_key_bad(self):
        for bad in ("tower/../x.html", "nope/x.html", "tower/不存在.html", "", 3):
            self.assertEqual(mo.handle({"open": bad})[0], 400, bad)

    def test_reader_outside_docs_falls_back_to_system(self):
        mo.handle({"file": str(self.d / "files" / "报告.docx"), "how": "reader"})
        mo._spawn.assert_called_once_with(["open", self.f("报告.docx")])

    def test_url(self):
        self.assertEqual(mo.handle({"url": "https://example.com/a?b=1"})[0], 202)
        mo._spawn.assert_called_once_with(["open", "https://example.com/a?b=1"])  # 默认浏览器
        mo._spawn.reset_mock()
        for bad in ("file:///etc/passwd", "javascript:alert(1)", "ftp://x", "https://", "//evil.com", "http://a b", "x", "", "https://a.com/\0",
                    "https://a.com/" + "a" * 500, "-a /Applications/Evil.app", "https://x.com/\n"):
            with self.subTest(bad=bad):
                self.assertEqual(mo.handle({"url": bad})[0], 400)
        mo._spawn.assert_not_called()

    def test_url_how_browser_in_falls_back_to_external(self):
        mo.handle({"url": "https://example.com", "how": "browser_in"})
        mo._spawn.assert_called_once_with(["open", "https://example.com"])

    def test_old_shapes_unchanged(self):
        mo.handle({"reveal": "tower/#8 方案.html"})
        mo._spawn.assert_called_with(["open", "-R", os.path.realpath(self.d / "tower" / "#8 方案.html")])


class TestFileCard(Base):
    def setUp(self):
        super().setUp()
        d = self.d = self.root
        (d / "o").mkdir()
        for n in ("报告.docx", "表 2.xlsx", "x.pdf", "p.pptx", "a.csv", "evil.sh"):
            (d / "o" / n).write_text("x")
        make_app(d / "Applications", "wpsoffice")

    def test_absolute_paths_become_cards(self):
        text = f'<p>文件在 {self.d}/o/报告.docx 和 {self.d}/o/x.pdf ，好了</p>'
        out = fc.cards(text)
        self.assertEqual(out.count('class="fcard"'), 2)
        self.assertIn(f'data-path="{self.d}/o/报告.docx"', out)
        self.assertIn("报告.docx", out)
        self.assertIn("在 Finder 中显示", out)
        self.assertNotIn(f"{self.d}/o/报告.docx 和", out)  # 原路径文本被卡片取代
        self.assertTrue(out.startswith("<p>文件在"))

    def test_code_wrapped_path_and_tilde(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.d)}):
            out = fc.cards(f"<p><code>{self.d}/o/表 2.xlsx</code> 与 <code>~/o/a.csv</code></p>")
        self.assertEqual(out.count('class="fcard"'), 2)
        self.assertIn('data-path="~/o/a.csv"', out)

    def test_not_existing_or_disallowed_stay_plain(self):
        text = f"<p>{self.d}/o/不存在.docx 与 {self.d}/o/evil.sh 与 /etc/passwd.pdf</p>"
        self.assertEqual(fc.cards(text), text)

    def test_links_and_attrs_untouched(self):
        text = f'<p><a href="x">{self.d}/o/x.pdf</a> <img alt="{self.d}/o/x.pdf"></p>'
        self.assertEqual(fc.cards(text), text)

    def test_path_with_spaces_only_inside_code(self):
        out = fc.cards(f"<p><code>{self.d}/o/表 2.xlsx</code></p>")
        self.assertIn(f'data-path="{self.d}/o/表 2.xlsx"', out)

    def test_icon_urls(self):
        out = fc.cards(f"<p>{self.d}/o/报告.docx {self.d}/o/p.pptx</p>")
        self.assertIn("/open-file-icon/docx.png", out)
        self.assertIn("/open-file-icon/pptx.png", out)

    def test_html_escaped(self):
        (self.d / "o" / "a&b.pdf").write_text("x")
        out = fc.cards(f"<p><code>{self.d}/o/a&amp;b.pdf</code></p>")
        self.assertIn('data-path="' + str(self.d) + '/o/a&amp;b.pdf"', out)

    def test_no_rescan_cost_for_plain_text(self):
        self.assertEqual(fc.cards("<p>没有路径</p>"), "<p>没有路径</p>")


class TestFileIcon(Base):
    def test_wps_per_type_icons(self):
        app = make_app(self.root / "Applications", "wpsoffice", "wpsoffice")
        for n in ("wps", "et", "wpp", "pdf"):
            (app / "Contents" / "Resources" / f"{n}.icns").write_bytes(b"i")
        calls = []

        def fake(src, dst, size):
            calls.append(os.path.basename(src))
            Path(dst).write_bytes(b"\x89PNG")
            return True
        with mock.patch.object(apps, "_sips", fake):
            for ext, want in (("docx", "wps.icns"), ("xlsx", "et.icns"), ("pptx", "wpp.icns"), ("pdf", "pdf.icns")):
                calls.clear()
                self.assertTrue(apps.file_icon(ext, 64).startswith(b"\x89PNG"), ext)
                self.assertEqual(calls, [want], ext)
            calls.clear()
            self.assertTrue(apps.file_icon("csv", 64).startswith(b"\x89PNG"))  # 与 xlsx 共用 et.icns，走缓存
            self.assertEqual(calls, [])
            self.assertIsNone(apps.file_icon("zip", 64))
            self.assertIsNone(apps.file_icon("../x", 64))

    def test_none_when_wps_missing(self):
        self.assertIsNone(apps.file_icon("docx", 64))


class TestRoutes(unittest.TestCase):
    def test_registered(self):
        import tower_app.features.web.core.mirror_route_table as rt
        import tower_app.features.web.core.mirror_routes_get as g
        import tower_app.features.web.core.mirror_routes_post as p
        self.assertEqual(rt.GET_EXACT["/open-config"], "_g_open_config")
        self.assertEqual(rt.POST_EXACT["/open-config"], "_p_open_config")
        self.assertEqual(rt.get_name("/open-file-icon/docx.png"), "_g_open_file_icon")
        self.assertTrue(hasattr(g.GetRoutes, "_g_open_config") and hasattr(g.GetRoutes, "_g_open_file_icon"))
        self.assertTrue(hasattr(p.PostRoutes, "_p_open_config"))


class TestDocs(unittest.TestCase):
    def test_config_doc_exists_and_lists_every_id(self):
        doc = Path(ow.__file__).with_name("OPEN_WITH.md")
        self.assertTrue(doc.is_file())
        text = doc.read_text(encoding="utf-8")
        for how, _ in ow.HOWS:
            self.assertIn(f"`{how}`", text)
        for a in apps.REGISTRY:
            self.assertIn(f"`{a[0]}`", text)
        self.assertIn("open-with.json", text)
        self.assertIn("即时生效", text)


if __name__ == "__main__":
    unittest.main()
