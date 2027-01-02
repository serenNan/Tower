"""worktree 快照缓存：realpath 键、指纹失效、单飞、TTL 命中 0 子进程、taken_at 如实透传。"""
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_plugins.git_changes import mirror_git_changes as gc

import tower_plugins.git_changes.mirror_git_snapshot as snap
import tower_plugins.git_changes.mirror_git_sidecar as sidecar


def sh(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


class Repo:
    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        sh(self.path, "init", "-q", "-b", "main")
        sh(self.path, "config", "user.email", "t@example.com")
        sh(self.path, "config", "user.name", "T")
        sh(self.path, "config", "commit.gpgsign", "false")

    def write(self, name, text):
        p = self.path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def commit(self, msg="c"):
        sh(self.path, "add", "-A")
        sh(self.path, "commit", "-qm", msg)


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        snap.clear()
        snap.close_all()
        self.addCleanup(snap.close_all)
        self.addCleanup(snap.clear)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="git-snap-")))
        self.repo = Repo(self.root / "repo")
        self.repo.write("a.txt", "1\n")
        self.repo.commit("init")

    def test_ttl_hit_runs_no_git_process(self):
        snap.get(str(self.repo.path), gc.list_changes)
        calls = []
        real = subprocess.Popen

        def popen(*a, **k):
            calls.append(a)
            return real(*a, **k)

        with mock.patch.object(subprocess, "Popen", side_effect=popen):
            out, meta = snap.get(str(self.repo.path), gc.list_changes)
        self.assertTrue(meta["hit"])
        self.assertEqual(calls, [])
        self.assertEqual(out["branch"], "main")
        self.assertNotIn("unknown", out, "工作区不确定性不能污染有效快照")

    def test_same_pane_five_requests_stay_ok_with_fresh_cache(self):
        import json
        from tower_plugins.git_changes import mirror_git_changes_api as api

        from tests import gitpanes
        gitpanes.install(self, {'repeat-fresh': str(self.repo.path)}, trees=[str(self.repo.path)])
        with mock.patch.object(api, '_shared', return_value={'n': 1, 'panes': ['repeat']}):
            bodies = [json.loads(api.get('repeat-fresh', None, None)[1]) for _ in range(5)]
        self.assertEqual([b['state'] for b in bodies], ['ok'] * 5)
        self.assertTrue(all(not b['cache']['stale'] for b in bodies))
        self.assertTrue(bodies[1]['cache']['hit'])

    def test_working_file_change_refreshes_in_background(self):
        root = str(self.repo.path)
        first, _ = snap.get(root, gc.list_changes)
        self.repo.write('a.txt', 'new working copy\n')
        entered, release = threading.Event(), threading.Event()
        def build(root):
            entered.set()
            release.wait(2)
            return gc.list_changes(root)
        with snap._LOCK:
            snap._CACHE[str(self.repo.path.resolve())]['at'] -= 1.1
        try:
            started = time.monotonic()
            cached, meta = snap.get(root, build)
            self.assertLess(time.monotonic() - started, .2)
            self.assertEqual(cached['sig'], first['sig'])
            self.assertFalse(meta['stale'])
            self.assertTrue(entered.wait(.5), '不确定的工作文件状态须后台重算')
            started = time.monotonic()
            again, meta = snap.get(root, build)
            self.assertLess(time.monotonic() - started, .2)
            self.assertFalse(meta['stale'], '后台重算期间 TTL 内快照仍有效')
        finally:
            release.set()
        with snap._LOCK:
            event = snap._INFLIGHT.get(str(self.repo.path.resolve()))
        if event:
            self.assertTrue(event.wait(15))
        self.assertNotEqual(snap.peek(root)['sig'], first['sig'])
        self.assertEqual(snap.peek(root)['unstaged'][0]['path'], 'a.txt')

    def test_transient_nonblocking_pipe_race_keeps_healthy_sidecar(self):
        import os
        for operation in ('read', 'write'):
            side = snap.Sidecar(str(self.repo.path))
            self.addCleanup(side.close)
            real = getattr(os, operation)
            calls = [0]
            def flaky(*args):
                calls[0] += 1
                if calls[0] == 1:
                    raise BlockingIOError()
                return real(*args)
            with self.subTest(operation=operation), mock.patch.object(sidecar.os, operation, side_effect=flaky), \
                    mock.patch.object(sidecar, 'IO_TIMEOUT', 10):  # 这里只测重试，机器忙时别因 0.75 秒上限误报
                self.assertNotEqual(side.query(['HEAD'])['HEAD'][0], 'missing')
                self.assertTrue(side.alive())

    def test_fingerprint_change_invalidates_immediately(self):
        before, _ = snap.get(str(self.repo.path), gc.list_changes)
        self.repo.write("a.txt", "2\n")
        self.repo.commit("next")
        after, meta = snap.get(str(self.repo.path), gc.list_changes)
        self.assertFalse(meta["hit"])
        self.assertNotEqual(before["sig"], after["sig"])
        self.assertNotEqual(before["head"], after["head"])

    def test_staged_change_invalidates_via_index(self):
        snap.get(str(self.repo.path), gc.list_changes)
        self.repo.write("a.txt", "3\n")
        sh(self.repo.path, "add", "-A")  # 只动 index，不动 HEAD
        out, meta = snap.get(str(self.repo.path), gc.list_changes)
        self.assertFalse(meta["hit"])
        self.assertEqual([f["path"] for f in out["staged"]], ["a.txt"])

    def test_single_flight_same_worktree(self):
        started = threading.Event()
        release = threading.Event()
        calls = [0]

        def build(root):
            calls[0] += 1
            started.set()
            release.wait(5)
            return gc.list_changes(root)

        results = []
        threads = [threading.Thread(target=lambda: results.append(snap.get(str(self.repo.path), build)))
                   for _ in range(4)]
        for t in threads:
            t.start()
        self.assertTrue(started.wait(3))
        time.sleep(0.1)
        release.set()
        for t in threads:
            t.join(timeout=10)
        self.assertEqual(calls[0], 1)
        self.assertEqual(len(results), 4)

    def test_taken_at_is_from_build_and_preserved(self):
        out, _ = snap.get(str(self.repo.path), gc.list_changes)
        self.assertIsInstance(out.get("taken_at"), int)
        again, meta = snap.get(str(self.repo.path), gc.list_changes)
        self.assertEqual(out["taken_at"], again["taken_at"])
        self.assertTrue(meta["hit"])

    def test_realpath_key_shares_symlinked_cwd(self):
        alias = self.root / "alias"
        alias.symlink_to(self.repo.path, target_is_directory=True)
        snap.get(str(self.repo.path), gc.list_changes)
        _, meta = snap.get(str(alias), gc.list_changes)
        self.assertTrue(meta["hit"])

    def test_timed_out_sidecar_rebuilt_on_next_request(self):
        root = str(self.repo.path)
        before, _ = snap.get(root, gc.list_changes)
        state = snap._FACTORY[root]
        old = state['sidecar']
        # SIGSTOP 制造真实活着却不再响应的 cat-file，不干扰用户其它进程。
        import os
        import signal
        os.kill(old.p.pid, signal.SIGSTOP)
        with mock.patch.object(sidecar, 'IO_TIMEOUT', .1):
            stale, meta = snap.get(root, gc.list_changes)
        self.assertEqual(stale['sig'], before['sig'])
        self.assertTrue(meta['stale'])
        self.assertIsNotNone(old.p.poll())
        after, meta = snap.get(root, gc.list_changes)
        self.assertTrue(meta['hit'])
        self.assertTrue(state['sidecar'].alive())
        self.assertIsNot(state['sidecar'], old)

    def test_peek_does_not_run_git(self):
        snap.get(str(self.repo.path), gc.list_changes)
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("不该起进程")):
            self.assertIsNotNone(snap.peek(str(self.repo.path)))
        self.assertIsNone(snap.peek(str(self.root / "nope")))


