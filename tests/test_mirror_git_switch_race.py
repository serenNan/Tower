"""快速切 worktree 的回归：在途请求不覆盖新选择、缓存/并发按所选树隔离、POST 才写选择。"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_plugins.git_changes import mirror_git_changes_api as chg

import tower_plugins.git_changes.mirror_git_pick as pick
import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_git_worktree as wt
import tower_plugins.git_changes.mirror_git_snapshot as snap
from tests.test_mirror_git_changes_api import META, listed

MAIN, X, Y = "/repo", "/repo/.claude/worktrees/x", "/repo/.claude/worktrees/y"
INFO = {"repo": MAIN, "trees": [{"path": MAIN, "branch": "main", "main": True},
                                {"path": X, "branch": "feat/x", "main": False},
                                {"path": Y, "branch": "feat/y", "main": False}]}
PANE = {"id": "w3J:r1", "sid": "sid-r", "agent": "claude"}


class RaceBase(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(res.os.path, "isdir", return_value=True))
        snap.clear()
        self.addCleanup(snap.clear)
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(self.tmp.name) / "p.json")}))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda p: "/t.jsonl"))
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: INFO))
        self.enterContext(mock.patch.object(res.mirror_git, "evidence", lambda p: (MAIN, [], [])))
        self.enterContext(mock.patch.object(chg.sess, "sessions", lambda **_: [("g", [PANE])]))
        self.enterContext(mock.patch.object(chg, "_shared", return_value={"n": 1, "panes": ["w3J:r1"]}))
        self.enterContext(mock.patch.object(chg.up, "attach"))
        self.enterContext(mock.patch.object(snap, "get", side_effect=lambda cwd, build, **kw: (listed(cwd), dict(META))))
        self.enterContext(mock.patch.dict(chg._PREVIOUS, clear=True))
        self.enterContext(mock.patch.dict(chg._PENDING, clear=True))
        self.release = threading.Event()
        self.addCleanup(self.release.set)


class PendingKeyedByTreeTest(RaceBase):
    def test_second_tree_is_not_blocked_by_first_in_flight(self):
        """同一 pane 快速切换：旧树在途时，新树的请求照样能跑（不是 busy）。"""
        def slow(cwd, build, **kw):
            if cwd == X:
                self.release.wait(1)
                return None, {}
            return listed(cwd), dict(META)
        with mock.patch.object(snap, "get", side_effect=slow):
            first = threading.Thread(target=chg.get, args=("w3J:r1", None, None, X))
            first.start()
            time.sleep(0.05)
            code, body, _c, _h = chg.get("w3J:r1", None, None, Y)
        self.assertEqual(code, 200)
        d = json.loads(body)
        self.assertEqual(d["worktree"]["selected"], Y)
        self.assertNotEqual(d.get("error_code"), "busy")
        first.join(2)

    def test_previous_cache_is_per_tree_not_per_pane(self):
        with mock.patch.object(snap, "get", side_effect=lambda cwd, build, **kw: (listed(cwd), dict(META))):
            chg.get("w3J:r1", None, None, X)
            chg.get("w3J:r1", None, None, Y)
        self.assertEqual(json.loads(chg._PREVIOUS[chg._key("w3J:r1", Y)][1])["root"], Y)
        self.assertEqual(set(chg._PREVIOUS), {chg._key("w3J:r1", X), chg._key("w3J:r1", Y)})

    def test_stale_worker_does_not_overwrite_newer_previous(self):
        """旧树的请求晚到，不能把新树的缓存盖成旧树。"""
        order = []

        def slow(cwd, build, **kw):
            if cwd == X:
                self.release.wait(1)
            return listed(cwd), dict(META)
        with mock.patch.object(snap, "get", side_effect=slow):
            old = threading.Thread(target=chg.get, args=("w3J:r1", None, None, X))
            old.start()
            time.sleep(0.05)
            chg.get("w3J:r1", None, None, Y)
            self.release.set()
            old.join(2)
        order.append(chg._PREVIOUS[chg._key("w3J:r1", Y)])
        self.assertEqual(json.loads(order[0][1])["root"], Y)
        self.assertEqual(json.loads(chg._PREVIOUS[chg._key("w3J:r1", X)][1])["root"], X)

    def test_fallback_never_serves_another_tree_body(self):
        """超时回落只给同一棵树的旧响应；别的树不借。"""
        with mock.patch.object(snap, "get", side_effect=lambda cwd, build, **kw: (listed(cwd), dict(META))):
            chg.get("w3J:r1", None, None, X)
        def stalled(cwd, build, **kw):
            self.release.wait(1)
            return None, {}
        with mock.patch.object(snap, "get", side_effect=stalled), mock.patch.object(chg, "BUDGET_MS", 60):
            code, body, _c, _h = chg.get("w3J:r1", None, None, Y)
        d = json.loads(body)
        self.assertNotEqual(d.get("sig"), "s1")  # 不是 X 的形状
        self.assertNotEqual(d.get("root"), X)
        self.assertIn(d.get("error_code"), ("timeout", "busy"))
        self.assertFalse(d.get("complete"))

    def test_switching_back_reuses_that_trees_previous(self):
        with mock.patch.object(snap, "get", side_effect=lambda cwd, build, **kw: (listed(cwd), dict(META))):
            chg.get("w3J:r1", None, None, X)
            chg.get("w3J:r1", None, None, Y)
        def stalled(cwd, build, **kw):
            self.release.wait(1)
            return None, {}
        with mock.patch.object(snap, "get", side_effect=stalled), mock.patch.object(chg, "BUDGET_MS", 60):
            code, body, _c, _h = chg.get("w3J:r1", None, None, X)
        d = json.loads(body)
        self.assertEqual(d["root"], X)  # 切回去还能用那棵树自己的旧快照
        self.assertEqual(d["error_code"], "timeout")


class BadgeSameSourceTest(RaceBase):
    def test_badge_and_panel_report_same_selection(self):
        pick.set("sid-r", Y)
        code, body, _c, _h = chg.get("w3J:r1", None, None)
        self.assertEqual(json.loads(body)["worktree"]["selected"], Y)
        badge = res.block(PANE)["worktree"]
        self.assertEqual((badge["selected"], badge["source"]), (Y, "pick"))

    def test_badge_carries_selection_into_git_info(self):
        pick.set("sid-r", Y)
        g = res.badge(PANE, {"branch": "feat/y", "text": "feat/y"})
        self.assertEqual((g["wt"], g["worktree"]["selected"], g["worktree"]["source"]), (Y, Y, "pick"))
        self.assertEqual(g["text"], "feat/y")  # 摘要字段原样保留
        self.assertEqual(res.badge(PANE, None), None)


class PersistOnPostTest(RaceBase):
    def test_get_never_writes_pick_file(self):
        chg.get("w3J:r1", None, None, X)
        self.assertFalse(pick.path().exists())

    def test_post_stores_and_clears(self):
        self.assertTrue(chg.save_pick("w3J:r1", Y))
        self.assertEqual(pick.get("sid-r"), Y)
        self.assertTrue(chg.save_pick("w3J:r1", ""))
        self.assertEqual(pick.get("sid-r"), "")

    def test_post_rejects_value_outside_worktree_list_and_writes_nothing(self):
        for bad in ("/etc/passwd", "relative/x", MAIN + "-sibling", None):
            self.assertFalse(chg.save_pick("w3J:r1", bad))
        self.assertFalse(pick.path().exists())

    def test_post_clears_a_choice_whose_tree_is_gone(self):
        pick.set("sid-r", Y)
        fewer = {"repo": MAIN, "trees": INFO["trees"][:2]}
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: fewer))
        self.assertTrue(chg.save_pick("w3J:r1", ""))
        self.assertEqual(pick.get("sid-r"), "")


if __name__ == "__main__":
    unittest.main()
