"""mirror_docs 单测：栏目根、安全取文件、路径转链接。"""
from tests.feature_file import has
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.core.mirror_docs as md


class TestDocs(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "a b.html").write_text("x")
        (self.d / "n.txt").write_text("x")
        p = mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.d)})})
        p.start()
        self.addCleanup(p.stop)

    def test_locate(self):
        self.assertTrue(md.locate("tower", "a b.html").endswith("a b.html"))
        for col, rel in (("tower", "n.txt"), ("tower", "../x.html"), ("tower", ""), ("other", "a b.html")):
            self.assertIsNone(md.locate(col, rel), (col, rel))

    def test_to_url(self):
        self.assertEqual(md.to_url(self.d / "a b.html"), "/f/tower/a%20b.html")
        self.assertIsNone(md.to_url("/etc/passwd"))

    def test_roots_default_reads_env_at_call_time(self):
        with mock.patch.dict(os.environ, {"TOWER_COMPANIES_DIR": str(self.d), "TOWER_BIZ_REPO": "~/x", "TOWER_DAILY_DIR": str(self.d)}, clear=False):
            os.environ.pop("TOWER_MIRROR_ROOTS")
            r = md.roots()
            os.environ.update(TOWER_BIZ_REPO="", TOWER_DAILY_DIR="")
            self.assertEqual(set(r) - set(md.roots()), {"dock", "daily"})  # 没配就没有这两栏
        self.assertEqual(r["dock"], Path.home() / "x/.local/handoff")
        self.assertEqual(set(r), set(md.NAMES) - (set() if has("company") else {"companies"}))
        if "companies" in r:   # 公司插件给的栏目
            self.assertEqual(r["companies"], self.d)
        self.assertNotIn("/.claude/worktrees/", str(r["tower"]))



class TestSafeScan(unittest.TestCase):
    def test_hang_skipped(self):
        import threading
        ev = threading.Event()
        with tempfile.TemporaryDirectory() as t:
            with mock.patch.object(md, "_scan", side_effect=lambda r, rec: (ev.wait(5), [("a.html", 1)])[1]):
                self.assertIsNone(md.safe_scan("kehu", t, wait=0.2))
                self.assertIsNone(md.safe_scan("kehu", t, wait=0.2))  # 上次还卡着，立刻跳过
                ev.set()
            md._STUCK.clear()
            with mock.patch.object(md, "_scan", return_value=[("a.html", 1)]):
                self.assertEqual(md.safe_scan("kehu", t), [("a.html", 1)])
        self.assertEqual(md.safe_scan("kehu", "/不存在的目录"), [])

    def test_search_box_style_not_on_kind_tag(self):
        import tower_plugins.docs.mirror_docs_ui as mirror_docs_ui  # 「问卷」标签 class 是 tg q，裸 .q 会把它撑成搜索框
        self.assertNotRegex(mirror_docs_ui.CSS, r"(^|[}\s])\.q\{")
        self.assertIn("input.q{display:block", mirror_docs_ui.CSS)


if __name__ == "__main__":
    unittest.main()