if __name__ == "__main__":
    unittest.main()


class StaleListTest(unittest.TestCase):
    """切会话打开 Git 面板：超了 TTL 但提交/index 没变，非阻塞列表请求先回旧快照，不等一次 git status。"""
    setUp = SnapshotTest.setUp

    def test_nonblocking_past_ttl_returns_old_then_refreshes_in_background(self):
        root = str(self.repo.path)
        first, _ = snap.get(root, gc.list_changes)
        self.repo.write("b.txt", "new\n")
        gate, built = threading.Event(), []

        def slow(r):
            gate.wait(3)
            built.append(1)
            return gc.list_changes(r)

        base = time.monotonic()
        with mock.patch.object(snap.time, "monotonic", return_value=base + snap.TTL + 1):
            out, meta = snap.get(root, slow, blocking=False)
        self.assertIs(out, first)
        self.assertTrue(meta["hit"] and meta["stale"])
        self.assertEqual(built, [])                      # 没在请求线程里同步重算
        gate.set()
        for _ in range(100):
            if snap.peek(root) is not first:
                break
            time.sleep(0.03)
        self.assertIn("b.txt", str(snap.peek(root)))      # 后台已换上新快照

    def test_blocking_past_ttl_still_builds_synchronously(self):
        root = str(self.repo.path)
        first, _ = snap.get(root, gc.list_changes)
        base = time.monotonic()
        with mock.patch.object(snap.time, "monotonic", return_value=base + snap.TTL + 1):
            out, meta = snap.get(root, gc.list_changes)
        self.assertIsNot(out, first)
        self.assertFalse(meta["stale"])

    def test_nonblocking_beyond_stale_max_builds(self):
        root = str(self.repo.path)
        first, _ = snap.get(root, gc.list_changes)
        base = time.monotonic()
        with mock.patch.object(snap.time, "monotonic", return_value=base + snap.STALE_MAX + 1):
            out, meta = snap.get(root, gc.list_changes, blocking=False)
        self.assertIsNot(out, first)
        self.assertFalse(meta["stale"])
