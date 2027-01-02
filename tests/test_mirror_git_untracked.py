"""增删行数与终端状态栏同口径：未跟踪新文件的行数计入 +N；限量（个数、单文件大小、二进制、时间预算）。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
from tower_plugins.git_changes import mirror_git as git

import tower_plugins.git_changes.mirror_git_untracked as ut


class UntrackedLinesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name).resolve()
        subprocess.run(["git", "init", "--initial-branch=main", str(self.repo)], check=True, capture_output=True)

    def test_paths_only_take_untracked_rows(self):
        self.assertEqual(ut.paths("?? a b.py\0 M c.py\0?? 新/二.py\0"), ["a b.py", "新/二.py"])

    def test_counts_newlines_and_unterminated_last_line(self):
        (self.repo / "a.py").write_text("1\n2\n3\n")
        (self.repo / "b.py").write_text("1\n2")
        self.assertEqual(ut.count(str(self.repo), ["a.py", "b.py"]), 5)

    def test_skips_binary_empty_oversized_missing_and_symlink(self):
        (self.repo / "bin").write_bytes(b"a\n\0b\n")
        (self.repo / "empty").write_bytes(b"")
        (self.repo / "big").write_bytes(b"x\n" * (ut.SIZE_CAP // 2 + 1))
        (self.repo / "ok").write_text("x\n")
        (self.repo / "link").symlink_to(self.repo / "ok")
        self.assertEqual(ut.count(str(self.repo), ["bin", "empty", "big", "missing", "link", "ok"]), 1)

    def test_file_cap_and_time_budget_stop_early(self):
        names = [f"f{i}" for i in range(5)]
        for n in names:
            (self.repo / n).write_text("x\n")
        with mock.patch.object(ut, "MAX_FILES", 3):
            self.assertEqual(ut.count(str(self.repo), names), 3)
        with mock.patch.object(ut, "BUDGET", -1):
            self.assertEqual(ut.count(str(self.repo), names), 0)

    def test_only_files_under_session_cwd_like_terminal(self):
        (self.repo / "sub").mkdir()
        (self.repo / "sub" / "in.py").write_text("1\n2\n")
        (self.repo / "out.py").write_text("1\n")
        self.assertEqual(ut.count(str(self.repo / "sub"), ["sub/in.py", "out.py"]), 2)

    def test_not_a_repo_counts_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "a").write_text("x\n")
            with mock.patch.object(ut, "_top", return_value=None):
                self.assertEqual(ut.count(d, ["a"]), 0)

    def test_info_lines_include_untracked_like_terminal(self):
        (self.repo / "tracked.py").write_text("a\n")
        subprocess.run(["git", "add", "tracked.py"], cwd=self.repo, check=True, capture_output=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"],
                       cwd=self.repo, check=True, capture_output=True)
        (self.repo / "tracked.py").write_text("a\nb\nc\n")
        (self.repo / "new.py").write_text("1\n2\n3\n4\n")
        out = git._read(str(self.repo))
        self.assertEqual((out["add"], out["del"]), (2 + 4, 0))


if __name__ == "__main__":
    unittest.main()
