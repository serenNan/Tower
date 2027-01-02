"""bin/sync.py 单元测试：全 mock / 临时 git 仓，验证单仓与嵌套私有仓的查看、提交和推送守门。"""
import importlib.util
import io
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SYNC_PATH = Path(__file__).resolve().parents[1] / "bin" / "sync.py"
SPEC = importlib.util.spec_from_file_location("tower_bin_sync", SYNC_PATH)
sync = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sync)


def _git(cwd, *args):
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        env={"PATH": "/opt/homebrew/bin:/usr/bin:/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"},
    ).stdout


def _init_pair(base, name):
    bare = base / f"{name}.git"
    work = base / name
    _git(base, "init", "--bare", str(bare))
    _git(base, "clone", str(bare), str(work))
    (work / "README.md").write_text("init\n", encoding="utf-8")
    _git(work, "add", "README.md")
    _git(work, "commit", "-m", "init")
    _git(work, "push", "-u", "origin", "HEAD")
    return work, bare


class SyncCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.top = Path(self.tmp.name)
        self.main_repo, self.main_bare = _init_pair(self.top, "main")
        (self.main_repo / ".local").mkdir()
        self.priv_bare = self.top / "priv.git"
        _git(self.top, "init", "--bare", str(self.priv_bare))
        self.priv_repo = self.main_repo / ".local" / "private"
        _git(self.top, "clone", str(self.priv_bare), str(self.priv_repo))
        (self.priv_repo / "p.txt").write_text("p0\n", encoding="utf-8")
        _git(self.priv_repo, "add", "p.txt")
        _git(self.priv_repo, "commit", "-m", "p0")
        _git(self.priv_repo, "push", "-u", "origin", "HEAD")

    def tearDown(self):
        self.tmp.cleanup()

    def _call(self, *args, root=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = sync.main(list(args), root=root or self.main_repo)
        return rc, out.getvalue(), err.getvalue()

    def test_commit_only_staged_and_push_private_only_by_default(self):
        (self.main_repo / "a.txt").write_text("a\n", encoding="utf-8")
        (self.main_repo / "unstaged.txt").write_text("keep\n", encoding="utf-8")
        _git(self.main_repo, "add", "a.txt")
        (self.priv_repo / "p.txt").write_text("p1\n", encoding="utf-8")
        _git(self.priv_repo, "add", "p.txt")

        rc, out, _ = self._call("commit", "-m", "sync both")
        self.assertEqual(rc, 0)
        self.assertIn("主仓 已提交", out)
        self.assertIn("私有仓 已提交", out)
        self.assertIn("unstaged.txt", _git(self.main_repo, "status", "--short"))

        seen_gitleaks = []
        fake_ok = subprocess.CompletedProcess([], 0, "", "")
        real_run = sync._run

        def wrapped(cmd, cwd):
            if cmd[0] == "gitleaks":
                seen_gitleaks.append(cmd)
                return fake_ok
            return real_run(cmd, cwd)

        with mock.patch.object(sync.shutil, "which", return_value="/usr/bin/gitleaks"), \
             mock.patch.object(sync, "_run", side_effect=wrapped):
            rc, out, _ = self._call("push")
        self.assertEqual(rc, 0)
        self.assertIn("私有仓已推送 1 笔提交", out)
        self.assertIn("默认不自动推公开仓", out)
        self.assertTrue(any("-m --full-history" in " ".join(c) for c in seen_gitleaks))
        self.assertEqual(sync._ahead(self.priv_repo), ([], None))
        self.assertEqual(len(sync._ahead(self.main_repo)[0]), 1)

        rc, out, _ = self._call("push", "--public")
        self.assertEqual(rc, 0)
        self.assertIn("主仓已推送 1 笔提交", out)
        self.assertEqual(sync._ahead(self.main_repo), ([], None))

    def test_push_aborts_when_gitleaks_fails(self):
        (self.priv_repo / "p.txt").write_text("p2\n", encoding="utf-8")
        _git(self.priv_repo, "add", "p.txt")
        _git(self.priv_repo, "commit", "-m", "p2")

        fake_fail = subprocess.CompletedProcess([], 1, "", "leak")
        real_run = sync._run
        with mock.patch.object(sync.shutil, "which", return_value="/usr/bin/gitleaks"), \
             mock.patch.object(sync, "_run", side_effect=lambda cmd, cwd: fake_fail if cmd[0] == "gitleaks" else real_run(cmd, cwd)):
            rc, _, err = self._call("push")
        self.assertEqual(rc, 1)
        self.assertIn("gitleaks 未通过", err)
        self.assertEqual(len(sync._ahead(self.priv_repo)[0]), 1)

    def test_missing_upstream_fails_instead_of_faking_clean(self):
        orphan = self.top / "orphan"
        orphan.mkdir()
        _git(orphan, "init", "-b", "main")
        (orphan / "x.txt").write_text("x\n", encoding="utf-8")
        _git(orphan, "add", "x.txt")
        _git(orphan, "commit", "-m", "local only")

        rc_s, out_s, _ = self._call("status", root=orphan)
        self.assertNotEqual(rc_s, 0)
        self.assertIn("未设置上游", out_s)

        rc_p, _, err_p = self._call("push", "--public", root=orphan)
        self.assertNotEqual(rc_p, 0)
        self.assertIn("未设置上游", err_p)

    def test_works_without_private_repo(self):
        solo, _ = _init_pair(self.top, "solo")
        rc, out, _ = self._call("status", root=solo)
        self.assertEqual(rc, 0)
        self.assertIn("主仓", out)
        self.assertNotIn("私有仓", out)
