"""工作树下拉的后端数据：porcelain 里的游离 / prunable 标记、手选不能落在 prunable 上、
块里带「本会话涉及的树」（involved），前端据此排序。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.git_changes.mirror_git_pick as pick
import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_git_worktree as wt

PORCELAIN = (b"worktree /zz/repo\0HEAD aaaaaaa1\0branch refs/heads/main\0\0"
             b"worktree /zz/repo/.claude/worktrees/x\0HEAD bbbbbbb2\0branch refs/heads/feat/x\0\0"
             b"worktree /zz/codex/9a/repo\0HEAD ccccccc3\0detached\0\0"
             b"worktree /zz/gone\0HEAD ddddddd4\0detached\0prunable gitdir file points to non-existent location\0\0")


class MarkersTest(unittest.TestCase):
    def listed(self):
        r = mock.Mock(returncode=0, stdout=PORCELAIN)
        with mock.patch.object(wt.subprocess, "run", return_value=r):
            return {t["path"]: t for t in wt.listed("/zz/repo", fresh=True)["trees"]}

    def test_detached_and_prunable_are_parsed(self):
        trees = self.listed()
        self.assertTrue(trees["/zz/codex/9a/repo"]["detached"])
        self.assertNotIn("prunable", trees["/zz/codex/9a/repo"])
        self.assertTrue(trees["/zz/gone"]["prunable"])
        self.assertEqual(trees["/zz/codex/9a/repo"]["head"], "ccccccc")

    def test_normal_trees_carry_no_extra_keys(self):
        t = self.listed()["/zz/repo/.claude/worktrees/x"]
        self.assertEqual(set(t), {"path", "branch", "main", "label"})


MAIN, X, Y = "/repo", "/repo/.claude/worktrees/x", "/repo/.claude/worktrees/y"
INFO = wt.normalize({"repo": MAIN, "trees": [{"path": MAIN, "branch": "main", "main": True},
                                            {"path": X, "branch": "feat/x", "main": False},
                                            {"path": Y, "branch": "feat/y", "main": False, "prunable": True}]})
PANE = {"id": "w3J:p1", "sid": "sid-1", "agent": "claude"}


class ResolveMarkersTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(res.os.path, "isdir", return_value=True))
        tmp = tempfile.TemporaryDirectory()
        self.enterContext(tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(tmp.name) / "p.json")}))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda p: "/t.jsonl"))
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: INFO))
        self.ev = (MAIN, [], [])
        self.enterContext(mock.patch.object(res.mirror_git, "evidence", side_effect=lambda p: self.ev))

    def test_prunable_tree_cannot_be_picked(self):
        pick.set("sid-1", Y)
        self.assertEqual(res.resolve(PANE)["source"], "cwd")
        self.assertEqual(res.resolve(PANE, Y)["source"], "cwd")
        self.assertFalse(res.save(PANE, Y))

    def test_involved_lists_trees_the_session_touched(self):
        self.ev = (MAIN, [(X + "/a.py", 3)], [(MAIN + "/r.py", 1)])
        self.assertEqual(res.resolve(PANE)["involved"], [X])

    def test_involved_includes_cwd_tree_and_skips_main(self):
        self.ev = (X, [], [])
        self.assertEqual(res.resolve(PANE)["involved"], [X])
        self.ev = (MAIN, [], [])
        self.assertEqual(res.resolve(PANE)["involved"], [])

    def test_task_scope_candidates_count_as_involved(self):
        self.enterContext(mock.patch.object(res, "task_scope", return_value={
            "status": "ambiguous", "path": None, "reason": "", "candidates": [X]}))
        self.assertEqual(res.resolve(PANE)["involved"], [X])

    def test_block_and_badge_expose_involved(self):
        self.ev = (MAIN, [(X + "/a.py", 3)], [])
        self.assertEqual(res.block(PANE)["worktree"]["involved"], [X])
        self.assertEqual(res.badge(PANE, {"x": 1})["worktree"]["involved"], [X])


if __name__ == "__main__":
    unittest.main()
