"""性能行为：同一稳定请求不重复规范化树路径，worktree 列表刷新后选项跟着变，pick store 外部写入能被看见。

都是行为断言（不是计时），保证优化不是靠拉长 TTL 掩盖：
- `realpath` 调用次数在「树数量大」时不随树数量线性膨胀到每请求数百次；
- `listed()` 缓存刷新后，`options()` 给出的是新树；
- 删除 / symlink 边界不被缓存糊住；
- pick store 外部（别的进程）改了文件，下一次 `get()` 立刻看见。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "central-hub" / "scripts"))

import tower_plugins.git_changes.mirror_git_pick as pick
import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_git_worktree as wt

MAIN = "/repo"
TREES = [{"path": MAIN, "branch": "main", "main": True}] + [
    {"path": f"/repo/.claude/worktrees/w{i}", "branch": f"feat/{i}", "main": False} for i in range(30)]
INFO = {"repo": MAIN, "trees": TREES}
PANE = {"id": "w3J:p1", "sid": "sid-1", "agent": "claude"}


def _count_realpath(fn):
    calls = []
    real = os.path.realpath

    def counting(p, *a, **k):
        calls.append(p)
        return real(p, *a, **k)

    with mock.patch.object(os.path, "realpath", counting):
        out = fn()
    return out, calls


class ResolveCostTest(unittest.TestCase):
    """同一份稳定输入的重复解析，不应每次把全部树重新 realpath 一遍。"""

    def setUp(self):
        self.enterContext(mock.patch.object(res.os.path, "isdir", return_value=True))
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(Path(self.tmp.name) / "p.json")}))
        self.enterContext(mock.patch.object(res, "transcript_path", lambda p: "/t.jsonl"))
        self.enterContext(mock.patch.object(res.mirror_git, "evidence", lambda p: (MAIN, [], [])))
        # 生产里 listed() 缓存的就是规整视图（normalize 只在刷新时做一次），替身照此模拟
        view = wt.normalize(INFO)
        self.enterContext(mock.patch.object(wt, "listed", lambda cwd, fresh=False: view))

    def test_repeat_resolve_does_not_renormalize_every_tree(self):
        """第二次解析：树路径规范化结果应复用，realpath 次数不再随树数量增长。"""
        res.resolve(PANE)  # 第一次：允许一次性规范化
        _, calls = _count_realpath(lambda: [res.resolve(PANE) for _ in range(5)])
        self.assertLess(len(calls), 20, f"5 次解析共 {len(calls)} 次 realpath（{len(TREES)} 棵树）")

    def test_repeat_resolve_returns_same_answer(self):
        first = res.resolve(PANE)
        again = [res.resolve(PANE) for _ in range(3)]
        for r in again:
            self.assertEqual(r["cwd"], first["cwd"])
            self.assertEqual(r["options"], first["options"])
            self.assertEqual((r["source"], r["branch"]), (first["source"], first["branch"]))

    def test_explicit_wt_and_cwd_each_normalized_once_per_call(self):
        """单次解析里，cwd 与手选输入各不超过一次 realpath。"""
        self.enterContext(mock.patch.object(res.mirror_git_pick, "get", lambda sid: TREES[3]["path"]))
        _, calls = _count_realpath(lambda: res.resolve(PANE, TREES[3]["path"]))
        self.assertLessEqual(len([c for c in calls if c == TREES[3]["path"]]), 1, calls)


class ListedRefreshTest(unittest.TestCase):
    """列表刷新后选项必须跟着变；删除的树不得因缓存继续存在。"""

    def setUp(self):
        self.raw = None
        self.run = mock.Mock(side_effect=lambda *a, **k: mock.Mock(returncode=0, stdout=self.raw.encode(), stderr=b""))
        self.enterContext(mock.patch.object(wt.subprocess, "run", self.run))
        self.enterContext(mock.patch.dict(wt._LISTED))

    @staticmethod
    def _raw(*paths):
        return "".join(f"worktree {p}\0HEAD a\0branch refs/heads/b{i}\0\0" for i, p in enumerate(paths))

    def test_fresh_refresh_updates_options(self):
        self.raw = self._raw(MAIN, "/repo/.claude/worktrees/a")
        wt.listed(MAIN, fresh=True)
        self.assertEqual([o["label"] for o in wt.options(MAIN)], ["repo", "a"])
        self.raw = self._raw(MAIN, "/repo/.claude/worktrees/a", "/repo/.claude/worktrees/b")
        wt.listed(MAIN, fresh=True)
        self.assertEqual([o["label"] for o in wt.options(MAIN)], ["repo", "a", "b"])

    def test_refresh_after_deletion_drops_tree(self):
        self.raw = self._raw(MAIN, "/repo/.claude/worktrees/a")
        wt.listed(MAIN, fresh=True)
        self.raw = self._raw(MAIN)
        wt.listed(MAIN, fresh=True)
        self.assertEqual([o["label"] for o in wt.options(MAIN)], ["repo"])

    def test_options_do_not_issue_git_calls(self):
        self.raw = self._raw(MAIN, "/repo/.claude/worktrees/a")
        wt.listed(MAIN, fresh=True)
        self.run.reset_mock()
        for _ in range(5):
            wt.options(MAIN)
        self.assertEqual(self.run.call_count, 0)

    def test_symlinked_tree_stays_inside_ownership(self):
        """symlink 目录下仍按 realpath 归属到对应的树，不越界到无关路径。"""
        listed = {"repo": MAIN, "trees": [{"path": MAIN, "branch": "main", "main": True},
                                          {"path": "/repo/wt", "branch": "x", "main": False}]}
        self.assertEqual(wt.pick("/repo", ([("/repo/wt/sub/a.py", 1)], []), listed), os.path.realpath("/repo/wt"))
        self.assertIsNone(wt.pick("/repo", ([("/tmp/elsewhere/a.py", 1)], []), listed))


class PickStoreExternalTest(unittest.TestCase):
    """pick store 外部（别的进程）改了文件，下一次读必须看见；不靠拉长缓存掩盖。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.file = Path(self.tmp.name) / "pick.json"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(self.file)}))

    def test_sees_external_write(self):
        pick.set("s1", "/wt/a")
        self.assertEqual(pick.get("s1"), "/wt/a")
        self.file.write_text(json.dumps({"s1": "/wt/b"}), encoding="utf-8")
        self.assertEqual(pick.get("s1"), "/wt/b")

    def test_sees_external_delete(self):
        pick.set("s1", "/wt/a")
        self.assertEqual(pick.get("s1"), "/wt/a")
        self.file.unlink()
        self.assertEqual(pick.get("s1"), "")
        self.assertEqual(pick.load(), {})

    def test_sees_atomic_replace_with_same_size(self):
        pick.set("s1", "/wt/a")
        tmp = self.file.with_suffix(".other")
        tmp.write_text(json.dumps({"s1": "/wt/z"}), encoding="utf-8")
        os.replace(tmp, self.file)  # 同长度或不同长度都由 mtime_ns/size 兜住
        self.assertEqual(pick.get("s1"), "/wt/z")

    def test_sessions_stay_isolated_after_cache(self):
        pick.set("s1", "/wt/a")
        pick.get("s1")
        pick.set("s2", "/wt/b")
        self.assertEqual((pick.get("s1"), pick.get("s2")), ("/wt/a", "/wt/b"))

    def test_env_path_is_read_per_call(self):
        pick.get("s1")
        other = Path(self.tmp.name) / "other.json"
        other.write_text(json.dumps({"s1": "/wt/c"}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(other)}):
            self.assertEqual(pick.get("s1"), "/wt/c")
        self.assertEqual(pick.get("s1"), "")

    def test_load_count_is_bounded_per_request(self):
        """一次请求里不该反复重读同一个文件：连读用缓存，改文件后立刻失效。"""
        pick.set("s1", "/wt/a")
        calls = []
        real = Path.read_text

        def counting(self, *a, **k):
            calls.append(str(self))
            return real(self, *a, **k)

        with mock.patch.object(Path, "read_text", counting):
            for _ in range(5):
                pick.get("s1")
        self.assertLessEqual(len(calls), 1, f"5 次 get 读了 {len(calls)} 次文件")


