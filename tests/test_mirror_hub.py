"""总管会话识别：新名优先，缺失时只兼容旧名。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_hub as hub


class TestHub(unittest.TestCase):
    def test_preferred_alias_wins_regardless_of_order(self):
        old, new = {"name": "总管"}, {"name": " 工作总管 "}
        for panes in ([old, new], [new, old]):
            self.assertIs(hub.find(iter(panes)), new)

    def test_old_alias_and_label_field(self):
        old = {"label": " 总管 "}
        self.assertIs(hub.find([old], key="label"), old)

    def test_missing_and_other_resident(self):
        self.assertIsNone(hub.find([]))
        self.assertIsNone(hub.find([{"name": "想法总管"}]))

    def test_matches_only_exact_aliases(self):
        for name in ("工作总管", " 总管 "):
            self.assertTrue(hub.matches(name))
        for name in ("想法总管", "工作总管备份", ""):
            self.assertFalse(hub.matches(name))
