"""旧场景回放：截图当时父会话的 cwd 仍是 main，会话从未自己走进那棵 worktree。

现在 pGH 的 cwd 已经进了 wt，`source=cwd` 证明不了当时的修复效果，所以这里把父会话
的 cwd 固定回截图时的 main，其余全部用真实样本：真实父子登记（w3M:pGJ→w3M:pGH）、
真实成功创建记录（Codex rollout 里 call_cab6b2fe… 的 `git worktree add`）、真实
`git worktree list`，然后走**完整 resolve 链**到变更接口，断言任务归属层给出
recognized + eval-merge-main-pstar。

注意：这只是回放旧场景，不表示 pGH 现在仍在 main。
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

import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_git_task_scope as scope
import tower_plugins.git_changes.mirror_git_task_scope_index as index
import tower_plugins.git_changes.mirror_git_task_scope_peers as peers_of
import tower_plugins.git_changes.mirror_git_worktree as wt

REPO = "/home/fake/Projects/Acmeco/demo-docs-tools"
TREE = REPO + "/.claude/worktrees/herdr-pstar-eval3"
BRANCH = "eval-merge-main-pstar"
FIXTURE = ROOT / "tests/fixtures/git_task_scope_codex_exec.jsonl"
PARENT = {"id": "w3M:pGH", "pane": "w3M:pGH", "sid": "00000000-0000-4000-8000-000000000101",
          "agent": "claude", "runtime": "claude", "terminal_id": "term_66023468035d02e1",
          "workspace_id": "w3M", "tab_id": "w3M:t7V"}
CHILD_SID = "00000000-0000-7000-8000-000000000102"


def _anchor(pane):
    return {k: pane.get(k) for k in ("pane", "terminal_id", "runtime", "workspace_id", "tab_id", "session_id")}


def _record():
    child = {"pane": "w3M:pGJ", "terminal_id": "term_66023496e60ec2e2", "runtime": "codex",
             "workspace_id": "w3M", "tab_id": "w3M:t7V", "session_id": CHILD_SID}
    return {"w3M:pGJ": {"child_pane": "w3M:pGJ", "child_anchor": json.dumps(child),
                        "parent_anchor": json.dumps({**_anchor(PARENT), "session_id": PARENT["sid"]}),
                        "updated_at": "2026-11-13T07:50:00Z", "invalid_reason": ""}}


class ReplayOldScenarioTest(unittest.TestCase):
    """父 cwd 回放成 main -> 只能靠任务归属；且必须是 task/recognized，不能是 cwd。"""

    def setUp(self):
        self.enterContext(mock.patch.object(res.os.path, "isdir", return_value=True))
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(self.tmp.name) / "p.json")}))
        self.enterContext(mock.patch.object(index, "COLD_CAP", 8 * 1024 * 1024))
        # 父会话自己的转录：只有 cwd=main，没有任何创建记录 -> 证据只能来自子会话
        self.parent_log = Path(self.tmp.name) / "parent.jsonl"
        self.parent_log.write_text(json.dumps({"type": "turn_context", "payload": {"cwd": REPO}}) + "\n",
                                   encoding="utf-8")
        # 子会话：真实 rollout 片段（exec + 成功 output + item_completed）
        self.child_log = Path(self.tmp.name) / "child.jsonl"
        self.child_log.write_text(FIXTURE.read_text(encoding="utf-8").replace("/repo", REPO),
                                  encoding="utf-8")
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: {
            "repo": os.path.realpath(REPO),
            "trees": [{"path": os.path.realpath(REPO), "branch": "main", "main": True},
                      {"path": os.path.realpath(TREE), "branch": BRANCH, "main": False}]}))
        self.enterContext(mock.patch.object(wt, "options", lambda cwd, info=None: [
            {"path": os.path.realpath(REPO), "branch": "main", "main": True},
            {"path": os.path.realpath(TREE), "branch": BRANCH, "main": False}]))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda pane: str(self.parent_log)))
        self.enterContext(mock.patch.object(peers_of, "_db_path", return_value=str(Path(self.tmp.name) / "m.db")))
        self.enterContext(mock.patch.object(res.mirror_git, "evidence",
                                            side_effect=lambda p: (REPO, [], [])))
        self.enterContext(mock.patch("tower_plugins.messages.pane_parent.load", return_value=_record()))
        self.enterContext(mock.patch("tower_app.features.web.core.mirror_transcript.transcript_path",
                                     lambda p: str(self.child_log) if p.get("sid") == CHILD_SID else None))
        index.reset_cache()

    def scope(self):
        return scope.task_scope(PARENT, wt.listed(REPO), [PARENT])

    def test_scope_layer_recognizes_from_task_record(self):
        index.events_of(str(self.child_log))         # 等真实日志片段索引完
        out = self.scope()
        self.assertEqual(out["status"], "recognized")
        self.assertEqual(out["path"], os.path.realpath(TREE))
        self.assertEqual(out["branch"], BRANCH)

    def test_full_resolve_marks_task_not_cwd(self):
        """旧截图场景走完整解析链：来源必须是 scope，且 status=recognized。"""
        index.events_of(str(self.child_log))
        r = res.resolve(PARENT, None, [PARENT])
        self.assertEqual(r["source"], "scope")
        self.assertEqual(r["status"], "recognized")
        self.assertEqual(r["reason"], "task")
        self.assertEqual(r["cwd"], os.path.realpath(TREE))
        self.assertEqual(r["branch"], BRANCH)
        self.assertIs(r["main"], False)

    def test_cwd_layer_alone_would_stay_on_main(self):
        """拿掉任务记录后，同一个父会话在主树正常识别，不宣称任务归属。"""
        self.enterContext(mock.patch("tower_plugins.messages.pane_parent.load", return_value={}))
        index.reset_cache()
        r = res.resolve(PARENT, None, [PARENT])
        self.assertEqual(r["cwd"], os.path.realpath(REPO))
        self.assertEqual((r["status"], r["reason"]), ("recognized", "main"))

    def test_changes_api_block_carries_same_scope(self):
        """变更接口拿到的是同一个 resolve 结果（三态与候选同源）。"""
        index.events_of(str(self.child_log))
        block = res.block(PARENT, None, [PARENT])
        self.assertEqual(block["cwd"], os.path.realpath(TREE))
        wt_block = block["worktree"]
        self.assertEqual((wt_block["source"], wt_block["status"], wt_block["reason"]),
                         ("scope", "recognized", "task"))
        self.assertEqual(wt_block["branch"], BRANCH)
        self.assertEqual(wt_block["candidates"], [os.path.realpath(TREE)])


class MultiCandidateTest(unittest.TestCase):
    """当前 F 的 main + 两个真实执行者 worktree：多候选必须全列、且不自动挑一棵。"""

    def setUp(self):
        self.enterContext(mock.patch.object(res.os.path, "isdir", return_value=True))
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(self.tmp.name) / "p.json")}))
        self.repo = str(Path(self.tmp.name) / "repo")
        self.logs = {}
        for name in ("a", "b"):
            tree = f"{self.repo}/.claude/worktrees/{name}"
            path = Path(self.tmp.name) / f"{name}.jsonl"
            # 真实 rollout 片段（同一形状），只换树/分支名
            text = (FIXTURE.read_text(encoding="utf-8")
                    .replace("/repo", self.repo)
                    .replace("herdr-pstar-eval3", name)
                    .replace("eval-merge-main-pstar", f"feat/{name}"))
            path.write_text(text, encoding="utf-8")
            self.logs[f"w:p{name}"] = (path, f"s-{name}", tree)
        self.me = {"id": "w:me", "pane": "w:me", "sid": "s-me", "agent": "claude", "runtime": "claude",
                   "terminal_id": "t-me", "workspace_id": "w", "tab_id": "w:t1"}
        self.records = {pid: {"child_pane": pid,
                              "child_anchor": json.dumps({"pane": pid, "terminal_id": f"t-{pid}",
                                                          "runtime": "codex", "workspace_id": "w",
                                                          "tab_id": "w:t1", "session_id": sid}),
                              "parent_anchor": json.dumps({"pane": "w:me", "terminal_id": "t-me",
                                                           "runtime": "claude", "workspace_id": "w",
                                                           "tab_id": "w:t1", "session_id": "s-me"}),
                              "updated_at": "t", "invalid_reason": ""}
                        for pid, (_, sid, _) in self.logs.items()}
        trees = [{"path": os.path.realpath(self.repo), "branch": "main", "main": True}]
        trees += [{"path": os.path.realpath(t), "branch": f"feat/{n}", "main": False}
                  for n, (_, _, t) in zip(("a", "b"), self.logs.values())]
        self.info = {"repo": os.path.realpath(self.repo), "trees": trees}
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: self.info))
        self.enterContext(mock.patch.object(wt, "options", lambda cwd, info=None: self.info["trees"]))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda pane: str(Path(self.tmp.name) / "me.jsonl")))
        self.enterContext(mock.patch.object(peers_of, "_db_path", return_value=str(Path(self.tmp.name) / "m.db")))
        self.enterContext(mock.patch.object(res.mirror_git, "evidence", side_effect=lambda p: (self.repo, [], [])))
        self.enterContext(mock.patch("tower_plugins.messages.pane_parent.load", return_value=self.records))
        self.enterContext(mock.patch("tower_app.features.web.core.mirror_transcript.transcript_path",
                                     lambda p: str(next(v[0] for v in self.logs.values() if v[1] == p.get("sid")))
                                     if any(v[1] == p.get("sid") for v in self.logs.values()) else None))
        index.reset_cache()

    def test_two_real_worktrees_are_ambiguous_not_picked(self):
        for path, _, _ in self.logs.values():
            index.events_of(str(path))
        r = res.resolve(self.me, None, [self.me])
        want = sorted(os.path.realpath(t) for _, _, t in self.logs.values())
        self.assertEqual(r["status"], "ambiguous")
        self.assertEqual(sorted(r["candidates"]), want)
        self.assertEqual(r["source"], "unidentified")      # 不挑一棵，也不冒充 cwd
        self.assertEqual(r["cwd"], os.path.realpath(self.repo))
        self.assertNotEqual(r["source"], "auto")           # 自动推断不许替我们挑

    def test_block_lists_the_same_two_candidates(self):
        for path, _, _ in self.logs.values():
            index.events_of(str(path))
        wt_block = res.block(self.me, None, [self.me])["worktree"]
        self.assertEqual(wt_block["status"], "ambiguous")
        self.assertEqual(len(wt_block["candidates"]), 2)
        self.assertEqual(wt_block["selected"], os.path.realpath(self.repo))


if __name__ == "__main__":
    unittest.main()
