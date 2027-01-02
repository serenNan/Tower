"""自动识别会话所属 worktree：从已读 transcript 尾部提取可信工具路径，再按 git worktree list 归属。

只认写类工具与 cwd；shell / 用户文字 / `git worktree add` 文本一律不采；识别不了回落（返回 None）。
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "central-hub" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import tower_plugins.git_changes.mirror_git_worktree as wt


def lines(*objs):
    return [json.dumps(o).encode() for o in objs]


def claude_tool(name, path, is_error=False):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "t1", "name": name, "input": {"file_path": path}}]}}


def claude_result(is_error):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": "x", "is_error": is_error}]}}


def pi_call(name, path, call_id="c1"):
    return {"type": "message", "message": {"role": "assistant", "content": [
        {"type": "toolCall", "id": call_id, "name": name, "arguments": {"path": path}}]}}


def pi_result(call_id="c1", is_error=False):
    return {"type": "message", "message": {"role": "toolResult", "toolCallId": call_id,
                                           "content": [{"type": "text", "text": "x"}], "isError": is_error}}


def codex_exec(js, status="completed"):
    return {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec",
                                                 "status": status, "input": js}}


PATCH = 'text(await tools.apply_patch("*** Begin Patch\\n*** Update File: {p}\\n@@\\n+x\\n*** End Patch"));'


class PathsTest(unittest.TestCase):
    def test_claude_tool_use_paths_split_read_and_write(self):
        strong, weak = wt.paths(lines(
            claude_tool("Read", "/repo/a.py"),
            claude_tool("Edit", "/repo/.claude/worktrees/x/b.py"),
            claude_tool("Write", "/repo/.claude/worktrees/x/c.py"),
        ))
        self.assertEqual([p for p, _ in strong], ["/repo/.claude/worktrees/x/b.py",
                                                 "/repo/.claude/worktrees/x/c.py"])
        self.assertEqual([p for p, _ in weak], ["/repo/a.py"])

    def test_claude_failed_write_is_not_strong(self):
        strong, weak = wt.paths(lines(claude_tool("Write", "/repo/.claude/worktrees/x/c.py"),
                                     claude_result(is_error=True)))
        self.assertEqual(strong, [])
        self.assertEqual([p for p, _ in weak], ["/repo/.claude/worktrees/x/c.py"])

    def test_pi_tool_call_paths_and_error_result(self):
        strong, weak = wt.paths(lines(
            pi_call("edit", "/repo/.claude/worktrees/y/a.py", "c1"),
            pi_result("c1", is_error=True),
            pi_call("read", "/repo/.claude/worktrees/y/b.py", "c2"),
        ))
        self.assertEqual(strong, [])
        self.assertEqual([p for p, _ in weak], ["/repo/.claude/worktrees/y/a.py",
                                                "/repo/.claude/worktrees/y/b.py"])

    def test_codex_patch_header_path(self):
        strong, _ = wt.paths(lines(codex_exec(PATCH.format(p="/repo/.claude/worktrees/z/a.py"))))
        self.assertEqual([p for p, _ in strong], ["/repo/.claude/worktrees/z/a.py"])

    def test_codex_tools_write_object_path(self):
        strong, _ = wt.paths(lines(codex_exec('text(await tools.write({path:"/repo/.claude/worktrees/z/d.py",content:"x"}));')))
        self.assertEqual([p for p, _ in strong], ["/repo/.claude/worktrees/z/d.py"])

    def test_codex_shell_text_and_worktree_add_are_ignored(self):
        strong, weak = wt.paths(lines(
            codex_exec('text(await tools.exec_command({cmd:"git worktree add /repo/.claude/worktrees/w -b w"}));'),
            codex_exec('text(await tools.exec_command({cmd:"cd /repo/.claude/worktrees/w && make"}));'),
        ))
        self.assertEqual((strong, weak), ([], []))

    def test_codex_failed_call_is_not_strong(self):
        strong, weak = wt.paths(lines(codex_exec(PATCH.format(p="/repo/.claude/worktrees/z/a.py"), status="failed")))
        self.assertEqual(strong, [])
        self.assertEqual([p for p, _ in weak], ["/repo/.claude/worktrees/z/a.py"])

    def test_relative_nul_and_garbage_paths_are_dropped(self):
        strong, weak = wt.paths(lines(
            claude_tool("Write", "relative/x.py"),
            claude_tool("Write", "/repo/a\0b.py"),
            claude_tool("Write", "/repo/../repo/./ok.py"),
            {"type": "user", "message": {"role": "user", "content": "/repo/.claude/worktrees/x/from-chat.py"}},
        ) + [b"not json"])
        self.assertEqual([p for p, _ in strong], ["/repo/ok.py"])
        self.assertEqual(weak, [])

    def test_nothing_recognisable_returns_empty(self):
        self.assertEqual(wt.paths(lines(codex_exec("text(await tools.diff({}));"))), ([], []))


LISTED = {"repo": "/repo", "trees": ["/repo", "/repo/.claude/worktrees/x", "/repo/.claude/worktrees/y"]}


class PickTest(unittest.TestCase):
    def test_cwd_inside_worktree_wins(self):
        got = wt.pick("/repo/.claude/worktrees/x/sub", ([("/repo/.claude/worktrees/y/a.py", 1)], []), LISTED)
        self.assertEqual(got, "/repo/.claude/worktrees/x")

    def test_p4_newest_write_wins_over_more_old_writes(self):
        strong = [("/repo/.claude/worktrees/x/a.py", 1), ("/repo/.claude/worktrees/x/b.py", 2),
                  ("/repo/.claude/worktrees/y/c.py", 3)]
        self.assertEqual(wt.pick("/repo", (strong, []), LISTED), "/repo/.claude/worktrees/y")

    def test_tie_goes_to_newest_write(self):
        strong = [("/repo/.claude/worktrees/y/c.py", 5), ("/repo/.claude/worktrees/x/a.py", 9)]
        self.assertEqual(wt.pick("/repo", (strong, []), LISTED), "/repo/.claude/worktrees/x")

    def test_p5_reads_never_select_tree(self):
        one = [("/repo/.claude/worktrees/x/a.py", 1)]
        two = one + [("/repo/.claude/worktrees/y/b.py", 2)]
        self.assertIsNone(wt.pick("/repo", ([], one), LISTED))
        self.assertIsNone(wt.pick("/repo", ([], two), LISTED))

    def test_longest_prefix_disambiguates_nested_worktrees(self):
        listed = {"repo": "/repo", "trees": ["/repo", "/repo/wt", "/repo/wt/inner"]}
        self.assertEqual(wt.pick("/repo", ([("/repo/wt/inner/a.py", 1)], []), listed), "/repo/wt/inner")

    def test_path_outside_listed_trees_is_ignored(self):
        self.assertIsNone(wt.pick("/repo", ([("/tmp/other/a.py", 9)], []), LISTED))

    def test_main_tree_write_keeps_cwd_and_detects_no_override(self):
        self.assertEqual(wt.pick("/repo", ([("/repo/a.py", 9)], []), LISTED), "/repo")

    def test_temp_draft_after_worktree_write_keeps_worktree(self):
        """写 TEMP 的草稿/截图不投票：既不盖掉最近可信的工作树证据，也不会切到临时目录。"""
        strong = [("/repo/.claude/worktrees/x/a.py", 1),
                  ("/tmp/draft-notes.md", 5), ("/var/folders/xy/T/shot.png", 7),
                  ("/private/tmp/other/shot2.png", 9)]
        self.assertEqual(wt.pick("/repo", (strong, []), LISTED), "/repo/.claude/worktrees/x")

    def test_temp_only_evidence_returns_none_so_caller_keeps_cwd(self):
        """只有临时文件、没有任何仓库证据：不猜（返回 None），调用方留在原 cwd，仍可手选。"""
        strong = [("/tmp/a.png", 1), ("/var/folders/xy/T/b.md", 2)]
        self.assertIsNone(wt.pick("/repo", (strong, []), LISTED))
        self.assertIsNone(wt.pick("/repo", ([], strong), LISTED))

    def test_other_repo_file_is_ignored(self):
        """外仓库文件按归属丢弃（不是本 repo 的 worktree 列表里的路径）。"""
        strong = [("/repo/.claude/worktrees/y/a.py", 1), ("/other-repo/src/b.py", 9)]
        self.assertEqual(wt.pick("/repo", (strong, []), LISTED), "/repo/.claude/worktrees/y")

    def test_temp_dir_registered_in_worktree_list_is_recognised(self):
        """临时目录本身在 git worktree list 里登记时，就是正常 worktree，照边界识别。"""
        listed = {"repo": "/repo", "trees": ["/repo", "/tmp/wt-scratch"]}
        got = wt.pick("/repo", ([("/tmp/wt-scratch/a.py", 1)], []), listed)
        self.assertEqual(got, os.path.realpath("/tmp/wt-scratch"))  # macOS /tmp 是 /private/tmp，按 realpath 比

    def test_repo_mismatch_returns_none(self):
        self.assertIsNone(wt.pick("/repo", ([("/repo/.claude/worktrees/x/a.py", 1)], []), {"repo": "/other", "trees": []}))


class ListedTest(unittest.TestCase):
    def test_listed_reads_worktree_list_only_readonly(self):
        raw = ("worktree /repo\0HEAD a\0branch refs/heads/main\0\0"
               "worktree /repo/.claude/worktrees/x\0HEAD b\0branch refs/heads/x\0\0")
        run = mock.Mock(return_value=mock.Mock(returncode=0, stdout=raw.encode(), stderr=b""))
        with mock.patch.object(wt.subprocess, "run", run), mock.patch.dict(wt._LISTED):
            got = wt.listed("/repo", fresh=True)
        self.assertEqual(got["repo"], "/repo")
        self.assertEqual([t["path"] for t in got["trees"]], ["/repo", "/repo/.claude/worktrees/x"])
        self.assertEqual([t["branch"] for t in got["trees"]], ["main", "x"])
        argv = run.call_args.args[0]
        self.assertEqual(argv[:3], ["git", "--no-optional-locks", "--literal-pathspecs"])
        self.assertEqual(argv[3:], ["worktree", "list", "--porcelain", "-z"])
        self.assertNotIn("checkout", " ".join(argv))
        self.assertNotIn("switch", " ".join(argv))

    def test_listed_cached_per_repo(self):
        raw = "worktree /repo\0HEAD a\0branch refs/heads/main\0\0"
        run = mock.Mock(return_value=mock.Mock(returncode=0, stdout=raw.encode(), stderr=b""))
        with mock.patch.object(wt.subprocess, "run", run), mock.patch.dict(wt._LISTED):
            wt.listed("/repo", fresh=True)
            wt.listed("/repo")
        self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