class SharedCwdOnlyTest(unittest.TestCase):
    """`_shared()` 逐 peer 只比 cwd：不许为每个 peer 解析工具路径，目标 transcript 一轮只读一次。"""

    def setUp(self):
        from tower_plugins.git_changes import mirror_git as git

        self.git = git
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.addCleanup(git._PATHS.clear)
        self.addCleanup(git._TAILS.clear)
        self.paths = []

    def _write(self, name, cwd, with_tools=True):
        p = Path(self.tmp.name) / name
        rows = [{"type": "turn_context", "payload": {"cwd": cwd}}]
        if with_tools:
            rows.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "Write", "input": {"file_path": cwd + "/a.py"}}]}})
        p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        self.paths.append(p)
        return p

    def test_cwd_only_peers_do_not_extract_paths(self):
        """多 peer 共享判断只要 cwd：不能为每个 peer 都跑 paths()。"""
        peers = [self._write(f"p{i}.jsonl", f"/repo/w{i}") for i in range(6)]
        calls = []
        real = wt.paths

        def counting(lines):
            calls.append(1)
            return real(lines)

        with mock.patch.object(wt, "paths", counting):
            for p in peers:
                self.assertTrue(self.git._cwd(p))
        self.assertEqual(calls, [], "cwd-only 调用不该解析工具路径")

    def test_target_evidence_reuses_tail_read_once(self):
        """目标会话：_cwd 先读，evidence 必须复用同一次尾部，不重读。"""
        p = self._write("target.jsonl", "/repo/main")
        reads = []
        real = self.git._tail_lines

        def counting(path, tail):
            reads.append((str(path), tail))
            return real(path, tail)

        with mock.patch.object(self.git, "_tail_lines", counting):
            self.assertEqual(self.git._cwd(p), "/repo/main")
            cwd, strong, weak = self.git.evidence(p)
        self.assertEqual(cwd, "/repo/main")
        self.assertEqual(len(reads), 1, f"同一目标读了 {len(reads)} 次尾部")
        self.assertEqual([x[0] for x in strong], ["/repo/main/a.py"])

    def test_evidence_refreshes_after_transcript_changes(self):
        """transcript 变了必须重读并给出新结果，不能靠缓存糊住。"""
        p = self._write("t2.jsonl", "/repo/one")
        self.git.evidence(p)
        p.write_text("\n".join(json.dumps(r) for r in [
            {"type": "turn_context", "payload": {"cwd": "/repo/two"}}]) + "\n", encoding="utf-8")
        cwd = self.git.evidence(p)[0]
        self.assertEqual(cwd, "/repo/two")

    def test_raw_tail_cache_is_bounded(self):
        """原文缓存按字节有预算，超了要淘汰，不能无界堆 512KB/8MB 原文。"""
        old = self.git._TAILS_MAX
        self.addCleanup(setattr, self.git, "_TAILS_MAX", old)
        self.git._TAILS_MAX = 4096
        for i in range(12):
            p = self._write(f"b{i}.jsonl", f"/repo/b{i}")
            self.git._cwd(p)
        self.assertLessEqual(sum(v[3] for v in self.git._TAILS.values()), 4096)


if __name__ == "__main__":
    unittest.main()
