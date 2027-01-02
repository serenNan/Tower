"""mirror_git_commit：提交详情与单文件 patch。全部在 TEMP 受控仓库里跑。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_plugins.git_changes import mirror_git_commit as mgc  # noqa: E402


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, msg):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


class CommitDetailTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = os.path.realpath(self._tmp.name)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.email", "t@example.com")
        git(self.repo, "config", "user.name", "T")
        git(self.repo, "config", "commit.gpgsign", "false")

    def write(self, name, text):
        p = Path(self.repo, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def test_root_commit_detail_lists_added_file(self):
        self.write("a.txt", "one\ntwo\n")
        sha = commit(self.repo, "init")
        d = mgc.commit_detail(self.repo, sha)
        self.assertEqual(d["status"], 200)
        self.assertEqual(d["sha"], sha)
        self.assertEqual(d["base"], {"kind": "root", "sha": None})
        self.assertEqual(d["parents"], [])
        self.assertEqual(d["total"], {"add": 2, "del": 0, "files": 1})
        self.assertEqual([(f["status"], f["path"]) for f in d["files"]], [("A", "a.txt")])

    def test_modify_counts_and_coauthors_deduped(self):
        self.write("a.txt", "1\n2\n3\n")
        commit(self.repo, "init")
        self.write("a.txt", "1\nX\n3\n4\n")
        sha = commit(self.repo, "change a\n\nbody line\n\nCo-Authored-By: Bob <b@x>\nCo-authored-by: Bob <b@x>\n"
                                "Co-Authored-By: Eve <e@x>")
        d = mgc.commit_detail(self.repo, sha)
        self.assertEqual(d["subject"], "change a")
        self.assertEqual(d["base"]["kind"], "parent")
        self.assertEqual(d["total"], {"add": 2, "del": 1, "files": 1})
        self.assertEqual(d["coauthors"], ["Bob <b@x>", "Eve <e@x>"])
        self.assertIn("body line", d["body"])
        self.assertEqual(d["author"], "T")

    def test_rename_keeps_old_path_and_stats_on_new_path(self):
        self.write("old.txt", "".join(f"line{i}\n" for i in range(20)))
        commit(self.repo, "init")
        git(self.repo, "mv", "old.txt", "new.txt")
        self.write("new.txt", "".join(f"line{i}\n" for i in range(20)) + "extra\n")
        sha = commit(self.repo, "rename")
        f = mgc.commit_detail(self.repo, sha)["files"][0]
        self.assertEqual((f["status"], f["old_path"], f["path"]), ("R", "old.txt", "new.txt"))
        self.assertEqual((f["add"], f["del"]), (1, 0))

    def test_binary_file_flagged_with_zero_counts(self):
        Path(self.repo, "b.bin").write_bytes(b"\x00\x01\x02\xff" * 50)
        sha = commit(self.repo, "bin")
        f = mgc.commit_detail(self.repo, sha)["files"][0]
        self.assertTrue(f["binary"])
        self.assertEqual((f["add"], f["del"]), (0, 0))

    def test_merge_commit_diffs_against_first_parent(self):
        self.write("a.txt", "a\n")
        commit(self.repo, "init")
        git(self.repo, "checkout", "-q", "-b", "side")
        self.write("side.txt", "s\n")
        commit(self.repo, "side")
        git(self.repo, "checkout", "-q", "main")
        self.write("main.txt", "m\n")
        commit(self.repo, "main")
        git(self.repo, "merge", "-q", "--no-ff", "-m", "merge", "side")
        d = mgc.commit_detail(self.repo, git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(d["base"]["kind"], "first-parent")
        self.assertEqual([f["path"] for f in d["files"]], ["side.txt"])

    def test_invalid_sha_and_missing_dir_rejected(self):
        self.write("a.txt", "a\n")
        commit(self.repo, "init")
        self.assertEqual(mgc.commit_detail(self.repo, "HEAD")["error"], "提交标识无效")
        d = mgc.commit_detail(self.repo, "0" * 40)
        self.assertEqual((d["status"], d["error"]), (404, "不是本仓库的提交"))
        self.assertEqual(mgc.commit_detail(self.repo + "/nope", "0" * 40)["status"], 404)

    def test_file_patch_returns_hunks_for_changed_file_only(self):
        self.write("a.txt", "1\n2\n3\n")
        self.write("b.txt", "x\n")
        commit(self.repo, "init")
        self.write("a.txt", "1\nTWO\n3\n")
        sha = commit(self.repo, "edit")
        p = mgc.commit_file_patch(self.repo, sha, "a.txt")
        self.assertEqual((p["status"], p["add"], p["del"]), (200, 1, 1))
        kinds = [l[0] for h in p["hunks"] for l in h["lines"]]
        self.assertIn("+", kinds)
        self.assertIn("-", kinds)
        miss = mgc.commit_file_patch(self.repo, sha, "b.txt")
        self.assertEqual((miss["status"], miss["error"]), (404, "该提交未改动这个文件"))

    def test_file_patch_root_commit_and_deleted_file_from_history(self):
        self.write("a.txt", "hello\n")
        root = commit(self.repo, "init")
        self.assertEqual(mgc.commit_file_patch(self.repo, root, "a.txt")["add"], 1)
        os.remove(os.path.join(self.repo, "a.txt"))
        gone = commit(self.repo, "rm")
        p = mgc.commit_file_patch(self.repo, gone, "a.txt")
        self.assertEqual((p["status"], p["del"]), (200, 1))

    def test_file_patch_rejects_unsafe_paths(self):
        self.write("a.txt", "a\n")
        sha = commit(self.repo, "init")
        for bad in ("../x", "/etc/passwd", "-p", "a\0b", "", ".", ".."):
            with self.subTest(path=bad):
                self.assertEqual(mgc.commit_file_patch(self.repo, sha, bad)["status"], 400)

    def test_file_patch_binary(self):
        Path(self.repo, "b.bin").write_bytes(b"\x00\x01\xff" * 100)
        sha = commit(self.repo, "bin")
        p = mgc.commit_file_patch(self.repo, sha, "b.bin")
        self.assertTrue(p["binary"])
        self.assertEqual(p["hunks"], [])


class PureHelpersTest(unittest.TestCase):
    def test_safe_path(self):
        self.assertEqual(mgc._safe_path("a/./b/../c.txt"), "a/c.txt")
        self.assertIsNone(mgc._safe_path("a/../../x"))

    def test_name_status_drops_truncated_tail(self):
        files, ok = mgc._name_status([b"M", b"a.txt", b"R100", b"old.txt"])  # rename 缺新路径
        self.assertEqual([f["path"] for f in files], ["a.txt"])
        self.assertFalse(ok)

    def test_numstat_rename_record(self):
        rows, ok = mgc._numstat([b"1\t2\t", b"old", b"new", b"3\t0\tplain.txt", b""])
        self.assertTrue(ok)
        self.assertEqual(rows, [("new", "1", "2"), ("plain.txt", "3", "0")])
        self.assertFalse(mgc._numstat([b"1\t2\t", b"old"])[1])

    def test_bounded_body_truncates(self):
        text, trunc = mgc._bounded_body("x" * (mgc.BODY_CAP + 10))
        self.assertTrue(trunc)
        self.assertEqual(len(text), mgc.BODY_CAP)
        self.assertEqual(mgc._bounded_body(""), ("", False))


if __name__ == "__main__":
    unittest.main()
