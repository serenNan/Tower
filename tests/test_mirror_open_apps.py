"""「用 App 打开」：本机 App 白名单检测、图标（icns→png，缓存、通用图标兜底）、按 App 打开的 argv、/open 扩展、GET 路由。
子进程（open / sips）一律 mock，不会真的打开任何 App。"""
import json
import os
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.launch.mirror_open as mo  # noqa: E402
import tower_app.features.sessions.launch.mirror_open_apps as apps  # noqa: E402
import tower_app.features.web.core.mirror_route_table as rt  # noqa: E402


def make_app(root, name, icon="App.icns", with_icon=True):
    app = Path(root) / (name + ".app")
    (app / "Contents" / "Resources").mkdir(parents=True)
    info = {"CFBundleName": name}
    if icon:
        info["CFBundleIconFile"] = icon
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    if with_icon:
        (app / "Contents" / "Resources" / (icon if icon.endswith(".icns") else icon + ".icns")).write_bytes(b"icns")
    return app


class AppsBase(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        (self.root / "Applications").mkdir()
        (self.root / "cache").mkdir()
        env = {"TOWER_OPEN_APP_DIRS": str(self.root / "Applications"), "TOWER_OPEN_ICON_DIR": str(self.root / "cache")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)


class TestInstalled(AppsBase):
    def test_only_whitelisted_and_present_in_registry_order(self):
        make_app(self.root / "Applications", "Zed")
        make_app(self.root / "Applications", "Visual Studio Code", "Code")
        make_app(self.root / "Applications", "Finder")  # Finder 也按目录找
        make_app(self.root / "Applications", "不在白名单")
        ids = [a["id"] for a in apps.installed()]
        self.assertEqual(ids, ["finder", "vscode", "zed"])  # 注册表顺序，不是目录顺序
        self.assertNotIn("不在白名单", [a["name"] for a in apps.installed()])

    def test_public_has_no_paths(self):
        make_app(self.root / "Applications", "Cursor")
        pub = apps.public()
        self.assertEqual(pub, [{"id": "cursor", "name": "Cursor", "kind": "editor"}])

    def test_find_rejects_unknown_and_uninstalled(self):
        make_app(self.root / "Applications", "Cursor")
        self.assertEqual(apps.find("cursor")["path"], str(self.root / "Applications" / "Cursor.app"))
        for bad in ("zed", "../x", "/Applications/Cursor.app", "", None, 5, "Cursor"):
            self.assertIsNone(apps.find(bad), bad)

    def test_default_registry_covers_finder_editors_terminals(self):
        kinds = {a[0]: a[2] for a in apps.REGISTRY}
        for k in ("finder", "lite", "vscode", "cursor", "zed", "xcode"):
            self.assertIn(k, kinds)
        self.assertEqual(kinds["finder"], "finder")
        self.assertEqual(kinds["lite"], "editor")
        self.assertEqual(kinds["vscode"], "editor")
        self.assertEqual(kinds["terminal"], "term")


class TestArgv(AppsBase):
    def test_finder_reveals_file(self):
        make_app(self.root / "Applications", "Finder")
        self.assertEqual(apps.argv(apps.find("finder"), "/x/a.md"), ["open", "-R", "/x/a.md"])

    def test_editor_opens_file_with_bundle_path(self):
        make_app(self.root / "Applications", "Cursor")
        a = apps.find("cursor")
        self.assertEqual(apps.argv(a, "/x/a.md"), ["open", "-a", a["path"], "/x/a.md"])

    def test_lite_opens_file_with_workspace_and_file_flag(self):
        make_app(self.root / "Applications", "Lite", "icon.icns")
        a = apps.find("lite")
        self.assertEqual(
            apps.argv(a, "/x/y/a.md"),
            [os.path.join(a["path"], "Contents", "MacOS", "lite"), "/x/y", "--file", "/x/y/a.md"],
        )

    def test_terminal_opens_parent_dir(self):
        make_app(self.root / "Applications", "iTerm")
        a = apps.find("iterm")
        self.assertEqual(apps.argv(a, "/x/y/a.md"), ["open", "-a", a["path"], "/x/y"])


class TestIcon(AppsBase):
    def _sips(self, calls):
        def fake(src, dst, size):
            calls.append((src, dst, size))
            Path(dst).write_bytes(b"\x89PNG" + str(size).encode())
            return True
        return fake

    def test_icon_from_info_plist_converted_and_cached(self):
        make_app(self.root / "Applications", "Cursor", "Cursor")  # CFBundleIconFile 不带扩展名
        calls = []
        with mock.patch.object(apps, "_sips", self._sips(calls)):
            png = apps.icon("cursor", 64)
            again = apps.icon("cursor", 64)
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertEqual(png, again)
        self.assertEqual(len(calls), 1)  # 第二次走缓存
        self.assertTrue(calls[0][0].endswith("Cursor.icns"))
        self.assertEqual(calls[0][2], 64)

    def test_size_is_whitelisted(self):
        make_app(self.root / "Applications", "Cursor", "Cursor")
        calls = []
        with mock.patch.object(apps, "_sips", self._sips(calls)):
            apps.icon("cursor", 9999)
        self.assertIn(calls[0][2], apps.SIZES)

    def test_cache_invalidated_when_icns_changes(self):
        app = make_app(self.root / "Applications", "Cursor", "Cursor")
        calls = []
        with mock.patch.object(apps, "_sips", self._sips(calls)):
            apps.icon("cursor", 64)
            f = app / "Contents" / "Resources" / "Cursor.icns"
            os.utime(f, (1, 1))
            apps.icon("cursor", 64)
        self.assertEqual(len(calls), 2)

    def test_missing_icns_falls_back_to_generic(self):
        make_app(self.root / "Applications", "Cursor", "Cursor", with_icon=False)
        generic = self.root / "Generic.icns"
        generic.write_bytes(b"g")
        calls = []
        with mock.patch.object(apps, "GENERIC", str(generic)), mock.patch.object(apps, "_sips", self._sips(calls)):
            png = apps.icon("cursor", 64)
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertEqual(calls[0][0], str(generic))

    def test_unknown_app_no_icon(self):
        self.assertIsNone(apps.icon("nope", 64))
        self.assertIsNone(apps.icon("../../etc/passwd", 64))

    def test_sips_failure_returns_none(self):
        make_app(self.root / "Applications", "Cursor", "Cursor")
        with mock.patch.object(apps, "GENERIC", "/nonexistent"), mock.patch.object(apps, "_sips", return_value=False):
            self.assertIsNone(apps.icon("cursor", 64))

    def test_sips_uses_list_args(self):
        with mock.patch.object(apps.subprocess, "run", return_value=mock.Mock(returncode=0)) as run:
            Path(self.root / "o.png").write_bytes(b"x")
            apps._sips("/a b/x.icns", str(self.root / "o.png"), 64)
        argv = run.call_args[0][0]
        self.assertEqual(argv[0], "sips")
        self.assertIsInstance(argv, list)
        self.assertNotIn("shell", run.call_args[1])


class TestOpenWithApp(AppsBase):
    def setUp(self):
        super().setUp()
        d = self.d = self.root
        (d / "tower").mkdir()
        (d / "tower" / "#8 方案.html").write_text("x")
        (d / "secret.html").write_text("x")
        make_app(d / "Applications", "Cursor")
        make_app(d / "Applications", "Lite", "icon.icns")
        make_app(d / "Applications", "Finder")
        env = {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(d / "tower")})}
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(mo, "_spawn", return_value=(202, "ok"))):
            p.start()
            self.addCleanup(p.stop)

    def test_editor_open(self):
        self.assertEqual(mo.handle({"reveal": "tower/#8 方案.html", "app": "cursor"}), (202, "ok"))
        mo._spawn.assert_called_once_with(["open", "-a", str(self.d / "Applications" / "Cursor.app"), os.path.realpath(self.d / "tower" / "#8 方案.html")])

    def test_lite_open(self):
        real = os.path.realpath(self.d / "tower" / "#8 方案.html")
        self.assertEqual(mo.handle({"reveal": "tower/#8 方案.html", "app": "lite"}), (202, "ok"))
        mo._spawn.assert_called_once_with([
            str(self.d / "Applications" / "Lite.app" / "Contents" / "MacOS" / "lite"),
            os.path.dirname(real),
            "--file",
            real,
        ])

    def test_finder_open_is_reveal(self):
        mo.handle({"reveal": "tower/#8 方案.html", "app": "finder"})
        mo._spawn.assert_called_once_with(["open", "-R", os.path.realpath(self.d / "tower" / "#8 方案.html")])

    def test_bad_app_or_path_never_spawns(self):
        for body in ({"reveal": "tower/#8 方案.html", "app": "zed"},  # 没装
                     {"reveal": "tower/#8 方案.html", "app": "/Applications/Evil.app"},
                     {"reveal": "tower/#8 方案.html", "app": "cursor; rm -rf /"},
                     {"reveal": "tower/#8 方案.html", "app": 3},
                     {"reveal": "tower/../secret.html", "app": "cursor"},
                     {"reveal": "nope/x.md", "app": "cursor"},
                     {"reveal": "tower/#8 方案.html", "app": "cursor", "x": "y"},
                     {"doc": "tower/#8 方案.html", "app": "cursor"},
                     {"app": "cursor"}):
            with self.subTest(body=body):
                self.assertEqual(mo.handle(body)[0], 400)
        mo._spawn.assert_not_called()

    def test_old_single_key_reveal_unchanged(self):
        mo.handle({"reveal": "tower/#8 方案.html"})
        mo._spawn.assert_called_once_with(["open", "-R", os.path.realpath(self.d / "tower" / "#8 方案.html")])


class TestRoutes(unittest.TestCase):
    def test_get_routes_registered(self):
        self.assertEqual(rt.GET_EXACT["/open-apps"], "_g_open_apps")
        self.assertEqual(rt.get_name("/open-app-icon/cursor.png"), "_g_open_app_icon")

    def test_handlers_exist(self):
        import tower_app.features.web.core.mirror_routes_get as g
        self.assertTrue(hasattr(g.GetRoutes, "_g_open_apps"))
        self.assertTrue(hasattr(g.GetRoutes, "_g_open_app_icon"))


if __name__ == "__main__":
    unittest.main()
