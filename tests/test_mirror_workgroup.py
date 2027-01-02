"""类别小标签与旧台账归类回落；左栏保持平铺，不按公司分组；不碰 herdr 和真实台账。"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_list as listing
import tower_app.features.web.home.mirror_workgroup as wg


def row(i, name, company="", cat="", mt=0, **kw):
    return dict(id=i, name=name, status="空闲", color="#000", company=company, cat=cat, mt=mt, **kw)


class TestInfo(unittest.TestCase):
    def test_explicit_cat_wins(self):
        self.assertEqual(wg.task_info({"company": "乙方", "cat": "company", "title": "乙方 · 270000009 x"}), ("乙方", "company"))

    def test_legacy_fallbacks(self):
        self.assertEqual(wg.task_info({"company": "通用", "title": "通用 · x"}), ("通用", "general"))
        self.assertEqual(wg.task_info({"company": "乙方", "title": "乙方 · 270000009 x"}), ("乙方", "fix"))
        self.assertEqual(wg.task_info({"company": "地方", "title": "地方 · 长荣"}), ("地方", "company"))
        self.assertEqual(wg.task_info({"title": "包装单位错 270000008"}), ("", "fix"))
        self.assertEqual(wg.task_info({"company": "乙方", "cat": "bogus", "title": "t"})[1], "company")


class TestSide(unittest.TestCase):
    def test_flat_rows_without_category_badges_or_company_headers(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": tmp + "/t.json", "TOWER_BOARD_STATUS_DIR": tmp, "TOWER_MIRROR_ROOTS": "{}"}))
        ps = [row("w:p1", "#1 乙方 · 接入", "乙方", "company", agent="claude"),
              row("w:p2", "#2 乙方 · 270000009 x", "乙方", "fix", agent="claude"),
              row("w:p3", "#3 通用 · y", "通用", "general", agent="claude")]
        for p in ps:
            p["hub"] = "work"
        side = listing.side([("s", ps)], "w:p1", [])
        self.assertNotIn('class="grp"', side)
        self.assertNotIn("data-grp", side)
        self.assertEqual(re.findall(r'data-pid="([^"]+)"', side), ["w:p1", "w:p2", "w:p3"])
        self.assertNotRegex(side, r'class="ct (company|fix)"')
        self.assertIn('乙方 · 接入', side)


if __name__ == "__main__":
    unittest.main()
