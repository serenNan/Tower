"""空闲行收起：只收空闲、没置顶、没选中、没未读、不是子会话的行（带折叠子会话的父行保留）；摘要写数量 + 前 3 个运行时图标 + 剩余数。"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_list as listing
import tower_app.features.web.home.mirror_ui_rowtips as rowtips


def pane(pid, **kw):
    p = dict(id=pid, sid=pid, name=f"#{pid[-1]} 任务", status="空闲", color="#000",
             agent="claude", mt=100.0, ago="1m", sum="")
    p.update(kw)
    return p


class TestIdleFold(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_TASKS_FILE": self.tmp + "/tasks.json",
            "TOWER_BOARD_STATUS_DIR": self.tmp,
            "TOWER_MIRROR_ROOTS": "{}",
            "TOWER_SESSION_SEEN": self.tmp + "/session_seen.json",
        }))

    def render(self, panes, selected="", pins=(), seen=None):
        if seen is not None:
            import tower_app.features.web.home.mirror_session_seen as s
            s.save(seen)
        return listing.side([("Tower", panes)], selected, list(pins))

    def split(self, text):
        i = text.find('<details class="idlefold"')
        return (text, "") if i < 0 else (text[:i], text[i:])

    def test_idle_rows_folded_out_of_body(self):
        main, fold = self.split(self.render([pane("w1:p1"), pane("w1:p2", status="做完", name="#2 另一个")]))
        self.assertNotIn('data-pid="w1:p1"', main)
        self.assertIn('data-pid="w1:p1"', fold)
        self.assertIn("空闲 2", fold)

    def test_running_pinned_selected_unread_stay(self):
        cases = {
            "在跑": pane("w1:p9", status="在跑"),
            "置顶": pane("w1:p9", status="空闲"),
            "选中": pane("w1:p9", status="空闲"),
            "未读": pane("w1:p9", status="空闲", mt=500.0),
        }
        for label, row in cases.items():
            kw = {"pins": ["w1:p9"]} if label == "置顶" else {"selected": "w1:p9"} if label == "选中" else {}
            with self.subTest(label=label):
                text = self.render([pane("w1:p1", status="在跑"), row], seen={"w1:p1": 100.0, "w1:p9": 100.0}, **kw)
                self.assertNotIn('<details class="idlefold"', text)
                self.assertIn('data-pid="w1:p9"', text)

    def test_child_never_gets_its_own_row(self):
        text = self.render([pane("w1:p1"), pane("w1:p2", nested=True, parent_depth=1, owner="w1:p1")],
                           seen={"w1:p1": 100.0, "w1:p2": 100.0})
        self.assertIn('data-pid="w1:p1"', text)  # 父行留着
        self.assertIn("subagents", text)  # 子会话提醒没被折叠藏掉
        self.assertNotIn('data-pid="w1:p2"', text)  # 子会话本来就不占行

    def test_idle_parent_with_folded_children_stays(self):
        text = self.render([pane("w1:p1"), pane("w1:p2", nested=True, parent_depth=1, owner="w1:p1")],
                           seen={"w1:p1": 100.0, "w1:p2": 100.0})
        self.assertIn('data-pid="w1:p1"', text)
        self.assertNotIn('<details class="idlefold"', text)

    def test_done_status_with_idle_state_folds(self):
        """真实数据里停下的会话 status 多是「做完」，按状态灰档收，不看 status。"""
        main, fold = self.split(self.render([pane("w1:p1", status="做完"), pane("w1:p2", status="不在")]))
        self.assertNotIn('data-pid="w1:p1"', main)
        self.assertIn('data-pid="w1:p1"', fold)
        self.assertIn("空闲 2", fold)

    def test_idle_status_but_waiting_or_running_does_not_fold(self):
        """台账根 pane 常年标「空闲」，实际在等你或正在跑：不能收。"""
        for label, row in {"等你指示": pane("w1:p9", status="空闲", line="you", line_label="待你指示"),
                           "在跑": pane("w1:p9", status="空闲", line="run", line_label="在跑")}.items():
            with self.subTest(label=label):
                text = self.render([pane("w1:p1", status="在跑"), row], seen={"w1:p1": 100.0, "w1:p9": 100.0})
                self.assertNotIn('<details class="idlefold"', text)
                self.assertIn('data-pid="w1:p9"', text)

    def test_stuck_row_does_not_fold(self):
        text = self.render([pane("w1:p1", status="做完", stuck="API Error: 500")], seen={"w1:p1": 100.0})
        self.assertNotIn('<details class="idlefold"', text)
        self.assertIn('data-pid="w1:p1"', text)

    def test_summary_shows_three_icons_and_rest(self):
        rows = [pane(f"w1:p{i}", agent=a) for i, a in enumerate(["claude", "codex", "opencode", "pi", "agy"], start=1)]
        text = self.render(rows)
        summary = re.search(r'<details class="idlefold"[^>]*><summary[^>]*>(.*?)</summary>', text).group(1)
        self.assertIn("空闲 5", summary)
        self.assertEqual(summary.count('"dot dico"'), 3)
        self.assertIn("+2", summary)

    def test_each_fold_says_whose_it_is_without_joining_the_search_text(self):
        rows = [pane(f"w1:p{i}", name=f"#{i} 甲", hub=h) for i, h in enumerate(["work", "work", "personal", "personal", "personal"], start=1)]
        text = self.render(rows)
        self.assertEqual(re.findall(r'data-hub="(\w+)"><summary aria-label="([^"]+)"><span class="ifn" data-of="([^"]+)">([^<]+)<', text),
                         [("work", "工作，空闲 2 个会话", "工作", "空闲 2"), ("personal", "个人，空闲 3 个会话", "个人", "空闲 3")])
        self.assertIn('.ifn[data-of]::before{content:attr(data-of) " · "}', rowtips.ROW_CSS)

    def test_fold_sits_after_body_rows_and_before_stale_fold(self):
        text = self.render([pane("w1:p1", status="在跑", name="#1 任务"), pane("w1:p2"), pane("w1:p4", name="#4 另一条"),
                            pane("w1:p3", name="#1 任务", parent_invalid="登记的一端已退出")],
                           seen={"w1:p1": 100.0, "w1:p2": 100.0, "w1:p3": 100.0, "w1:p4": 100.0})
        self.assertLess(text.index('data-pid="w1:p1"'), text.index('<details class="idlefold"'))
        self.assertLess(text.index('<details class="idlefold"'), text.index('<details class="stale"'))

    def test_pinned_row_stays_in_pinned_group(self):
        text = self.render([pane("w1:p1", status="空闲"), pane("w1:p2", status="空闲", name="#2 别的"),
                            pane("w1:p5", status="空闲", name="#5 再一条")], pins=["w1:p1"])  # 至少两条空闲才折叠
        main, fold = self.split(text)
        self.assertIn('data-pid="w1:p1"', main)
        self.assertIn('data-pid="w1:p2"', fold)

    def test_fold_key_is_stable_across_polls(self):
        a = self.render([pane("w1:p1"), pane("w1:p2", name="#2 别的")])
        b = self.render([pane("w1:p1"), pane("w1:p2", name="#2 别的")])
        keys = lambda t: re.findall(r'<details class="idlefold" data-key="([^"]+)"', t)
        self.assertTrue(keys(a))
        self.assertEqual(keys(a), keys(b))


if __name__ == "__main__":
    unittest.main()


class TestMinFold(unittest.TestCase):
    def test_single_idle_row_is_not_folded(self):
        import tower_app.features.web.home.mirror_list as listing
        rows = [dict(id="a", name="甲", status="做完", hub="work", agent="claude")]
        html_ = listing._rows([("", rows)], None, (), {"a": "idle"}, set(), fold=True)
        self.assertNotIn("idlefold", html_)
        self.assertIn('data-pid="a"', html_)

    def test_two_idle_rows_fold(self):
        import tower_app.features.web.home.mirror_list as listing
        rows = [dict(id=i, name=i, status="做完", hub="work", agent="claude") for i in ("a", "b")]
        html_ = listing._rows([("", rows)], None, (), {"a": "idle", "b": "idle"}, set(), fold=True)
        self.assertIn("空闲 2", html_)
