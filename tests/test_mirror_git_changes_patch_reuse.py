"""单文件 patch 复用快照：命中快照时不再整套重跑 status，git_calls 从 17 降到 ≤2，409 语义不变。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_plugins.git_changes import mirror_git_changes as gc

import tower_plugins.git_changes.mirror_git_snapshot as snap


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

    def stage(self, *names):
        sh(self.path, "add", "--", *names)


class PatchReuseTest(unittest.TestCase):
    def setUp(self):
        snap.clear()
        snap.close_all()
        self.addCleanup(snap.close_all)
        self.addCleanup(snap.clear)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="git-reuse-")))
        self.repo = Repo(self.root / "repo")
        self.repo.write("a.txt", "one\n")
        self.repo.commit("init")
        self.repo.write("a.txt", "one\ntwo\n")

    def count_calls(self, fn):
        n = [0]
        real_run, real_popen = subprocess.run, subprocess.Popen

        def run(*a, **k):
            n[0] += 1
            return real_run(*a, **k)

        def popen(*a, **k):
            n[0] += 1
            return real_popen(*a, **k)

        with mock.patch.object(subprocess, "run", side_effect=run), \
             mock.patch.object(subprocess, "Popen", side_effect=popen):
            out = fn()
        return n[0], out

    def test_patch_with_snapshot_runs_at_most_two_git_calls(self):
        listed, _ = snap.get(str(self.repo.path), gc.list_changes)
        snap_cached = snap.peek(str(self.repo.path))
        self.assertEqual(snap_cached["sig"], listed["sig"])
        calls, patch = self.count_calls(
            lambda: gc.file_patch(str(self.repo.path), "unstaged", "a.txt", listed["sig"], listed=snap_cached))
        self.assertLessEqual(calls, 2)
        self.assertIn("two", "\n".join(x[1] for h in patch["hunks"] for x in h["lines"] if x[0] == "+"))

    def test_without_snapshot_still_works_at_old_cost(self):
        calls, patch = self.count_calls(
            lambda: gc.file_patch(str(self.repo.path), "unstaged", "a.txt", None))
        self.assertGreater(calls, 2)
        self.assertIn("hunks", patch)

    def test_stale_sig_still_409(self):
        listed, _ = snap.get(str(self.repo.path), gc.list_changes)
        out = gc.file_patch(str(self.repo.path), "unstaged", "a.txt", "old-sig", listed=listed,
                            refresh=lambda root, build: (listed, {}))
        self.assertEqual(out["status"], 409)

    def test_sig_change_with_refresh_retries_once_and_succeeds(self):
        listed, _ = snap.get(str(self.repo.path), gc.list_changes)
        self.repo.write("a.txt", "one\ntwo\nthree\n")
        snap.clear()  # 模拟 TTL 内指纹未变但文件内容变了的场景由 sig 兜住；这里强制重建拿新 sig
        fresh, _ = snap.get(str(self.repo.path), gc.list_changes)
        self.assertNotEqual(listed["sig"], fresh["sig"])
        out = gc.file_patch(str(self.repo.path), "unstaged", "a.txt", fresh["sig"], listed=listed,
                            refresh=lambda root, build: (fresh, {}))
        self.assertNotIn("status", out)
        self.assertIn("three", "\n".join(x[1] for h in out["hunks"] for x in h["lines"] if x[0] == "+"))

    def test_untracked_patch_reuses_snapshot(self):
        self.repo.write("brand new.txt", "hello\n")
        listed, _ = snap.get(str(self.repo.path), gc.list_changes)
        calls, patch = self.count_calls(
            lambda: gc.file_patch(str(self.repo.path), "untracked", "brand new.txt", listed["sig"], listed=listed))
        self.assertEqual(calls, 0)
        self.assertEqual([x[1] for h in patch["hunks"] for x in h["lines"]], ["hello"])


if __name__ == "__main__":
    unittest.main()
