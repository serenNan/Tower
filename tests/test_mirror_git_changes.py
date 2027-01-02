"""会话 worktree 的 Git 改动：分组、快照签名、单文件真实 patch 与边界。全部在 TEMP 受控仓库里跑。"""
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))



def run(repo, *args, env=None):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                          env={**os.environ, **(env or {})}).stdout


class Repo:
    """一个 TEMP 仓库，可加提交、暂存、写工作区。"""

    def __init__(self, path):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)
        run(self.path, "init", "-q", "-b", "main")
        run(self.path, "config", "user.email", "t@example.com")
        run(self.path, "config", "user.name", "T")
        run(self.path, "config", "commit.gpgsign", "false")

    def write(self, name, text, mode=None):
        p = self.path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        if mode:
            p.chmod(mode)
        return p

    def commit(self, msg="c"):
        run(self.path, "add", "-A")
        run(self.path, "commit", "-qm", msg)

    def stage(self, *names):
        run(self.path, "add", "--", *names)

    def rm_tracked(self, name):
        run(self.path, "rm", "-q", "--", name)


def _run_fake(runner, mode, cap):
    """临时 git 脚本构造真实慢/灌 stderr 子进程；返 (异常, pid 记录列表)，只清自己起的 PID。"""
    import os
    import stat
    import subprocess as sp
    import tempfile
    d = tempfile.mkdtemp(prefix="fakegit-")
    path = os.path.join(d, "git")
    # 不用系统 sleep（kill 后可能留孤儿）：python 自循环，信号立即退出
    body = ("#!/bin/sh\nexec python3 -c 'import time; time.sleep(30)'\n" if mode == "sleep" else
            "#!/bin/sh\ni=0\nwhile [ $i -lt 3000 ]; do printf '%0200d' $i >&2; i=$((i+1)); done\n"
            "exec python3 -c 'import time; time.sleep(30)'\n")
    with open(path, "w") as f:
        f.write(body)
    os.chmod(path, stat.S_IRWXU)
    old = os.environ.get("PATH", "")
    os.environ["PATH"] = d + os.pathsep + old
    proc = []
    real = sp.Popen

    def spawn(*a, **k):
        """记录本次真正起的子进程，供测试断言它已被 wait 回收。"""
        p = real(*a, **k)
        proc.append(p)
        return p

    err = None
    try:
        with mock.patch.object(runner.subprocess, "Popen", side_effect=spawn):
            runner._bounded_diff("/tmp", ["status"], cap)
    except Exception as e:
        err = e
    finally:
        os.environ["PATH"] = old
        for p in proc:  # 外层保护：只 kill 本次 Popen 对象，绝不按名字扫别人的进程
            if p.poll() is None:
                p.kill()
                p.wait()
        sp.run(["rm", "-rf", d])
    return err, proc


class GitChangesTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="git-chg-")))
        self.repo = Repo(self.root / "repo")
        from tower_plugins.git_changes import mirror_git_changes as gc

        self.gc = gc

    def base(self):
        r = self.repo
        r.write("a.txt", "one\ntwo\n")
        r.write("keep.txt", "k\n")
        r.commit("init")

    def test_groups_and_same_file_in_both(self):
        self.base()
        self.repo.write("a.txt", "one\ntwo\nthree\n")
        self.repo.stage("a.txt")
        self.repo.write("a.txt", "one\ntwo\nthree\nfour\n")
        out = self.gc.list_changes(str(self.repo.path))
        staged = [f["path"] for f in out["staged"]]
        unstaged = [f["path"] for f in out["unstaged"]]
        self.assertEqual(staged, ["a.txt"])
        self.assertEqual(unstaged, ["a.txt"])
        self.assertTrue(out["sig"])
        self.assertEqual(out["branch"], "main")

        s = self.gc.file_patch(str(self.repo.path), "staged", "a.txt", out["sig"])
        u = self.gc.file_patch(str(self.repo.path), "unstaged", "a.txt", out["sig"])
        stext = "\n".join(x[1] for h in s["hunks"] for x in h["lines"] if x[0] == "+")
        utext = "\n".join(x[1] for h in u["hunks"] for x in h["lines"] if x[0] == "+")
        self.assertIn("three", stext)
        self.assertNotIn("four", stext)
        self.assertIn("four", utext)

    def test_untracked_shows_content_and_clean_repo_empty(self):
        self.base()
        self.repo.write("new file 中文.txt", "hello\nworld\n")
        out = self.gc.list_changes(str(self.repo.path))
        self.assertEqual([f["path"] for f in out["untracked"]], ["new file 中文.txt"])
        d = self.gc.file_patch(str(self.repo.path), "untracked", "new file 中文.txt", out["sig"])
        self.assertTrue(d["isNew"])
        lines = [x[1] for h in d["hunks"] for x in h["lines"]]
        self.assertEqual(lines, ["hello", "world"])

        self.repo.commit("add")
        clean = self.gc.list_changes(str(self.repo.path))
        self.assertEqual((clean["staged"], clean["unstaged"], clean["untracked"]), ([], [], []))
        self.assertIsNone(clean["error"])

    def test_rename_and_delete(self):
        self.base()
        self.repo.path.joinpath("keep.txt").rename(self.repo.path / "moved.txt")
        self.repo.rm_tracked("a.txt")
        run(self.repo.path, "add", "-A")
        out = self.gc.list_changes(str(self.repo.path))
        shown = {f["path"]: f for f in out["staged"]}
        self.assertIn(shown["moved.txt"]["status"], ("R", "A"))
        self.assertNotIn("keep.txt", shown)
        self.assertEqual(shown["a.txt"]["status"], "D")
        d = self.gc.file_patch(str(self.repo.path), "staged", "a.txt", out["sig"])
        self.assertNotIn("hidden", d)
        self.assertTrue(any("one" in x[1] for h in d["hunks"] for x in h["lines"] if x[0] == "-"))

    def test_binary_detected_by_bytes_not_utf8_replace(self):
        self.base()
        (self.repo.path / "b.bin").write_bytes(b"\x00\x01\x02\xff\xfe")
        self.repo.stage("b.bin")
        out = self.gc.list_changes(str(self.repo.path))
        d = self.gc.file_patch(str(self.repo.path), "staged", "b.bin", out["sig"])
        self.assertTrue(d.get("binary"))

    def test_text_containing_binary_files_phrase_is_not_binary(self):
        self.base()
        self.repo.write("n.md", "x\nBinary files are skipped\n")
        self.repo.commit("n")
        self.repo.write("n.md", "x\nBinary files are skipped\nGIT binary patch is a phrase\n")
        out = self.gc.list_changes(str(self.repo.path))
        d = self.gc.file_patch(str(self.repo.path), "unstaged", "n.md", out["sig"])
        self.assertFalse(d.get("binary"))
        self.assertEqual(d["add"], 1)

    def test_formfeed_inside_line_does_not_split_or_drop_text(self):
        self.base()
        self.repo.write("ff.txt", "a\n")
        self.repo.commit("ff")
        self.repo.write("ff.txt", "a\nx\x0cy\n")
        out = self.gc.list_changes(str(self.repo.path))
        d = self.gc.file_patch(str(self.repo.path), "unstaged", "ff.txt", out["sig"])
        self.assertEqual([x[1] for h in d["hunks"] for x in h["lines"] if x[0] == "+"], ["x\x0cy"])
        (self.repo.path / "new.txt").write_bytes(b"p\x0cq\nr\n")
        out = self.gc.list_changes(str(self.repo.path))
        d = self.gc.file_patch(str(self.repo.path), "untracked", "new.txt", out["sig"])
        self.assertEqual([x[1] for h in d["hunks"] for x in h["lines"]], ["p\x0cq", "r"])

    def test_dot_equivalent_path_is_rejected(self):
        self.base()
        (self.repo.path / "sub").mkdir()
        self.repo.write("a.txt", "one\nchanged\n")
        out = self.gc.list_changes(str(self.repo.path))
        for bad in ("sub/..", ".", "./"):
            d = self.gc.file_patch(str(self.repo.path), "unstaged", bad, out["sig"])
            self.assertEqual(d["status"], 404, bad)

    def test_untracked_symlink_outside_repo_not_read(self):
        self.base()
        outside = self.root / "secret.txt"
        outside.write_text("TOPSECRET\n", encoding="utf-8")
        link = self.repo.path / "link.txt"
        link.symlink_to(outside)
        out = self.gc.list_changes(str(self.repo.path))
        d = self.gc.file_patch(str(self.repo.path), "untracked", "link.txt", out["sig"])
        self.assertTrue(d.get("note"))
        body = "\n".join(x[1] for h in d.get("hunks", []) for x in h["lines"])
        self.assertNotIn("TOPSECRET", body)

    def test_tracked_symlink_diff_reads_link_itself(self):
        self.base()
        self.repo.write("t.txt", "target\n")
        (self.repo.path / "l.txt").symlink_to("t.txt")
        self.repo.commit("link")
        (self.repo.path / "l.txt").unlink()
        (self.repo.path / "l.txt").symlink_to("a.txt")
        out = self.gc.list_changes(str(self.repo.path))
        d = self.gc.file_patch(str(self.repo.path), "unstaged", "l.txt", out["sig"])
        body = "\n".join(x[1] for h in d["hunks"] for x in h["lines"])
        self.assertIn("a.txt", body)

    def test_glob_magic_in_name_is_literal(self):
        self.base()
        self.repo.write(":(glob)*.txt", "magic\n")
        self.repo.stage(":(glob)*.txt")
        self.repo.write("unrelated.txt", "u\n")
        self.repo.commit("u")
        self.repo.write(":(glob)*.txt", "magic\nmore\n")
        out = self.gc.list_changes(str(self.repo.path))
        self.assertEqual([f["path"] for f in out["unstaged"]], [":(glob)*.txt"])
        d = self.gc.file_patch(str(self.repo.path), "unstaged", ":(glob)*.txt", out["sig"])
        body = "\n".join(x[1] for h in d["hunks"] for x in h["lines"])
        self.assertIn("more", body)

    def test_subdirectory_cwd_resolves_repo_root(self):
        self.base()
        sub = self.repo.path / "sub" / "deep"
        sub.mkdir(parents=True)
        (sub / "f.txt").write_text("x\n", encoding="utf-8")
        out = self.gc.list_changes(str(sub))
        self.assertEqual(out["root"], str(self.repo.path.resolve()))
        self.assertEqual([f["path"] for f in out["untracked"]], ["sub/deep/f.txt"])

    def test_sig_changes_when_tracked_content_changes(self):
        self.base()
        self.repo.write("a.txt", "one\ntwo\nmore\n")
        first = self.gc.list_changes(str(self.repo.path))["sig"]
        self.repo.write("a.txt", "one\ntwo\nmore\nagain\n")
        second = self.gc.list_changes(str(self.repo.path))["sig"]
        self.assertNotEqual(first, second)

    def test_stale_sig_rejected(self):
        self.base()
        self.repo.write("a.txt", "one\ntwo\nx\n")
        out = self.gc.list_changes(str(self.repo.path))
        self.repo.write("a.txt", "one\ntwo\nx\ny\n")
        self.assertEqual(self.gc.file_patch(str(self.repo.path), "unstaged", "a.txt", out["sig"])["status"], 409)

    def test_not_a_repository_and_missing_dir_report_reason(self):
        plain = self.root / "plain"
        plain.mkdir()
        out = self.gc.list_changes(str(plain))
        self.assertTrue(out["error"])
        self.assertEqual((out["staged"], out["unstaged"], out["untracked"]), ([], [], []))
        missing = self.gc.list_changes(str(self.root / "nope"))
        self.assertTrue(missing["error"])

    def test_oversized_tracked_diff_truncated_at_whole_lines(self):
        self.base()
        self.repo.write("huge.txt", "old\n")
        self.repo.commit("huge")
        self.repo.write("huge.txt", "".join(f"line {i}\n" for i in range(200000)) + "tail-only-here\n")
        out = self.gc.list_changes(str(self.repo.path))
        self.assertIn("huge.txt", [f["path"] for f in out["unstaged"]])
        d = self.gc.file_patch(str(self.repo.path), "unstaged", "huge.txt", out["sig"])
        self.assertTrue(d.get("trunc"))
        body = "\n".join(x[1] for h in d["hunks"] for x in h["lines"])
        self.assertNotIn("tail-only-here", body)
        self.assertEqual(d["hunks"][0]["os"], 1)

    def test_sensitive_file_shown_raw_on_local_board(self):
        """看板本地页面按用户要求原文展示，不再按文件名隐藏或打码（外发路径另有脱敏）。"""
        self.base()
        self.repo.write(".env", "API_KEY=sk-real-secret-value-123456\n")
        self.repo.stage(".env")
        out = self.gc.list_changes(str(self.repo.path))
        d = self.gc.file_patch(str(self.repo.path), "staged", ".env", out["sig"])
        body = "\n".join(x[1] for h in d["hunks"] for x in h["lines"])
        self.assertIn("sk-real-secret-value-123456", body)
        self.assertNotIn("hidden", d)

    def test_truncation_marked_and_hunks_intact(self):
        self.base()
        self.repo.write("big.txt", "".join(f"line {i}\n" for i in range(600)) + "tail-only-here\n")
        out = self.gc.list_changes(str(self.repo.path))
        d = self.gc.file_patch(str(self.repo.path), "untracked", "big.txt", out["sig"])
        self.assertTrue(d.get("trunc"))
        self.assertEqual(d["hunks"][0]["os"], 0)
        body = "\n".join(x[1] for h in d["hunks"] for x in h["lines"])
        self.assertNotIn("tail-only-here", body)

    def test_two_worktrees_do_not_mix(self):
        self.base()
        other = self.root / "wt"
        run(self.repo.path, "worktree", "add", "-q", "-b", "feat", str(other))
        self.repo.write("a.txt", "main-side\n")
        (other / "b.txt").write_text("wt-side\n", encoding="utf-8")
        main_out = self.gc.list_changes(str(self.repo.path))
        wt_out = self.gc.list_changes(str(other))
        self.assertEqual(main_out["root"], str(self.repo.path.resolve()))
        self.assertEqual(wt_out["root"], str(other.resolve()))
        self.assertEqual([f["path"] for f in main_out["unstaged"]], ["a.txt"])
        self.assertEqual([f["path"] for f in wt_out["untracked"]], ["b.txt"])
        self.assertFalse(wt_out["is_main_worktree"])
        self.assertTrue(main_out["is_main_worktree"])

    def test_diff_capture_is_bounded_and_process_reaped(self):
        """超出 DIFF_CAP 的大 diff：读入有界、进程被终止回收、仍标 trunc。"""
        self.base()
        huge = "".join(f"line {i} padded-padded-padded-padded-padded-padded\n" for i in range(120000))
        self.repo.write("a.txt", huge)
        out = self.gc.list_changes(str(self.repo.path))
        seen = []
        real = self.gc._bounded_diff
        def spy(root, args, cap):
            data, trunc = real(root, args, cap)
            seen.append(len(data))
            return data, trunc
        with mock.patch.object(self.gc, "_bounded_diff", side_effect=spy):
            d = self.gc.file_patch(str(self.repo.path), "unstaged", "a.txt", out["sig"])
        self.assertTrue(d.get("trunc"))
        self.assertTrue(seen and seen[0] <= self.gc.DIFF_CAP, seen)
        self.assertGreater(len(huge), self.gc.DIFF_CAP)

    def test_diff_timeout_is_reported_and_reaped(self):
        import subprocess
        from tower_plugins.git_changes import mirror_git_run as runner

        self.base()
        out = self.gc.list_changes(str(self.repo.path))
        real = subprocess.Popen

        def fake(*a, **k):
            if a and a[0] and "diff" in a[0]:
                raise subprocess.TimeoutExpired("git", 2)
            return real(*a, **k)

        with mock.patch.object(runner.subprocess, "Popen", side_effect=fake):
            d = self.gc.file_patch(str(self.repo.path), "unstaged", "a.txt", out["sig"])
        self.assertEqual(d.get("status"), 504)
        self.assertIn("超时", d.get("error", ""))

    def test_nonzero_rc_dubious_ownership_not_clean(self):
        """rc=128 fatal: detected dubious ownership 不能伪装成干净工作区。"""
        self.base()
        err = b"fatal: detected dubious ownership in repository at '/x'\n"
        class R:
            returncode = 128
            stdout = b""
            stderr = err
        from tower_plugins.git_changes import mirror_git_run as runner

        with mock.patch.object(runner.subprocess, "run", return_value=R()):
            out = self.gc.list_changes(str(self.repo.path))
        self.assertEqual(out["error"], "权限或仓库归属异常")
        self.assertEqual((out["staged"], out["unstaged"], out["untracked"]), ([], [], []))

    def test_rc0_permission_warning_not_clean(self):
        """rc=0 但 stderr 报 Permission denied：扫描不完整，不能 error=None 三组空。"""
        self.base()
        self.repo.write("visible.txt", "v\n")
        from tower_plugins.git_changes import mirror_git_run as runner

        real = runner._git

        def fake(root, *args):
            r = real(root, *args)
            if args[:1] == ("status",):
                class R:
                    returncode = 0
                    stdout = r.stdout
                    stderr = b"warning: could not open directory 'sub/': Permission denied\n"
                return R()
            return r
        with mock.patch.object(runner, "_git", side_effect=fake):
            out = self.gc.list_changes(str(self.repo.path))
        self.assertTrue(out["error"])
        self.assertIn("权限", out["error"])
        self.assertTrue(out.get("incomplete"))
        self.assertEqual((out["staged"], out["unstaged"], out["untracked"]), ([], [], []))

    def test_normal_repo_still_exact_after_checks(self):
        self.base()
        self.repo.write("a.txt", "one\ntwo\nx\n")
        self.repo.write("n.txt", "n\n")
        out = self.gc.list_changes(str(self.repo.path))
        self.assertIsNone(out["error"])
        self.assertFalse(out.get("incomplete"))
        self.assertEqual([f["path"] for f in out["unstaged"]], ["a.txt"])
        self.assertEqual([f["path"] for f in out["untracked"]], ["n.txt"])


    def test_hanging_child_times_out_within_deadline_no_survivor(self):
        """真实子进程不输出并睡 30s：总 deadline 内超时，且本次 Popen 已被 wait 回收。"""
        import subprocess as sp
        import time as _t
        from tower_plugins.git_changes import mirror_git_run as runner

        t0 = _t.monotonic()
        err, procs = _run_fake(runner, "sleep", runner.DIFF_CAP)
        self.assertIsInstance(err, sp.TimeoutExpired)
        self.assertLess(_t.monotonic() - t0, 5)
        self.assertTrue(procs)
        for p in procs:
            self.assertIsNotNone(p.returncode, "本次子进程必须已 wait 回收")

    def test_stderr_flood_does_not_deadlock(self):
        """真实子进程 stderr 持续写满、stdout 无输出：不死锁，按时超时且本次进程已回收。"""
        import subprocess as sp
        import time as _t
        from tower_plugins.git_changes import mirror_git_run as runner

        t0 = _t.monotonic()
        err, procs = _run_fake(runner, "flood", runner.DIFF_CAP)
        self.assertIsInstance(err, sp.TimeoutExpired)
        self.assertLess(_t.monotonic() - t0, 5)
        for p in procs:
            self.assertIsNotNone(p.returncode)

    def test_nonzero_rc_dubious_ownership_not_clean(self):
        """rc=128 fatal: detected dubious ownership 不能伪装成干净工作区。"""
        self.base()
        err = b"fatal: detected dubious ownership in repository at '/x'\n"
        class R:
            returncode = 128
            stdout = b""
            stderr = err
        from tower_plugins.git_changes import mirror_git_run as runner

        with mock.patch.object(runner.subprocess, "run", return_value=R()):
            out = self.gc.list_changes(str(self.repo.path))
        self.assertEqual(out["error"], "权限或仓库归属异常")
        self.assertEqual((out["staged"], out["unstaged"], out["untracked"]), ([], [], []))

    def test_rc0_permission_warning_not_clean(self):
        """rc=0 但 stderr 报 Permission denied：扫描不完整，不能 error=None 三组空。"""
        self.base()
        self.repo.write("visible.txt", "v\n")
        from tower_plugins.git_changes import mirror_git_run as runner

        real = runner._git

        def fake(root, *args):
            r = real(root, *args)
            if args[:1] == ("status",):
                class R:
                    returncode = 0
                    stdout = r.stdout
                    stderr = b"warning: could not open directory 'sub/': Permission denied\n"
                return R()
            return r
        with mock.patch.object(runner, "_git", side_effect=fake):
            out = self.gc.list_changes(str(self.repo.path))
        self.assertTrue(out["error"])
        self.assertIn("权限", out["error"])
        self.assertTrue(out.get("incomplete"))
        self.assertEqual((out["staged"], out["unstaged"], out["untracked"]), ([], [], []))

    def test_normal_repo_still_exact_after_checks(self):
        self.base()
        self.repo.write("a.txt", "one\ntwo\nx\n")
        self.repo.write("n.txt", "n\n")
        out = self.gc.list_changes(str(self.repo.path))
        self.assertIsNone(out["error"])
        self.assertFalse(out.get("incomplete"))
        self.assertEqual([f["path"] for f in out["unstaged"]], ["a.txt"])
        self.assertEqual([f["path"] for f in out["untracked"]], ["n.txt"])




