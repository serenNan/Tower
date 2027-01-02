"""通用图标：每个都能直接放进 <path d>，形状转得对，自带插件都写了图标和分类。"""
import json
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from tools import lucide_icons
from tower_app.features.web.core import mirror_icons as icons


class Icons(unittest.TestCase):
    def test_every_icon_is_a_plain_path(self):
        table = json.loads(icons.FILE.read_text(encoding="utf-8"))
        self.assertGreater(len(table), 2000)
        for name, d in table.items():
            self.assertRegex(d, r"\AM[MmLlHhVvCcSsQqTtAaZz0-9 .,-]+\Z", name)

    def test_shapes(self):
        for source, want in (('<path d="m12 3-1.9 5.8"/>', "M12 3l-1.9 5.8"), ('<path d="m5 8 2 2"/>', "M5 8l2 2"), ('<path d="m9 18h2"/>', "M9 18h2"),
                             ('<path d="M9 18 3 4"/>', "M9 18L3 4"), ('<circle cx="12" cy="12" r="3"/>', "M9 12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0"),
                             ('<line x1="1" x2="3" y1="2" y2="4"/>', "M1 2L3 4"), ('<rect width="4" height="2" x="1" y="1"/>', "M1 1h4v2h-4z")):
            self.assertEqual(re.sub(r"\s+", " ", lucide_icons.shape(ET.fromstring(source))), want)

    def test_names(self):
        self.assertTrue(icons.has("mic"))
        self.assertFalse(icons.has("no-such-icon"))
        self.assertNotIn("class", icons.svg("mic"))

    def test_bundled_plugins_say_both(self):
        for file in (Path(__file__).resolve().parents[1] / "tower_plugins").glob("*/plugin.json"):
            said = json.loads(file.read_text(encoding="utf-8"))
            self.assertTrue({"icon", "category"} <= set(said), file)


if __name__ == "__main__":
    unittest.main()
