"""「自动」判断的证据与兜底：子代理（<sid>/subagents）的写入、已登记执行者的写入算进本线；
主树「有写证据」与「没证据只能兜底」分得开；手选的树目录没了就清掉存档；feed 每轮 resolve 只算一次。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_plugins.git_changes import mirror_git

import tower_plugins.git_changes.mirror_git_pick as pick
import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_git_subagent as subagent
import tower_plugins.git_changes.mirror_git_task_scope as scope
import tower_plugins.git_changes.mirror_git_worktree as wt

REPO, TREE = "/zz/repo", "/zz/repo/.claude/worktrees/x"


def tool(name, path, tid="w1", side=False):
    o = {"type": "assistant", "cwd": REPO, "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": tid, "name": name, "input": {"file_path": path}}]}}
    return {**o, "isSidechain": True} if side else o


def write_lines(path, *objs):
    Path(path).write_text("\n".join(json.dumps(o) for o in objs) + "\n", encoding="utf-8")


class SubagentEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.enterContext(mock.patch.object(subagent, "TTL", 0))
        self.main = Path(self.tmp.name) / "abc.jsonl"
        self.dir = Path(self.tmp.name) / "abc" / "subagents"
        self.dir.mkdir(parents=True)

    def agent(self, aid, lines, tid="toolu_AG1", main_has_call=True):
        write_lines(self.dir / f"agent-{aid}.jsonl", *lines)
        (self.dir / f"agent-{aid}.meta.json").write_text(json.dumps({"toolUseId": tid}), encoding="utf-8")
        call = tool("Agent", "/x", tid=tid)
        write_lines(self.main, call if main_has_call else tool("Read", "/y", tid="other"))

    def test_subagent_write_counts_as_session_write(self):
        self.agent("a1b2c3d4e5", [tool("Edit", TREE + "/a.py", side=True)])
        cwd, strong, _ = mirror_git.evidence(self.main)
        self.assertEqual(cwd, REPO)
        self.assertEqual([p for p, _ in strong], [TREE + "/a.py"])

    def test_subagent_failed_write_is_not_strong(self):
        fail = {"isSidechain": True, "type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "w1", "is_error": True, "content": "x"}]}}
        self.agent("a1b2c3d4e5", [tool("Edit", TREE + "/a.py", side=True), fail])
        _, strong, weak = mirror_git.evidence(self.main)
        self.assertEqual(strong, [])
        self.assertEqual([p for p, _ in weak], [TREE + "/a.py"])

    def test_subagent_without_call_in_main_tail_is_ignored(self):
        self.agent("a1b2c3d4e5", [tool("Edit", TREE + "/a.py", side=True)], main_has_call=False)
        _, strong, _ = mirror_git.evidence(self.main)
        self.assertEqual(strong, [])

    def test_main_write_after_dispatch_still_wins(self):
        self.agent("a1b2c3d4e5", [tool("Edit", TREE + "/a.py", side=True)])
        write_lines(self.main, tool("Agent", "/x", tid="toolu_AG1"), tool("Edit", REPO + "/docs.md", tid="m2"))
        _, strong, _ = mirror_git.evidence(self.main)
        newest = max(strong, key=lambda r: r[1])
        self.assertEqual(newest[0], REPO + "/docs.md")

    def test_subagent_growth_is_seen_without_main_changing(self):
        self.agent("a1b2c3d4e5", [tool("Read", TREE + "/a.py", side=True)])
        _, strong, _ = mirror_git.evidence(self.main)
        self.assertEqual(strong, [])
        write_lines(self.dir / "agent-a1b2c3d4e5.jsonl", tool("Edit", TREE + "/b.py", side=True))
        _, strong, _ = mirror_git.evidence(self.main)
        self.assertEqual([p for p, _ in strong], [TREE + "/b.py"])

    def test_plain_sidechain_lines_in_main_are_still_dropped(self):
        strong, weak = wt.paths([json.dumps(tool("Edit", TREE + "/a.py", side=True)).encode()])
        self.assertEqual((strong, weak), ([], []))

    def test_no_subagent_dir_changes_nothing(self):
        main = Path(self.tmp.name) / "solo.jsonl"
        write_lines(main, tool("Edit", TREE + "/a.py"))
        _, strong, _ = mirror_git.evidence(main)
        self.assertEqual([p for p, _ in strong], [TREE + "/a.py"])


INFO = wt.normalize({"repo": REPO, "trees": [{"path": REPO, "branch": "main", "main": True},
                                            {"path": TREE, "branch": "feat/x", "main": False}]})
PANE = {"id": "w3J:p1", "sid": "sid-1", "agent": "claude"}


class ExecutorWriteScopeTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(scope, "TTL", 0))
        scope._WRITTEN.clear()

    def test_registered_executor_write_to_worktree_counts_for_leader(self):
        child_ev = (REPO, [(TREE + "/a.py", 4)], [])
        with mock.patch.object(scope, "peers", return_value=[("w3J:p1", "sid-1", "/me"), ("w3J:p2", "sid-2", "/kid")]), \
                mock.patch.object(scope.mirror_git, "_cwd", return_value=REPO), \
                mock.patch.object(scope.mirror_git, "evidence", return_value=child_ev), \
                mock.patch.object(scope.index, "cached", return_value=[]):
            out = scope.task_scope(PANE, INFO, [PANE])
        self.assertEqual((out["status"], out["path"]), ("recognized", os.path.realpath(TREE)))

    def test_executor_with_only_main_writes_gives_no_scope(self):
        with mock.patch.object(scope, "peers", return_value=[("w3J:p1", "sid-1", "/me"), ("w3J:p2", "sid-2", "/kid")]), \
                mock.patch.object(scope.mirror_git, "_cwd", return_value=REPO), \
                mock.patch.object(scope.mirror_git, "evidence", return_value=(REPO, [(REPO + "/a.py", 1)], [])), \
                mock.patch.object(scope.index, "cached", return_value=[]):
            out = scope.task_scope(PANE, INFO, [PANE])
        self.assertEqual(out["status"], "unidentified")


class ExecutorWriteCacheTest(unittest.TestCase):
    def test_child_evidence_is_not_reparsed_on_every_request(self):
        """活跃执行者的 transcript 一直在变：TTL 内只算一次，否则每次请求都整份解析 512KB。"""
        scope._WRITTEN.clear()
        roots = [(REPO, "main", True), (TREE, "feat/x", False)]
        with mock.patch.object(scope.mirror_git, "evidence", return_value=(REPO, [(TREE + "/a.py", 1)], [])) as ev:
            self.assertEqual([scope._written("/kid-cache", roots) for _ in range(5)], [TREE] * 5)
        self.assertEqual(ev.call_count, 1)
        scope._WRITTEN.clear()


class ResolveBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.enterContext(tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(tmp.name) / "p.json"),
                                                       "TOWER_GIT_TASK_SCOPE": "0"}))
        self.gone = set()
        self.enterContext(mock.patch.object(res.os.path, "isdir", side_effect=lambda p: p not in self.gone))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda p: "/t.jsonl"))
        self.info = INFO
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: self.info))
        self.ev = (REPO, [], [])
        self.enterContext(mock.patch.object(res.mirror_git, "evidence", side_effect=lambda p: self.ev))


class MainReasonTest(ResolveBase):
    def test_main_without_any_evidence_is_fallback(self):
        r = res.resolve(PANE)
        self.assertEqual((r["cwd"], r["status"], r["reason"]), (REPO, "recognized", "main"))

    def test_main_with_main_write_evidence_is_recognized(self):
        self.ev = (REPO, [(REPO + "/a.py", 3)], [])
        r = res.resolve(PANE)
        self.assertEqual((r["cwd"], r["status"], r["reason"]), (REPO, "recognized", "main-write"))


class PickCleanupTest(ResolveBase):
    def test_picked_tree_whose_dir_is_gone_keeps_pick_and_is_reported(self):
        pick.set("sid-1", TREE)
        self.gone.add(TREE)
        self.info = wt.normalize({"repo": REPO, "trees": INFO["trees"][:1]})
        r = res.resolve(PANE)
        self.assertEqual((r["source"], r["pick_gone"]), ("cwd", os.path.basename(TREE)))
        self.assertEqual(pick.get("sid-1"), TREE)  # GET 不清存档；同名树重建会被旧手选选回，用户重选即覆盖

    def test_unlisted_but_existing_dir_keeps_pick(self):
        pick.set("sid-1", TREE)
        self.info = wt.normalize({"repo": REPO, "trees": INFO["trees"][:1]})
        res.resolve(PANE)
        self.assertEqual(pick.get("sid-1"), TREE)


class FeedResolveOnceTest(unittest.TestCase):
    def test_git_badge_reuses_one_resolve(self):
        import tower_app.features.web.chat.mirror_sessions as ms
        r = {"cwd": REPO, "selected": REPO, "source": "cwd", "branch": "main", "main": True, "status": "recognized",
             "reason": "main", "candidates": [], "options": [], "involved": [], "pick_gone": ""}
        with mock.patch.object(res, "resolve", return_value=r) as resolve, \
                mock.patch.object(mirror_git, "info", return_value={"branch": "main"}):
            out = ms._git(PANE, "/t.jsonl", [("g", [PANE])])
        self.assertEqual(resolve.call_count, 1)
        self.assertEqual(out["wt"], REPO)


if __name__ == "__main__":
    unittest.main()
