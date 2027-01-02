"""日报栏目：TOWER_DAILY_DIR 指向的目录作为讲解页栏目根，只读、只放行目录内 .html。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SD))
import tower_app.features.web.core.mirror_docs as md
import tower_plugins.docs.mirror_docs_view as view


class TestDaily(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.top = Path(t.name)
        self.d = self.top / "讲解页"
        self.d.mkdir()
        p = mock.patch.dict(os.environ, {"TOWER_DAILY_DIR": str(self.d)})
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("TOWER_MIRROR_ROOTS", None)

    def files(self):
        cab = {c["col"]: c for c in view._cab({})}
        return [f["title"] for f in cab["daily"]["files"]], cab["daily"]

    def test_sorted_by_mtime_not_name(self):
        for name, mt in (("10.2 日报.html", 300), ("9.30 日报.html", 500), ("10.20 日报.html", 100)):
            f = self.d / name
            f.write_text("<h1>x</h1>")
            os.utime(f, (mt, mt))
        titles, cab = self.files()
        self.assertEqual(titles, ["9.30 日报", "10.2 日报", "10.20 日报"])
        self.assertEqual(cab["name"], "日报")

    def test_missing_dir_is_empty(self):
        with mock.patch.dict(os.environ, {"TOWER_DAILY_DIR": str(self.top / "nope")}):
            titles, cab = self.files()
        self.assertEqual((titles, cab["n"], cab["bad"]), ([], 0, False))

    def test_subdirectories_not_listed(self):
        (self.d / "10.1 日报.html").write_text("x")
        (self.d / "sub").mkdir()
        (self.d / "sub" / "深层.html").write_text("x")
        titles, _ = self.files()
        self.assertEqual(titles, ["10.1 日报"])

    def test_entry_on_top_and_not_in_cabinet_row(self):
        import tower_plugins.docs.mirror_docs_js as js
        src = js.JS
        self.assertIn('dy=D.cab.find(function(c){return c.col==="daily"})', src)
        self.assertNotIn('资料柜', src)

    def test_locate_accepts_html_only(self):
        (self.d / "10.1 日报.html").write_text("x")
        (self.d / "n.txt").write_text("x")
        (self.d / "n.md").write_text("x")
        self.assertTrue(md.locate("daily", "10.1 日报.html").endswith("10.1 日报.html"))
        for rel in ("n.txt", "n.md", "nope.html", "../x.html", ""):
            self.assertIsNone(md.locate("daily", rel), rel)

    def test_traversal_and_symlink_rejected(self):
        (self.top / "secret.html").write_text("s")
        (self.d / "link.html").symlink_to(self.top / "secret.html")
        (self.d / "dir").symlink_to(self.top)
        for rel in ("../secret.html", "link.html", "dir/secret.html", "a/../../secret.html"):
            self.assertIsNone(md.locate("daily", rel), rel)
        titles, _ = self.files()
        self.assertEqual(titles, [])


if __name__ == "__main__":
    unittest.main()
