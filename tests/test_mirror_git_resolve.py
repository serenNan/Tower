"""同源解析：URL 覆盖 / 手选 / 自动 / 现状 的优先与回落；删除的 worktree 静默回退；不合法的值不生效也不回显。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_plugins.git_changes import mirror_git_changes_api as chg

import tower_plugins.git_changes.mirror_git_history_api as log
import tower_plugins.git_changes.mirror_git_pick as pick
import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_git_worktree as wt

MAIN, X, Y = "/repo", "/repo/.claude/worktrees/x", "/repo/.claude/worktrees/y"
INFO = {"repo": MAIN, "trees": [{"path": MAIN, "branch": "main", "main": True},
                                {"path": X, "branch": "feat/x", "main": False},
                                {"path": Y, "branch": "feat/y", "main": False}]}
PANE = {"id": "w3J:p1", "sid": "sid-1", "agent": "claude"}


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(res.os.path, "isdir", return_value=True))
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(self.tmp.name) / "p.json")}))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda p: "/t.jsonl"))
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: INFO))
        self.ev = (MAIN, [], [])
        self.enterContext(mock.patch.object(res.mirror_git, "evidence", side_effect=lambda p: self.ev))

    def resolve(self, wt_arg=None):
        return res.resolve(PANE, wt_arg)

    def test_cwd_inside_worktree_is_reported_as_cwd(self):
        self.ev = (X, [], [])
        r = self.resolve()
        self.assertEqual((r["cwd"], r["source"], r["branch"]), (X, "cwd", "feat/x"))

    def test_auto_pick_from_write_paths(self):
        self.ev = (MAIN, [(Y + "/a.py", 1), (Y + "/b.py", 2)], [])
        r = self.resolve()
        self.assertEqual((r["cwd"], r["source"]), (Y, "auto"))

    def test_url_choice_beats_pick_and_auto(self):
        pick.set("sid-1", Y)
        self.ev = (MAIN, [(X + "/a.py", 1)], [])
        r = self.resolve(X)
        self.assertEqual((r["cwd"], r["source"]), (X, "url"))

    def test_pick_beats_auto(self):
        pick.set("sid-1", Y)
        self.ev = (MAIN, [(X + "/a.py", 1)], [])
        r = self.resolve()
        self.assertEqual((r["cwd"], r["source"]), (Y, "pick"))

    def test_unknown_url_value_is_ignored_and_not_echoed(self):
        pick.set("sid-1", Y)
        r = self.resolve("/etc/passwd")
        self.assertEqual((r["cwd"], r["source"]), (Y, "pick"))
        self.assertNotIn("/etc/passwd", json.dumps(r))

    def test_relative_and_non_listed_values_are_ignored(self):
        """非法值不生效、不回显；主树无证据仍正常识别。"""
        for bad in ("relative/x", MAIN + "-sibling", ""):
            r = self.resolve(bad)
            self.assertEqual((r["cwd"], r["source"]), (MAIN, "cwd"), bad)
            if bad:
                self.assertNotIn(bad, json.dumps(r))

    def test_deleted_worktree_falls_back_to_auto_without_rewriting_store(self):
        """手选树被删：静默回落，主树仍正常识别；目录还在（只是没列出）时存档不动。"""
        pick.set("sid-1", Y)
        fewer = {"repo": MAIN, "trees": INFO["trees"][:2]}
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: fewer))
        r = self.resolve()
        self.assertEqual((r["cwd"], r["source"]), (MAIN, "cwd"))
        self.assertEqual(pick.get("sid-1"), Y)  # 目录仍在：GET 不改存档（目录没了才清，见 test_mirror_git_auto_evidence）

    def test_sessions_do_not_share_choice(self):
        pick.set("sid-1", Y)
        self.assertEqual(self.resolve()["cwd"], Y)
        self.assertEqual(res.resolve({**PANE, "sid": "sid-2"})["cwd"], MAIN)

    def test_options_are_same_repo_and_label_distinguishes(self):
        r = self.resolve()
        self.assertEqual([o["path"] for o in r["options"]], [MAIN, X, Y])
        self.assertEqual([o["label"] for o in r["options"]], ["repo", "x", "y"])
        self.assertEqual([o["main"] for o in r["options"]], [True, False, False])

    def test_temp_only_writes_keep_cwd_and_stay_hand_pickable(self):
        """只有 TEMP 草稿：不自动切树、不因临时目录回到别处；列表仍在，可手选。"""
        self.ev = (X, [("/tmp/shot.png", 3), ("/var/folders/T/a.md", 4)], [])
        r = self.resolve()
        self.assertEqual((r["cwd"], r["source"], r["branch"]), (X, "cwd", "feat/x"))
        self.assertEqual([o["path"] for o in r["options"]], [MAIN, X, Y])

    def test_temp_draft_does_not_override_recent_worktree_evidence(self):
        self.ev = (MAIN, [(Y + "/a.py", 1), ("/tmp/draft.png", 9)], [])
        r = self.resolve()
        self.assertEqual((r["cwd"], r["source"]), (Y, "auto"))

    def test_no_cwd_means_no_panel(self):
        self.ev = (None, [], [])
        r = self.resolve()
        self.assertIsNone(r["cwd"])
        self.assertEqual(r["options"], [])

    def test_block_shape_for_frontend(self):
        pick.set("sid-1", Y)
        b = res.block(PANE)
        self.assertEqual(set(b), {"worktree", "cwd"})
        self.assertEqual(set(b["worktree"]), {"selected", "source", "branch", "main", "options",
                                             "status", "reason", "candidates", "involved", "pick_gone", "last"})
        self.assertEqual((b["worktree"]["status"], b["worktree"]["reason"]), ("recognized", "picked"))
        self.assertEqual((b["worktree"]["selected"], b["worktree"]["branch"]), (Y, "feat/y"))


class ScopePriorityTest(unittest.TestCase):
    """手选/URL 最高；自己的非主树优先，其后算主树 scope；主树 ambiguous/indexing 保留。"""

    def setUp(self):
        self.enterContext(mock.patch.object(res.os.path, "isdir", return_value=True))
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(self.tmp.name) / "p.json")}))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda p: "/t.jsonl"))
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: INFO))
        self.ev = (MAIN, [], [])
        self.enterContext(mock.patch.object(res.mirror_git, "evidence", side_effect=lambda p: self.ev))
        self.scope = {"status": "unidentified", "path": None, "reason": "no-evidence", "candidates": []}
        self.enterContext(mock.patch.object(res, "task_scope", side_effect=lambda p, i=None, ps=None: self.scope))

    def resolve(self, wt_arg=None):
        return res.resolve(PANE, wt_arg)

    def test_ambiguous_scope_is_not_masked_by_write_evidence(self):
        """scope 两棵树 + 写证据指向其中一棵：不许被 auto 收成 recognized。"""
        self.ev = (MAIN, [(X + "/a.py", 1)], [])
        self.scope = {"status": "ambiguous", "path": None, "reason": "", "candidates": [X, Y]}
        r = self.resolve()
        self.assertEqual((r["status"], r["reason"]), ("ambiguous", ""))
        self.assertEqual(r["candidates"], [X, Y])
        self.assertEqual(r["source"], "unidentified")
        self.assertEqual(r["cwd"], MAIN)          # 仅作「当前查看目录」，不是归属

    def test_ambiguous_children_do_not_override_non_main_cwd(self):
        """会话已在非主树内：子执行者多候选不能盖掉自己的 cwd。"""
        self.ev = (X, [], [])
        self.scope = {"status": "ambiguous", "path": None, "reason": "", "candidates": [X, Y]}
        r = self.resolve()
        self.assertEqual(r["status"], "recognized")
        self.assertEqual(r["candidates"], [])
        self.assertEqual(r["cwd"], X)
        self.assertEqual(r["source"], "cwd")

    def test_indexing_scope_keeps_reason_and_candidates(self):
        self.ev = (MAIN, [(X + "/a.py", 1)], [])
        self.scope = {"status": "unidentified", "path": None, "reason": "indexing", "candidates": [X]}
        r = self.resolve()
        self.assertEqual((r["status"], r["reason"], r["candidates"]), ("unidentified", "indexing", [X]))
        self.assertNotEqual(r["source"], "auto")

    def test_non_main_cwd_wins_over_unique_child_scope(self):
        self.ev = (X, [], [])
        self.scope = {"status": "recognized", "path": Y, "reason": "", "candidates": [Y]}
        r = self.resolve()
        self.assertEqual((r["cwd"], r["source"], r["status"], r["reason"]), (X, "cwd", "recognized", "session"))

    def test_pick_still_beats_scope(self):
        pick.set("sid-1", Y)
        self.ev = (MAIN, [], [])
        self.scope = {"status": "recognized", "path": X, "reason": "", "candidates": [X]}
        r = self.resolve()
        self.assertEqual((r["cwd"], r["source"]), (Y, "pick"))

    def test_final_no_evidence_still_falls_back_without_claiming_task(self):
        self.ev = (MAIN, [(X + "/a.py", 1)], [])
        r = self.resolve()
        self.assertEqual((r["cwd"], r["source"], r["reason"]), (X, "auto", "session"))


class ApiSameSourceTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(res.os.path, "isdir", return_value=True))
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(self.tmp.name) / "p.json")}))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda p: "/t.jsonl"))
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: INFO))
        self.enterContext(mock.patch.object(res.mirror_git, "evidence", lambda p: (MAIN, [(X + "/a.py", 1)], [])))
        self.enterContext(mock.patch.object(chg.sess, "sessions", lambda **_: [("g", [PANE])]))
        self.enterContext(mock.patch.object(chg.snap, "get", side_effect=lambda cwd, build, **kw: (
            {"root": cwd, "branch": "b", "head": "a" * 40, "detached": False, "is_main_worktree": False,
             "sig": "s1", "error": None, "incomplete": False, "taken_at": 1,
             "staged": [], "unstaged": [], "untracked": []}, dict(hit=False, stale=False, took_ms=1.0,
                                                                  fingerprint_ms=0.1, built_ms=0.9))))
        self.enterContext(mock.patch.object(chg.history if hasattr(chg, "history") else log.history, "current_head", lambda cwd: "a" * 40))
        self.enterContext(mock.patch.object(log.history, "list_log", lambda cwd, **kw: {
            "root": cwd, "branch": "b", "commits": [], "head": "a" * 40, "error": None}))

    def test_changes_and_history_share_selection(self):
        pick.set("sid-1", Y)
        _, body_a, _c, _h = chg.get("w3J:p1", None, None)
        _, body_b, _ = log.get("w3J:p1", None, None, query="")
        self.assertEqual(json.loads(body_a)["worktree"]["selected"], Y)
        self.assertEqual(json.loads(body_b)["worktree"]["selected"], Y)
        self.assertEqual(json.loads(body_a)["worktree"]["source"], "pick")
        self.assertEqual(json.loads(body_b)["worktree"]["source"], "pick")

    def test_url_wt_reaches_both_endpoints(self):
        code, body, _c, _h = chg.get("w3J:p1", None, None, wt=X)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["worktree"]["selected"], X)
        self.assertEqual(json.loads(body)["worktree"]["source"], "url")
        code, body, _ = log.get("w3J:p1", None, None, query="wt=" + X.replace("/", "%2F"))
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["worktree"]["selected"], X)

    def test_badge_uses_same_block(self):
        pick.set("sid-1", Y)
        _, body, _c, _h = chg.get("w3J:p1", None, None)
        panel = json.loads(body)["worktree"]
        self.assertEqual((panel["selected"], panel["branch"], panel["source"]), (Y, "feat/y", "pick"))
        self.assertEqual(res.block(PANE)["worktree"], panel)

    def test_invalid_url_value_falls_back_and_is_not_echoed(self):
        _, body, _c, _h = chg.get("w3J:p1", None, None, wt="/etc/passwd")
        self.assertEqual(json.loads(body)["worktree"]["selected"], X)
        self.assertNotIn("passwd", body)

    def test_pi_is_no_longer_excluded(self):
        self.assertTrue(res.is_git_agent({"agent": "pi"}))
        self.assertTrue(res.is_git_agent({"agent": "claude"}))
        self.assertFalse(res.is_git_agent({"agent": "opencode"}))


if __name__ == "__main__":
    unittest.main()
