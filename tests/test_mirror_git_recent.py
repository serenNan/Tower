"""多候选待定时默认看最近写入的那棵、失效/已进 main 的树不再当候选、involved 有缓存、
手选的树没了存档保留并提示、子代理 sig 每文件只 stat 一次。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.git_changes.mirror_git_pick as pick
import tower_plugins.git_changes.mirror_git_recent as recent
import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_git_subagent as subagent
import tower_plugins.git_changes.mirror_git_task_scope as scope
import tower_plugins.git_changes.mirror_git_worktree as wt

MAIN, X, Y, Z = "/zr/repo", "/zr/repo/.claude/worktrees/x", "/zr/repo/.claude/worktrees/y", "/zr/repo/.claude/worktrees/z"
INFO = {"repo": MAIN, "trees": [{"path": MAIN, "branch": "main", "main": True},
                                {"path": X, "branch": "feat/x", "main": False},
                                {"path": Y, "branch": "feat/y", "main": False},
                                {"path": Z, "branch": "feat/z", "main": False}]}
PANE = {"id": "w3J:p1", "sid": "sid-1", "agent": "claude"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(self.tmp.name) / "p.json")}))
        self.gone = set()
        self.enterContext(mock.patch.object(res.os.path, "isdir", side_effect=lambda p: p not in self.gone))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda p: "/t.jsonl"))
        self.info = INFO
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: self.info))
        self.ev = (MAIN, [], [])
        self.enterContext(mock.patch.object(res.mirror_git, "evidence", side_effect=lambda p: self.ev))
        self.scope = {"status": "ambiguous", "path": None, "reason": "", "candidates": [X, Y], "ts": {X: 5.0, Y: 9.0}}
        self.enterContext(mock.patch.object(res, "task_scope", side_effect=lambda p, i=None, ps=None: self.scope))
        self.merged = set()
        self.enterContext(mock.patch.object(recent, "merged", side_effect=lambda main, tree: tree["path"] in self.merged))
        recent.forget()


class DefaultRecentTest(Base):
    def test_ambiguous_defaults_to_most_recent_write_but_stays_pending(self):
        r = res.resolve(PANE)
        self.assertEqual((r["status"], r["source"], r["selected"], r["cwd"]), ("ambiguous", "recent", Y, Y))
        self.assertEqual(r["candidates"], [X, Y])

    def test_no_write_time_for_any_candidate_falls_back_to_main(self):
        self.scope = {"status": "ambiguous", "path": None, "reason": "", "candidates": [X, Y]}
        r = res.resolve(PANE)
        self.assertEqual((r["status"], r["source"], r["selected"]), ("ambiguous", "unidentified", MAIN))

    def test_no_write_evidence_picks_most_recently_active_candidate_not_main(self):
        self.scope = {"status": "ambiguous", "path": None, "reason": "", "candidates": [X, Y]}
        with mock.patch.object(recent, "activity", side_effect=lambda t: {X: 5.0, Y: 9.0}.get(t, 0.0)):
            r = res.resolve(PANE)
        self.assertEqual((r["status"], r["source"], r["selected"], r["branch"], r["main"]),
                         ("ambiguous", "recent", Y, "feat/y", False))

    def test_write_evidence_beats_activity(self):
        with mock.patch.object(recent, "activity", side_effect=lambda t: {X: 99.0}.get(t, 0.0)) as act:
            self.assertEqual(res.resolve(PANE)["selected"], Y)  # scope["ts"] 里 Y 最新，不问 activity
        act.assert_not_called()

    def test_own_write_mtime_competes_with_executor_ts(self):
        self.ev = (MAIN, [(X + "/a.py", 1)], [])
        with mock.patch.object(recent, "_mtime", side_effect=lambda p, fb: 100.0 if p == X + "/a.py" else fb):
            self.assertEqual(res.resolve(PANE)["selected"], X)

    def test_user_pick_beats_recent(self):
        pick.set("sid-1", X)
        r = res.resolve(PANE)
        self.assertEqual((r["selected"], r["source"], r["status"]), (X, "pick", "recognized"))

    def test_block_exposes_source_for_the_header(self):
        self.assertEqual(res.block(PANE)["worktree"]["source"], "recent")


class ActivityTest(unittest.TestCase):
    def setUp(self):
        recent.forget()
        self.run = self.enterContext(mock.patch.object(recent.mirror_git_run, "_git", side_effect=self.fake_git))
        self.mt = {"/t/a.py": 50.0, "/t/new.txt": 70.0}
        self.enterContext(mock.patch.object(recent, "_mtime", side_effect=lambda p, fb=0.0: self.mt.get(p, fb)))
        self.status, self.head = b" M a.py\0?? new.txt\0R  to.py\0from.py\0", b"60\n"

    def fake_git(self, root, *args):
        return mock.Mock(returncode=0, stdout=self.status if args[0] == "status" else self.head)

    def test_newest_of_dirty_files_and_head_commit(self):
        self.assertEqual(recent.activity("/t"), 70.0)
        self.mt["/t/new.txt"] = 10.0
        recent.forget()
        self.assertEqual(recent.activity("/t"), 60.0)  # HEAD 提交时间更新

    def test_rename_origin_is_not_a_path_and_result_is_cached(self):
        recent.activity("/t")
        paths = [c.args[0] for c in recent._mtime.call_args_list]
        self.assertNotIn("/t/from.py", paths)
        self.assertIn("/t/to.py", paths)
        recent.activity("/t")
        self.assertEqual(self.run.call_count, 2)  # status + log 各一次，第二次吃缓存

    def test_stat_count_is_capped(self):
        self.status = b"".join(b" M f%d\0" % i for i in range(recent.STAT_CAP + 50))
        recent.activity("/t")
        self.assertEqual(recent._mtime.call_count, recent.STAT_CAP)

    def test_git_failure_is_zero(self):
        self.run.side_effect = OSError("boom")
        self.assertEqual(recent.activity("/t"), 0.0)


class PruneCandidatesTest(Base):
    def test_gone_dir_prunable_and_merged_trees_drop_out(self):
        self.scope = {"status": "ambiguous", "path": None, "reason": "", "candidates": [X, Y, Z],
                      "ts": {X: 1.0, Y: 9.0, Z: 5.0}}
        self.gone, self.merged = {Y}, {Z}
        r = res.resolve(PANE)
        self.assertEqual((r["status"], r["candidates"], r["selected"]), ("recognized", [X], X))
        self.assertEqual(r["source"], "scope")

    def test_prunable_tree_is_not_a_candidate(self):
        self.info = wt.normalize({**INFO, "trees": [dict(t, prunable=True) if t["path"] == Y else t for t in INFO["trees"]]})
        r = res.resolve(PANE)
        self.assertEqual((r["status"], r["candidates"]), ("recognized", [X]))

    def test_all_candidates_dead_is_unidentified(self):
        self.gone = {X, Y}
        r = res.resolve(PANE)
        self.assertEqual((r["status"], r["reason"], r["candidates"], r["selected"]), ("recognized", "main", [], MAIN))

    def test_single_recognized_path_that_is_merged_is_dropped(self):
        self.scope = {"status": "recognized", "path": X, "reason": "", "candidates": [X]}
        self.merged = {X}
        r = res.resolve(PANE)
        self.assertEqual((r["status"], r["reason"], r["selected"]), ("recognized", "main", MAIN))


class MergedCacheTest(unittest.TestCase):
    def test_cherry_equivalent_branch_is_merged_and_result_cached(self):
        recent.forget()
        run = mock.Mock(return_value=mock.Mock(returncode=0, stdout=b"- abc\n- def\n"))
        with mock.patch.object(recent.mirror_git_run, "_git", run):
            self.assertEqual([recent.merged(INFO["trees"][0], INFO["trees"][1]) for _ in range(5)], [True] * 5)
        self.assertEqual(run.call_count, 1)

    def test_unique_commit_or_fresh_branch_is_not_merged(self):
        recent.forget()
        for out in (b"- abc\n+ def\n", b""):
            with mock.patch.object(recent.mirror_git_run, "_git",
                                   return_value=mock.Mock(returncode=0, stdout=out)):
                recent.forget()
                self.assertFalse(recent.merged(INFO["trees"][0], INFO["trees"][1]), out)

    def test_git_failure_is_not_merged(self):
        recent.forget()
        with mock.patch.object(recent.mirror_git_run, "_git", side_effect=OSError("boom")):
            self.assertFalse(recent.merged(INFO["trees"][0], INFO["trees"][1]))


class InvolvedCacheTest(Base):
    def test_same_evidence_computes_involved_once(self):
        self.scope = {"status": "unidentified", "path": None, "reason": "no-evidence", "candidates": []}
        self.ev = (MAIN, [(X + "/a.py", 1)], [(Y + "/b.py", 2)])
        with mock.patch.object(recent, "_build", wraps=recent._build) as b:
            outs = [res.resolve(PANE)["involved"] for _ in range(5)]
        self.assertEqual(outs, [[X, Y]] * 5)
        self.assertEqual(b.call_count, 1)

    def test_new_evidence_or_new_tree_list_recomputes(self):
        self.scope = {"status": "unidentified", "path": None, "reason": "no-evidence", "candidates": []}
        self.ev = (MAIN, [(X + "/a.py", 1)], [])
        self.assertEqual(res.resolve(PANE)["involved"], [X])
        self.ev = (MAIN, [(X + "/a.py", 1), (Y + "/a.py", 2)], [])
        self.assertEqual(res.resolve(PANE)["involved"], [X, Y])
        self.info = {**INFO, "trees": INFO["trees"][:2]}
        self.assertEqual(res.resolve(PANE)["involved"], [X])


class GonePickTest(Base):
    def test_gone_pick_is_kept_and_reported(self):
        """手选的树没了：存档不动（第二次「打开工作区」才能继续 409），面板按自动显示并带 pick_gone。"""
        pick.set("sid-1", Z)
        self.gone, self.info = {Z}, {**INFO, "trees": INFO["trees"][:3]}  # 树从列表里消失、目录也没了
        for _ in range(2):
            r = res.resolve(PANE)
            self.assertEqual(pick.get("sid-1"), Z)
            self.assertEqual(r["pick_gone"], "z")
            self.assertNotEqual(r["source"], "pick")

    def test_valid_pick_has_no_pick_gone(self):
        pick.set("sid-1", X)
        self.assertEqual(res.resolve(PANE)["pick_gone"], "")
        self.assertEqual(res.block(PANE)["worktree"]["pick_gone"], "")


class SigStatOnceTest(unittest.TestCase):
    def test_each_subagent_file_is_stat_once(self):
        calls = []

        class E:
            name = "agent-1.jsonl"

            def stat(self):
                calls.append(1)
                return mock.Mock(st_mtime_ns=1, st_size=2)
        with mock.patch.object(subagent.os, "scandir", return_value=[E()]):
            subagent._SIG.clear()
            self.assertEqual(subagent.sig("/m/abc.jsonl"), (("agent-1.jsonl", 1, 2),))
        self.assertEqual(len(calls), 1)


class ExecutorRecencyTest(unittest.TestCase):
    """执行者往 ≥2 棵树写 -> task_scope 待定，带每棵的最近写入时间。"""

    def test_two_executors_two_trees_ambiguous_with_write_ts(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        real = os.path.realpath(tmp.name)
        main, tx, ty = f"{real}/repo", f"{real}/repo/.claude/worktrees/x", f"{real}/repo/.claude/worktrees/y"
        for d in (main, tx, ty):
            os.makedirs(d)
        fx, fy = Path(tx, "a.py"), Path(ty, "b.py")
        fx.write_text("1"), fy.write_text("2")
        os.utime(fx, (50.0, 50.0)), os.utime(fy, (80.0, 80.0))
        info = wt.normalize({"repo": main, "trees": [{"path": main, "branch": "main", "main": True},
                                                      {"path": tx, "branch": "feat/x", "main": False},
                                                      {"path": ty, "branch": "feat/y", "main": False}]})
        ev = {"/k1": (main, [(str(fx), 1)], []), "/k2": (main, [(str(fy), 1)], [])}
        scope._WRITTEN.clear()
        with mock.patch.object(scope, "peers", return_value=[("w:1", "sid-1", "/me"), ("w:2", "s2", "/k1"), ("w:3", "s3", "/k2")]), \
                mock.patch.object(scope.mirror_git, "_cwd", return_value=main), \
                mock.patch.object(scope.mirror_git, "evidence", side_effect=lambda p: ev[p]), \
                mock.patch.object(scope.index, "cached", return_value=[]):
            out = scope.task_scope(PANE, info, [PANE])
        self.assertEqual(out["status"], "ambiguous")
        self.assertEqual(out["ts"], {tx: 50.0, ty: 80.0})
        scope._WRITTEN.clear()


if __name__ == "__main__":
    unittest.main()
