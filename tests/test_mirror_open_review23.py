"""#23 审核后的三处收紧：/open 的 file/url/app 分支记日志（不写完整用户内容）、设置页不静默丢半成品行、图标尺寸非 ASCII 数字回 404。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.launch.mirror_open as mo  # noqa: E402
import tower_app.features.sessions.launch.mirror_ui_openset as st  # noqa: E402
import tower_app.features.web.core.mirror_routes_get as g  # noqa: E402
from tests.test_mirror_open_apps import make_app  # noqa: E402


class TestOpenLog(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        d = self.d = Path(t.name)
        (d / "Applications").mkdir()
        make_app(d / "Applications", "wpsoffice")
        (d / "files").mkdir()
        (d / "files" / "机密报告.docx").write_text("x")
        (d / "files" / "evil.sh").write_text("x")
        env = {"TOWER_OPEN_WITH_FILE": str(d / "ow.json"), "TOWER_OPEN_APP_DIRS": str(d / "Applications")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        lg = mock.patch.object(mo, "_log")
        self.log = lg.start()
        self.addCleanup(lg.stop)

    def lines(self):
        return [c[0][0] for c in self.log.call_args_list]

    def test_accepted_file_logs_kind_name_how(self):
        with mock.patch.object(mo, "_spawn", return_value=(202, "ok")):
            mo.handle({"file": str(self.d / "files" / "机密报告.docx")})
        joined = "\n".join(self.lines())
        self.assertIn("file", joined)
        self.assertIn("机密报告.docx", joined)
        self.assertIn("how=app", joined)
        self.assertNotIn(str(self.d), joined)  # 只记文件名，不记完整路径

    def test_rejections_log_reason(self):
        with mock.patch.object(mo, "_spawn", return_value=(202, "ok")):
            for body in ({"file": str(self.d / "files" / "evil.sh")}, {"file": str(self.d / "files" / "不存在.docx")},
                         {"file": "relative.docx"}, {"file": str(self.d / "files" / "机密报告.docx"), "how": "teleport"},
                         {"url": "file:///etc/passwd"}, {"open": "nope/x.html"}, {"foo": "x"}):
                self.log.reset_mock()
                self.assertEqual(mo.handle(body)[0], 400, body)
                msg = "\n".join(self.lines())
                self.assertIn("拒绝", msg, body)
        self.assertNotIn("passwd", msg)

    def test_url_logs_host_only(self):
        with mock.patch.object(mo, "_spawn", return_value=(202, "ok")):
            mo.handle({"url": "https://example.com/a/b?token=SECRET#frag"})
        joined = "\n".join(self.lines())
        self.assertIn("url", joined)
        self.assertIn("example.com", joined)
        self.assertNotIn("SECRET", joined)
        self.assertNotIn("/a/b", joined)

    def test_spawn_logs_exit_code(self):
        proc = mock.Mock(returncode=3)
        proc.wait.return_value = 3
        done = []
        with mock.patch.object(mo.subprocess, "Popen", return_value=proc), \
                mock.patch.object(mo.threading, "Thread", side_effect=lambda target, daemon: mock.Mock(start=lambda: done.append(target()))):
            self.assertEqual(mo._spawn(["open", "-R", str(self.d / "files" / "机密报告.docx")]), (202, "ok"))
        joined = "\n".join(self.lines())
        self.assertIn("exit=3", joined)
        self.assertIn("机密报告.docx", joined)
        self.assertNotIn(str(self.d), joined)

    def test_spawn_failure_logged(self):
        with mock.patch.object(mo.subprocess, "Popen", side_effect=OSError("no such file")):
            self.assertEqual(mo._spawn(["open", "/x/a.docx"])[0], 500)
        self.assertIn("启动失败", "\n".join(self.lines()))


class TestSettingsCollect(unittest.TestCase):
    def test_incomplete_rows_flagged_and_block_save(self):
        self.assertIn("ows-bad", st.JS)
        self.assertIn("ows-bad", st.CSS)
        collect = st.JS[st.JS.index("function collect()"):st.JS.index("function put(")]
        self.assertNotIn("return;if(how", collect.replace(" ", ""))  # 不再 return 掉半成品行
        self.assertIn("bad", collect)
        save = st.JS[st.JS.index("function save()"):st.JS.index("function load()")]
        self.assertIn("b.bad", save.replace(" ", "").replace("b.bad.length", "b.bad"))  # 有半成品行 -> 不保存

    def test_last_row_delete_keeps_dom_and_file(self):
        click = st.JS[st.JS.index('var d=t.closest(".ows-del")'):]
        self.assertIn("至少保留", click)
        self.assertLess(click.index("至少保留"), click.index(".remove()"))  # 先判断，再删 DOM


class TestIconSize(unittest.TestCase):
    class Fake(g.GetRoutes):
        def __init__(self, path):
            self.path = path
            self.out = None

        def reply(self, code, data, ctype="", extra=()):
            self.out = (code, data)

    def test_non_ascii_digits_404_not_500(self):
        for route, p in (("_g_open_file_icon", "/open-file-icon/docx.png?s=%C2%B2"), ("_g_open_app_icon", "/open-app-icon/cursor.png?s=%D9%A6%D9%A4"),
                         ("_g_open_file_icon", "/open-file-icon/docx.png?s=%E2%91%A0")):
            f = self.Fake(p)
            getattr(f, route)(p.split("?")[0], "tok")
            self.assertEqual(f.out[0], 404, p)

    def test_ascii_size_still_served(self):
        f = self.Fake("/open-app-icon/cursor.png?s=64")
        with mock.patch.object(g.open_apps, "icon", return_value=b"\x89PNG") as ic:
            f._g_open_app_icon("/open-app-icon/cursor.png", "tok")
        self.assertEqual(f.out[0], 200)
        ic.assert_called_once_with("cursor", 64)


if __name__ == "__main__":
    unittest.main()
