"""落点必须按 git worktree list 实际登记核准：未登记目录、异仓库冒名都不许关旧会话。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tower_app.features.sessions.resident.resident_restart_target as target  # noqa: E402
import tower_app.features.sessions.resident.resident_restart_runtime as runtime  # noqa: E402


def porcelain(*paths):
    """`git worktree list --porcelain` 的原始输出：主树在前，其余按给定顺序。"""
    rows = []
    for index, path in enumerate(paths):
        rows.append(f"worktree {path}\nHEAD {'%040x' % (index + 1)}\n"
                    f"branch refs/heads/{'main' if index == 0 else 'wt' + str(index)}\n")
    return "\n".join(rows)


class RegisteredTests(unittest.TestCase):
    """git worktree list 是唯一真源：目录存在不算登记，登记了才算。"""

    ROOT = "/Users/tester/Projects/Acmeco/demo-docs-tools"

    def system(self, *paths):
        holder = mock.Mock()
        holder.returncode = 0
        holder.stdout = porcelain(*paths)
        return mock.patch.object(target.subprocess, "run", return_value=holder)

    def test_registered_worktree_is_accepted(self):
        want = f"{self.ROOT}/.claude/worktrees/clientgg-pstar-dual"
        with self.system(self.ROOT, want):
            got = target.target(["claude", "--worktree", "clientgg-pstar-dual"], self.ROOT)
        self.assertEqual(str(got), want)

    def test_directory_that_git_never_registered_is_refused(self):
        """目录长得对、git 里没登记（手工 mkdir / 已 prune）：不许当成落点。"""
        with self.system(self.ROOT):
            with self.assertRaises(ValueError) as got:
                target.target(["claude", "--worktree", "clientgg-pstar-dual"], self.ROOT)
        self.assertIn("未登记", str(got.exception))

    def test_a_worktree_of_another_repo_with_the_same_name_is_refused(self):
        foreign = "/Users/tester/Projects/Other/demo-docs-tools/.claude/worktrees/clientgg-pstar-dual"
        with self.system(self.ROOT, foreign):
            with self.assertRaises(ValueError) as got:
                target.target(["claude", "--worktree", "clientgg-pstar-dual"], self.ROOT)
        self.assertIn("未登记", str(got.exception))

    def test_absolute_path_into_another_repo_is_refused_even_if_registered(self):
        foreign = "/Users/tester/Projects/Other/demo-docs-tools/.claude/worktrees/x"
        with self.system(self.ROOT, foreign):
            with self.assertRaises(ValueError):
                target.target(["claude", "--worktree", foreign], self.ROOT)

    def test_unreadable_git_list_refuses_instead_of_guessing(self):
        failed = mock.Mock(returncode=128, stdout="", stderr="not a git repository")
        for run, kwargs in ((failed, {"return_value": failed}),
                            (None, {"side_effect": OSError("git 不在")})):
            with self.subTest(kwargs=list(kwargs)):
                with self.assertRaises(ValueError) as got:
                    with mock.patch.object(target.subprocess, "run", **kwargs):
                        target.target(["claude", "--worktree", "x"], self.ROOT)
                self.assertIn("git", str(got.exception).replace("Git", "git"))

    def test_the_cli_is_called_read_only_and_scoped_to_the_repo(self):
        want = f"{self.ROOT}/.claude/worktrees/*"
        with self.system(self.ROOT, want.replace("*", "clientgg-pstar-dual")) as run:
            target.target(["claude", "--worktree", "clientgg-pstar-dual"], self.ROOT)
        argv = run.call_args.args[0]
        self.assertEqual([a for a in argv if a != "--no-optional-locks"][:3],
                         ["git", "worktree", "list"])
        self.assertIn("--porcelain", argv)
        self.assertEqual(run.call_args.kwargs["cwd"], self.ROOT)
        for unsafe in ("add", "remove", "prune", "create"):
            self.assertNotIn(unsafe, argv)

    def test_inside_a_registered_worktree_without_a_flag_keeps_that_worktree(self):
        inside = f"{self.ROOT}/.claude/worktrees/clientgg-pstar-dual"
        with self.system(self.ROOT, inside):
            self.assertEqual(str(target.target(["claude"], inside)), inside)


if __name__ == "__main__":
    unittest.main()
