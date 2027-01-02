"""归属裁决：去重后按数量定三态，永不挑"最好"那棵；账本无字段就不读。

候选只由两类东西派生：真实父子登记（defer 给 peers 用例）+ 成功创建记录；
这里管的是拿事件集合做裁决、以及"账本里没有 worktree/branch 就不该去读"。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_plugins.git_changes.mirror_git_task_scope as scope
import tower_plugins.git_changes.mirror_git_task_scope_index as index
import tower_plugins.git_changes.mirror_git_task_scope_peers as peers_of

FIXTURE = ROOT / "tests/fixtures/git_task_scope_codex_exec.jsonl"

REPO = "/repo"
MAIN = REPO
REALTREE = "/repo/.claude/worktrees/herdr-pstar-eval3"   # 真实样本里那棵树（脱敏后的路径）
X = "/repo/.claude/worktrees/x"
Y = "/repo/.claude/worktrees/y"
INFO = {"repo": REPO, "trees": [{"path": MAIN, "branch": "main", "main": True},
                                {"path": X, "branch": "feat/x", "main": False},
                                {"path": Y, "branch": "feat/y", "main": False}]}


def _pane(pid, sid, rt="codex", **kw):
    return {"id": pid, "pane": pid, "sid": sid, "session_id": sid, "agent": rt, "runtime": rt,
            "terminal_id": kw.get("term", "t-" + pid), "workspace_id": kw.get("ws", "w"),
            "tab_id": kw.get("tab", "w:t1")}


def _anchor(row):
    return {k: row.get(k) for k in ("pane", "terminal_id", "runtime", "workspace_id", "tab_id",
                                    "session_id")}


def _record(child, parent, revoked=""):
    return {"child_pane": child["pane"], "child_anchor": json.dumps(_anchor(child)),
            "parent_anchor": json.dumps(_anchor(parent)), "updated_at": "t1", "invalid_reason": revoked}


class CandidateDecisionTest(unittest.TestCase):
    """集合去重后按数量裁决；永不挑"最好"那棵。"""

    def decide(self, events):
        return scope.decide(events, INFO)

    def test_single_candidate_recognized(self):
        d = self.decide([{"repo": REPO, "worktree": X, "branch": "feat/x"}])
        self.assertEqual((d["status"], d["path"], d["reason"]), ("recognized", X, ""))
        self.assertEqual(d["branch"], "feat/x")
        self.assertFalse(d["main"])

    def test_duplicate_events_dedupe_to_one(self):
        ev = {"repo": REPO, "worktree": X, "branch": "feat/x"}
        self.assertEqual(self.decide([ev, dict(ev)])["status"], "recognized")

    def test_same_tree_different_branch_text_still_one(self):
        ev = {"repo": REPO, "worktree": X, "branch": "feat/x"}
        self.assertEqual(self.decide([ev, {**ev, "branch": ""}])["path"], X)

    def test_two_candidates_ambiguous_no_pick(self):
        d = self.decide([{"repo": REPO, "worktree": X, "branch": "feat/x"},
                         {"repo": REPO, "worktree": Y, "branch": "feat/y"}])
        self.assertEqual(d["status"], "ambiguous")
        self.assertIsNone(d["path"])
        self.assertEqual(sorted(d["candidates"]), sorted([X, Y]))

    def test_no_evidence_unidentified(self):
        d = self.decide([])
        self.assertEqual((d["status"], d["path"], d["reason"]), ("unidentified", None, "no-evidence"))

    def test_main_is_not_a_fallback_candidate(self):
        """主树不在候选里：没证据就未识别，不能拿 main 顶上。"""
        self.assertEqual(self.decide([])["candidates"], [])

    def test_missing_tree_is_dropped(self):
        d = self.decide([{"repo": REPO, "worktree": "/repo/.claude/worktrees/gone", "branch": "feat/g"}])
        self.assertEqual(d["status"], "unidentified")

    def test_branch_mismatch_is_dropped(self):
        self.assertEqual(self.decide([{"repo": REPO, "worktree": X, "branch": "feat/other"}])["status"],
                         "unidentified")

    def test_cross_repo_is_dropped(self):
        self.assertEqual(self.decide([{"repo": "/other/repo", "worktree": X, "branch": "feat/x"}])["status"],
                         "unidentified")

    def test_relative_path_is_dropped(self):
        self.assertEqual(self.decide([{"repo": REPO, "worktree": ".claude/worktrees/x"}])["status"],
                         "unidentified")


class PendingIndexTest(unittest.TestCase):
    """可信 peer 还没索引完：只能算"索引中"，不能先认一棵，也不能说成最终无证据。"""

    def run_scope(self, cached):
        pane = _pane("w:me", "s-me", "claude")
        with mock.patch.object(scope, "peers",
                               lambda p, panes=None: [(p["pane"], "s-me", "/t/me.jsonl"),
                                                      ("w:c1", "s-c1", "/t/c1.jsonl"),
                                                      ("w:c2", "s-c2", "/t/c2.jsonl")]), \
             mock.patch.object(index, "cached", side_effect=cached):
            return scope.task_scope(pane, INFO, [])

    def test_one_candidate_plus_pending_peer_is_indexing_not_recognized(self):
        """已拿到 1 棵树、另一个可信 peer 还在索引：不能先 recognized 等它。"""
        def cached(path):
            if path == "/t/c1.jsonl":
                return [{"repo": REPO, "worktree": X, "branch": "feat/x"}]
            if path == "/t/c2.jsonl":
                return None
            return []
        out = self.run_scope(cached)
        self.assertEqual((out["status"], out["path"], out["reason"]), ("unidentified", None, "indexing"))
        self.assertEqual(out["candidates"], [X])     # 已知候选保留，收齐后再裁决

    def test_settled_no_evidence_is_final(self):
        self.assertEqual(self.run_scope(lambda p: [])["reason"], "no-evidence")


class LedgerTest(unittest.TestCase):
    """账本没有 worktree/branch 字段：不读、不造、不留恒空的预留接口。"""

    def test_ledger_has_no_binding_fields(self):
        import json
        found = [root / ".local" / "tasks.json" for root in Path(ROOT).parents
                 if (root / ".local" / "tasks.json").exists()]
        if not found:
            self.skipTest("本机无台账（worktree 不带 .local，主树才有）")
        ledger = found[0]
        rows = json.loads(ledger.read_text(encoding="utf-8"))
        rows = rows.get("tasks") if isinstance(rows, dict) else rows
        fields = set()
        for task in rows or []:
            fields |= set(task)
        self.assertFalse({"worktree", "branch"} & fields, "账本一有绑定字段就该重新接线，不能默默不读")

    def test_task_scope_does_not_read_ledger(self):
        tmp = tempfile.TemporaryDirectory()
        self.enterContext(tmp)
        (Path(tmp.name) / ".local").mkdir()
        (Path(tmp.name) / ".local" / "tasks.json").write_text(
            '[{"id":14,"pane":"me","worktree":"%s","branch":"feat/x","repo":"%s"}]' % (X, REPO),
            encoding="utf-8")
        pane = {"id": "me", "sid": "s-me", "agent": "codex"}
        with mock.patch.object(index, "cached", lambda p: []):
            out = scope.task_scope(pane, INFO, [])
        self.assertEqual(out["status"], "unidentified")
        self.assertFalse(hasattr(scope, "_bound"), "不该保留恒为空的账本绑定接口")


class ParentingTest(unittest.TestCase):
    """真实 parent/child 绑定：离线但历史可核 -> 认；撤销/复用/矛盾 -> 拒。"""

    ME, CHILD = "w:p1", "w:p2"

    def run_peers(self, live, record, runtime="claude"):
        tmp = tempfile.TemporaryDirectory()
        self.enterContext(tmp)
        me = _pane(self.ME, "s-me", runtime)
        with mock.patch.object(peers_of, "_db_path", return_value=str(Path(tmp.name) / "x.db")), \
             mock.patch("tower_plugins.messages.pane_parent.load", return_value={record["child_pane"]: record}), \
             mock.patch("tower_app.features.web.core.mirror_transcript.transcript_path",
                        lambda p: "/t/%s.jsonl" % p["sid"] if p.get("sid") else None):
            rows = [_pane(row[0], row[1], row[2] if len(row) > 2 else runtime) for row in live]
            return peers_of.peers(me, rows)

    def record(self, child_sid="s-child", revoked=""):
        return _record(_pane(self.CHILD, child_sid), _pane(self.ME, "s-me", "claude"), revoked)

    def test_closed_child_with_intact_history_still_counts(self):
        """执行者干完就关 pane 是常规收尾：历史 SID/锚点可核 -> 归属不能因此丢。"""
        peers = self.run_peers([(self.ME, "s-me")], self.record())   # 只留父：子早已关闭
        self.assertEqual([p[0] for p in peers], [self.ME, self.CHILD])
        self.assertEqual(peers[1][2], "/t/s-child.jsonl")

    def test_revoked_registration_is_rejected(self):
        self.assertEqual([p[0] for p in self.run_peers([(self.ME, "s-me")], self.record(revoked="已撤销"))],
                         [self.ME])

    def test_reused_pane_with_a_different_sid_is_rejected(self):
        live = [(self.ME, "s-me"), (self.CHILD, "s-somebody-else")]
        self.assertEqual([p[0] for p in self.run_peers(live, self.record())], [self.ME])

    def test_missing_child_sid_is_rejected(self):
        self.assertEqual([p[0] for p in self.run_peers([(self.ME, "s-me")], self.record(child_sid=None))],
                         [self.ME])

    def test_other_panes_children_are_not_mine(self):
        rec = _record(_pane(self.CHILD, "s-child"), _pane("w:p9", "s-boss", "claude"))
        self.assertEqual([p[0] for p in self.run_peers([(self.ME, "s-me")], rec)], [self.ME])

    def test_parent_anchor_mismatch_with_live_session_is_rejected(self):
        """本会话自己被换过（同一 pane 号换了 SID）：旧登记不再属于我。"""
        self.assertEqual([p[0] for p in self.run_peers([(self.ME, "s-new-me")], self.record())], [self.ME])

    def test_missing_anchor_is_rejected(self):
        rec = self.record()
        rec["child_anchor"] = "{}"
        self.assertEqual([p[0] for p in self.run_peers([(self.ME, "s-me")], rec)], [self.ME])

    def test_task_scope_uses_offline_child_evidence(self):
        """端到端：登记 + 成功创建记录 -> 叶子已离线也识别出唯一候选（不是 current cwd）。"""
        tmp = tempfile.TemporaryDirectory()
        self.enterContext(tmp)
        transcript = Path(tmp.name) / "child.jsonl"
        transcript.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
        scope.reset_cache() if hasattr(scope, "reset_cache") else index.reset_cache()
        record = self.record()
        info = {"repo": REPO, "trees": [
            {"path": REPO, "branch": "main", "main": True},
            {"path": REALTREE, "branch": "eval-merge-main-pstar", "main": False}]}
        with mock.patch.object(peers_of, "_db_path", return_value=str(Path(tmp.name) / "x.db")), \
             mock.patch("tower_plugins.messages.pane_parent.load", return_value={record["child_pane"]: record}), \
             mock.patch("tower_app.features.web.core.mirror_transcript.transcript_path", lambda p: str(transcript)):
            index.events_of(str(transcript))
            out = scope.task_scope(_pane(self.ME, "s-me", "claude"), info,
                                   [_pane(self.ME, "s-me", "claude")])
        self.assertEqual(out["status"], "recognized")
        self.assertEqual(out["path"], REALTREE)
        self.assertEqual(out["branch"], "eval-merge-main-pstar")
