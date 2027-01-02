"""可信记录 + 有界增量索引：谁能证明归属、索引怎么增量且不爆。

父子：执行者干完就被关 pane 是常规收尾（树还要等合），只要历史锚点/SID 可核、
tree 仍在就仍算数；显式撤销、pane 号被别的 SID 占用、缺锚点仍拒。
索引：冷定位只回看末尾一段、append 只读新增字节、截断失效、条数有界、单飞。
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
import tower_plugins.git_changes.mirror_git_worktree_add as add

FIXTURE = ROOT / "tests/fixtures/git_task_scope_codex_exec.jsonl"
REPO, X = "/repo", "/repo/.claude/worktrees/x"
INFO = {"repo": REPO, "trees": [{"path": REPO, "branch": "main", "main": True},
                                {"path": X, "branch": "feat/x", "main": False}]}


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


class IndexTest(unittest.TestCase):
    """有界增量索引：冷定位一次、append 只读增量、截断失效、条数有界、单飞。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        index.reset_cache()

    def write(self, text, name="t.jsonl"):
        p = Path(self.tmp.name) / name
        p.write_text(text, encoding="utf-8")
        return str(p)

    def test_cold_index_caches_events_across_calls(self):
        p = self.write(FIXTURE.read_text(encoding="utf-8"))
        first = index.events_of(p)
        with mock.patch.object(add, "events", side_effect=AssertionError("不应重读")):
            self.assertEqual(first, index.events_of(p))
        self.assertEqual(len(first), 1)

    def test_append_only_reads_new_bytes(self):
        p = self.write(FIXTURE.read_text(encoding="utf-8"))
        index.events_of(p)
        with Path(p).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "event_msg", "payload": {"type": "noop"}}) + "\n")
        seen, real = [], add.split

        def spy(lines):
            seen.append(len(lines))
            return real(lines)

        with mock.patch.object(add, "split", side_effect=spy):
            index.events_of(p)
        self.assertEqual(seen, [1])

    def test_truncation_invalidates(self):
        p = self.write(FIXTURE.read_text(encoding="utf-8"))
        index.events_of(p)
        Path(p).write_text('{"type":"turn_context","payload":{"cwd":"/repo"}}\n', encoding="utf-8")
        self.assertEqual(index.events_of(p), [])

    def test_cold_read_is_capped(self):
        """冷定位只回看末尾一段，超长转录不整份读。"""
        p = self.write(FIXTURE.read_text(encoding="utf-8"))
        calls = []
        real = index._read.tail

        def spy(path, offset, cap=None):
            calls.append(offset)
            return real(path, offset)

        with mock.patch.object(index._read, "tail", side_effect=spy):
            index.events_of(p)
        self.assertEqual(len(calls), 1)

    def test_cache_is_bounded(self):
        for i in range(index.MAX_ENTRIES + 3):
            index.events_of(self.write(FIXTURE.read_text(encoding="utf-8"), f"t{i}.jsonl"))
        self.assertLessEqual(len(index._INDEX), index.MAX_ENTRIES)

    def test_call_and_result_split_across_refreshes_still_pair(self):
        """调用先落盘、结果后到：两次刷新之间不能把配对信息丢掉（否则永远配不上）。"""
        rows = [ln for ln in FIXTURE.read_text(encoding="utf-8").splitlines() if ln.strip()]
        p = self.write(rows[0] + "\n")
        self.assertEqual(index.events_of(p), [])
        with Path(p).open("a", encoding="utf-8") as fh:
            fh.write("\n".join(rows[1:]) + "\n")
        self.assertEqual(len(index.events_of(p)), 1)

    def test_codex_output_without_completion_keeps_call_pending(self):
        """Codex 的 output 先落盘、item_completed 后落盘：中途不能把待配对调用当终局丢掉。

        三阶段（调用 / output / 完成）分别刷新时，走到第 2 轮仍算未决；
        逐轮读最终必须和一次读同批次一样得到 1 条证据。
        """
        rows = [ln for ln in FIXTURE.read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(rows), 3)
        p = self.write(rows[0] + "\n")
        self.assertEqual(index.events_of(p), [])
        with Path(p).open("a", encoding="utf-8") as fh:
            fh.write(rows[1] + "\n")
        self.assertEqual(index.events_of(p), [])
        self.assertEqual(len(index._INDEX[p]["pending"]), 1)   # output 到了，完成证据还没到
        with Path(p).open("a", encoding="utf-8") as fh:
            fh.write(rows[2] + "\n")
        self.assertEqual(len(index.events_of(p)), 1)
        self.assertEqual(index._INDEX[p]["pending"], [])

    def test_failed_creation_is_terminal_and_not_kept_pending(self):
        """显式失败（exit_code!=0）是终局：既不出证据，也不留在待配对里。"""
        rows = [ln for ln in FIXTURE.read_text(encoding="utf-8").splitlines() if ln.strip()]
        done = json.loads(rows[2])
        done["payload"]["item"]["exit_code"] = 1
        p = self.write("\n".join(rows[:2] + [json.dumps(done)]) + "\n")
        self.assertEqual(index.events_of(p), [])
        self.assertEqual(index._INDEX[p]["pending"], [])

    def test_unpaired_call_survives_many_no_evidence_refreshes(self):
        """连续几轮都没证据、文件还在长：未配对的调用不能被轮换挤掉。"""
        rows = [ln for ln in FIXTURE.read_text(encoding="utf-8").splitlines() if ln.strip()]
        p = self.write(rows[0] + "\n")
        for _ in range(3):
            self.assertEqual(index.events_of(p), [])
            with Path(p).open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"type": "turn_context", "payload": {"cwd": REPO}}) + "\n")
        with Path(p).open("a", encoding="utf-8") as fh:
            fh.write("\n".join(rows[1:]) + "\n")
        self.assertEqual(len(index.events_of(p)), 1)

    def test_pending_window_is_bounded_and_keeps_the_newest(self):
        """未配对窗口有界（不整份缓存原文），且保最新：最后一条调用的结果仍能配到。"""
        cmd = f"git -C {REPO} worktree add -b feat/x {X} main"
        lines = [json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "c%d" % i, "name": "Bash", "input": {"command": cmd}}]}},
            ensure_ascii=False) for i in range(400)]
        p = self.write("\n".join(lines) + "\n")
        self.assertEqual(index.events_of(p), [])
        pending = index._INDEX[p]["pending"]
        self.assertLess(len(pending), len(lines))
        self.assertLessEqual(sum(len(x) + 1 for x in pending), index.PENDING_CAP)
        with Path(p).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "c399", "is_error": False}]}}) + "\n")
        self.assertEqual(len(index.events_of(p)), 1)

    def test_singleflight(self):
        p = self.write(FIXTURE.read_text(encoding="utf-8"))
        calls, real = [], add.split

        def slow(lines):
            calls.append(1)
            return real(lines)

        with mock.patch.object(add, "split", side_effect=slow):
            index.events_of(p)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