class SnapshotFreshCacheTest(unittest.TestCase):
    """指纹看不到工作文件改动时，TTL 内快照仍有效，后台重算负责更新。"""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="git-unk-")))
        self.repo = Repo(self.root / "repo")
        self.repo.write("a.txt", "1\n")
        self.repo.commit("init")

    def test_fresh_cache_remains_ok_and_preserves_snapshot_signature(self):
        from tower_plugins.git_changes import mirror_git_changes as gc

        import tower_plugins.git_changes.mirror_git_snapshot as snap
        snap.clear(); snap.close_all()
        self.addCleanup(snap.close_all); self.addCleanup(snap.clear)
        root = str(self.repo.path)
        first, _ = snap.get(root, gc.list_changes)
        self.assertFalse(first.get("unknown"))
        self.repo.write("a.txt", "2\n")  # 不 stage：HEAD/ref/index 都不动
        second, meta = snap.get(root, gc.list_changes)
        self.assertTrue(meta["hit"])
        self.assertNotIn("unknown", second)
        self.assertFalse(meta["stale"])
        self.assertEqual(second["sig"], first["sig"], "签名只由身份+index+路径 stat 组成")
        import tower_plugins.git_changes.mirror_git_payload as payload
        body = payload.envelope(second, meta, root, {"n": 1, "panes": []}, 3000)
        self.assertEqual(body["state"], "ok")
        self.assertTrue(body["complete"])


if __name__ == "__main__":
    unittest.main()
