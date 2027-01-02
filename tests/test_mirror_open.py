"""mirror_open 单测：「在 Mac 上打开」参数的合法与非法。子进程、herdr 转发一律 mock，不会真的 open / open-html / herdr focus。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.sessions.launch.mirror_macbtn as mb  # noqa: E402
import tower_app.features.sessions.launch.mirror_open as mo  # noqa: E402
from tests.feature_file import needs, plugin  # noqa: E402
mirror_company = plugin('company', 'mirror_company')


class TestMacBtnJs(unittest.TestCase):
    def test_click_never_rewrites_button_text(self):
        self.assertNotIn("已在 Mac 打开", mb.JS)
        self.assertNotIn("textContent", mb.JS)  # 成功/失败都不改按钮内容
        self.assertIn("mb-err", mb.JS)
        self.assertIn("mb-ok", mb.JS)


class TestOpen(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        d = self.d = Path(t.name)
        (d / "tower").mkdir()
        (d / "tower" / "#8 方案.html").write_text("x")
        (d / "tower" / "a.txt").write_text("x")
        (d / "tower" / "无编号.html").write_text("x")
        (d / "secret.html").write_text("x")
        os.symlink(d / "secret.html", d / "tower" / "link.html")
        (d / "work" / "乙方").mkdir(parents=True)
        (d / "work" / "无关目录").mkdir()
        (d / "work" / ".隐藏").mkdir()
        (d / "work" / "外部链接").symlink_to(d)  # 工作文件下指向外面的符号链接
        (d / "companies.md").write_text("洪方壬方 | 红 | 在等 | 2026-10-01\n")
        env = {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(d / "tower")}), "TOWER_COMPANIES_FILE": str(d / "companies.md")}
        for p in (mock.patch.dict(os.environ, env), *([mock.patch.object(mirror_company, "WORK", d / "work")] if mirror_company else []),
                  mock.patch.object(mo, "_spawn", return_value=(202, "ok")), mock.patch.object(mo.remote, "forward", return_value=(202, "ok"))):
            p.start()
            self.addCleanup(p.stop)

    def test_pane(self):
        self.assertEqual(mo.handle({"pane": "w3J:p2A"}), (202, "ok"))
        mo.remote.forward.assert_called_once_with("/focus", b'{"pane": "w3J:p2A"}')
        for bad in ("w3J:p2A;rm", "../x", "", "w3J", 5):
            mo.remote.forward.reset_mock()
            self.assertEqual(mo.handle({"pane": bad})[0], 400, bad)
            mo.remote.forward.assert_not_called()

    def test_doc_ok_uses_open_html_with_number_key(self):
        self.assertEqual(mo.handle({"doc": "tower/#8 方案.html"})[0], 202)
        real = str(self.d / "tower" / "#8 方案.html")
        mo._spawn.assert_called_once_with([mo.OPEN_HTML, os.path.realpath(real), "#8 "])
        mo._spawn.reset_mock()
        mo.handle({"doc": "tower/无编号.html"})
        self.assertEqual(mo._spawn.call_args[0][0][2], "无编号.html")

    def test_doc_opens_unmarked_markdown_in_handoff_only(self):
        folder = self.d / "repo/.local/handoff"
        folder.mkdir(parents=True)
        (folder / "#9 记录.md").write_text("# 记录\n")
        (self.d / "tower" / "笔记.md").write_text("# 笔记\n")
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(folder), "kehu": str(self.d / "tower")})}):
            self.assertEqual(mo.handle({"doc": "tower/#9 记录.md"})[0], 202)
            mo._spawn.assert_called_once_with([mo.OPEN_HTML, os.path.realpath(folder / "#9 记录.md"), "#9 "])
            self.assertEqual(mo.handle({"doc": "kehu/笔记.md"})[0], 400)

    def test_reveal_img_only_finds_pictures_the_page_may_show(self):
        (self.d / "tower" / "截图 1.png").write_bytes(b"\x89PNG\r\n\x1a\n1234")
        os.symlink(self.d / "secret.html", self.d / "tower" / "link.png")
        self.assertEqual(mo.handle({"reveal_img": "/i/tower/%E6%88%AA%E5%9B%BE%201.png"}), (202, "ok"))
        mo._spawn.assert_called_once_with(["open", "-R", os.path.realpath(self.d / "tower" / "截图 1.png")])
        mo._spawn.reset_mock()
        for bad in ("/i/tower/../secret.html", "/i/tower/%2e%2e/secret.html", "/i/tower/link.png", "/i/tower/a.txt", "/i/tower/没有.png",
                    "/i/nope/a.png", "/etc/passwd", "tower/截图 1.png", "", 5):
            self.assertEqual(mo.handle({"reveal_img": bad})[0], 400, bad)
        mo._spawn.assert_not_called()

    def test_doc_bad(self):
        for bad in ("tower/../secret.html", "tower/link.html", "tower/a.txt", "nope/a.html", "tower/", "tower", "/etc/passwd",
                    "tower/%2e%2e/secret.html", "tower/#8 方案.html\0", "tower/不存在.html"):
            self.assertEqual(mo.handle({"doc": bad})[0], 400, bad)
        mo._spawn.assert_not_called()

    def test_reveal_ok_uses_real_path(self):
        (self.d / "tower" / "图.pdf").write_text("x")
        (self.d / "tower" / "alias.html").symlink_to(self.d / "tower" / "#8 方案.html")
        for rel in ("#8 方案.html", "图.pdf", "alias.html"):
            with self.subTest(rel=rel):
                mo._spawn.reset_mock()
                self.assertEqual(mo.handle({"reveal": "tower/" + rel}), (202, "ok"))
                mo._spawn.assert_called_once_with(["open", "-R", os.path.realpath(self.d / "tower" / rel)])

    def test_reveal_bad_never_spawns(self):
        for bad in ("tower/../secret.html", "tower/link.html", "tower/a.txt", "nope/a.html", "tower/", "tower", "/etc/passwd",
                    "tower/%2e%2e/secret.html", "tower/#8 方案.html\0", "tower/不存在.html", "tower/" + "a" * 400,
                    None, 1, True, [], {}):
            with self.subTest(bad=bad):
                self.assertEqual(mo.handle({"reveal": bad})[0], 400)
        mo._spawn.assert_not_called()
        mo.remote.forward.assert_not_called()

    @needs('company')
    def test_folder_ok_list_args(self):
        self.assertEqual(mo.handle({"folder": "乙方"})[0], 202)
        mo._spawn.assert_called_once_with(["open", str(self.d / "work" / "乙方")])
        mo._spawn.reset_mock()
        self.assertEqual(mo.handle({"folder": "洪方壬方"}), (404, "no folder"))  # 在 companies.md 里但没建目录
        mo._spawn.assert_not_called()

    def test_folder_bad(self):
        for bad in ("../work", "乙方/../..", "/etc", "未知公司", "", ".隐藏", "乙方/x", "外部链接"):
            self.assertIn(mo.handle({"folder": bad})[0], (400, 404), bad)
        mo._spawn.assert_not_called()

    def test_web(self):
        for ok in ("/", "/c", "/s", "/docs", "/s/w3J:p2A", "/s/w3J%3Ap2A"):
            self.assertEqual(mo.handle({"web": ok})[0], 202, ok)
        self.assertEqual(mo._spawn.call_args[0][0], ["open", "-a", "Google Chrome", "http://localhost:8792/s/w3J%3Ap2A"])
        mo._spawn.reset_mock()
        for bad in ("http://evil.com", "//evil.com", "/f/tower/x.html", "/s/../c", "/s/x", "/c?x=1", "/docs/", "c", "", "/s/w3J:p2A/send", "file:///etc/passwd"):
            self.assertEqual(mo.handle({"web": bad})[0], 400, bad)
        mo._spawn.assert_not_called()

    def test_shape(self):
        for bad in (None, [], "x", {}, {"pane": "w1:p1", "web": "/"}, {"task": 8}, {"company": "乙方"}, {"foo": "x"}, {"web": 1}, {"doc": ["a"]},
                    {"web": "/" + "a" * 500}):
            self.assertEqual(mo.handle(bad)[0], 400, bad)


if __name__ == "__main__":
    unittest.main()
