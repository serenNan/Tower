"""换组长留下的同名「归属失效」旧影子：有同名正常行时折进「旧会话」，其余照常显示。"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_list as listing
from tower_app.features.web.core.mirror_approve import BLOCKED

BAD = "登记的一端已退出"


def pane(pid, name="#C 额度页", status="做完", **kw):
    return dict(id=pid, sid=pid, name=name, status=status, color="#000", agent="claude", **kw)


class TestStaleFold(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_TASKS_FILE": tmp + "/tasks.json", "TOWER_BOARD_STATUS_DIR": tmp, "TOWER_MIRROR_ROOTS": "{}"}))

    def render(self, panes, selected="", pins=()):
        return listing.side([("Tower", panes)], selected, list(pins))

    def split(self, text):
        i = text.find('<details class="stale"')
        return (text, "") if i < 0 else (text[:i], text[i:])

    def test_same_name_live_and_stale_folds_stale(self):
        main, fold = self.split(self.render([pane("w1:p1", status="在跑"), pane("w1:p2", parent_invalid=BAD)]))
        self.assertIn('data-pid="w1:p1"', main)
        self.assertNotIn('data-pid="w1:p2"', main)
        self.assertIn('data-pid="w1:p2"', fold)
        self.assertIn("1 个旧会话", fold)

    def test_only_stale_no_live_shows_normally(self):
        text = self.render([pane("w1:p2", parent_invalid=BAD)])
        self.assertNotIn('class="stale"', text)
        self.assertIn('data-pid="w1:p2"', text)

    def test_stale_but_running_not_folded(self):
        text = self.render([pane("w1:p1", name="π - Tower"), pane("w1:p2", name="π - Tower", status="在跑", parent_invalid=BAD)])
        self.assertNotIn('class="stale"', text)
        self.assertIn('data-pid="w1:p2"', text)

    def test_pinned_or_selected_stale_not_folded(self):
        panes = [pane("w1:p1", status="在跑"), pane("w1:p2", parent_invalid=BAD)]
        for kw in ({"pins": ["w1:p2"]}, {"selected": "w1:p2"}):
            with self.subTest(kw=kw):
                self.assertNotIn('class="stale"', self.render(panes, **kw))

    def test_different_name_stale_not_folded(self):
        text = self.render([pane("w1:p1", status="在跑"), pane("w1:p2", name="#D 别的", parent_invalid=BAD)])
        self.assertNotIn('class="stale"', text)
        self.assertEqual(len(re.findall(r'data-pid="', text)), 2)

    def test_child_blocked_or_other_hub_not_folded(self):
        live = pane("w1:p1", status="在跑")
        cases = {"子会话": pane("w1:p2", parent_invalid=BAD, owner="w1:p1"),
                 "等确认": pane("w1:p2", status=BLOCKED, parent_invalid=BAD),
                 "另一页签有同名": pane("w1:p2", parent_invalid=BAD, hub="personal")}
        for label, stale in cases.items():
            with self.subTest(label):
                self.assertNotIn('class="stale"', self.render([live, stale]))


if __name__ == "__main__":
    unittest.main()
