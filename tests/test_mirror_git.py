import json, subprocess, sys, tempfile, threading, unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
from tower_plugins.git_changes import mirror_git as git

from tests.test_mirror_git_state import porcelain as _v2


def _output(stdout):
    return mock.Mock(stdout=stdout.encode("utf-8"))


class GitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "transcript.jsonl"
        self.write({"cwd": "/repo"})
        git._C.clear()
        git._PATHS.clear()
        self.run = self.enterContext(mock.patch.object(git.subprocess, "run"))
        self.clock = self.enterContext(mock.patch.object(git.time, "monotonic", return_value=100))
        self.result("main", "")

    def write(self, *entries):
        self.path.write_text("\n".join(json.dumps(e) for e in entries) + "\n")

    def result(self, branch, status, main_root="/repo", ahead=0, numstat="", updown="0\t0\n"):
        if "\0" not in status:
            status = status.replace("\n", "\0")
        self.run.side_effect = [_output(_v2(branch, status)), _output(numstat),
                                _output(f"worktree {main_root}\0HEAD abc\0branch refs/heads/main\0\0")]
        if branch not in ("main", "master"):
            self.run.side_effect = [*self.run.side_effect, _output(str(ahead) + "\n")]
        self.run.side_effect = [*self.run.side_effect, _output(updown) if isinstance(updown, str) else updown]

    def test_clean_branch_uses_only_readonly_argument_lists_and_timeout(self):
        self.assertEqual(git.info(self.path), {"branch": "main", "head": "a" * 40, "detached": False, "dirty": False,
                         "stats": {"modified": 0, "added": 0, "deleted": 0, "untracked": 0}, "text": "main", "changed": 0, "changed_files": [], "untracked_files": [],
                         "is_main_worktree": True, "ahead": 0, "push": 0, "behind": 0, "project": "repo", "add": 0, "del": 0})
        self.assertEqual([c.args[0] for c in self.run.call_args_list],
                         [["git", "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all"], ["git", "diff", "a" * 40, "--numstat"],
                          ["git", "worktree", "list", "--porcelain", "-z"], ["git", "rev-list", "--left-right", "--count", "@{upstream}...HEAD"]])
        for call in self.run.call_args_list:
            self.assertEqual(call.kwargs, dict(cwd="/repo", capture_output=True, text=False, check=True, timeout=2, env=mock.ANY))
            self.assertEqual(call.kwargs["env"]["GIT_OPTIONAL_LOCKS"], "0")

    def test_line_counts_come_from_repo_diff_not_transcript(self):
        self.result("main", " M a\0", numstat="3\t1\ta.py\n10\t0\tb.py\n-\t-\timg.png\n")
        out = git.info(self.path)
        self.assertEqual((out["add"], out["del"]), (13, 1))

    def test_upstream_ahead_and_behind_parsed_left_is_behind(self):
        self.result("main", "", updown="4\t25\n")
        out = git.info(self.path)
        self.assertEqual((out["push"], out["behind"]), (25, 4))

    def test_upstream_only_one_side_or_both_zero(self):
        for text, want in (("0\t3\n", (3, 0)), ("2\t0\n", (0, 2)), ("0\t0\n", (0, 0))):
            git._C.clear()
            self.result("main", "", updown=text)
            out = git.info(self.path)
            self.assertEqual((out["push"], out["behind"]), want)

    def test_no_upstream_error_or_garbage_gives_zero_and_keeps_rest(self):
        for bad in (git.subprocess.CalledProcessError(128, "git"), git.subprocess.TimeoutExpired("git", 2), "x\ty\n", ""):
            git._C.clear()
            self.result("main", "", updown=bad)
            out = git.info(self.path)
            self.assertEqual((out["branch"], out["push"], out["behind"]), ("main", 0, 0))

    def test_upstream_counts_are_cached_with_the_group(self):
        self.result("main", "", updown="1\t2\n")
        git.info(self.path)
        git.info(self.path)
        self.assertEqual(self.run.call_count, 4)

    def test_no_head_repo_keeps_branch_with_zero_lines(self):
        self.run.side_effect = [_output(_v2("main", "?? x\0", "(initial)")), git.subprocess.CalledProcessError(128, "git"),
                                _output("worktree /repo\0HEAD abc\0branch refs/heads/main\0\0"), _output("0\t0\n")]
        out = git.info(self.path)
        self.assertEqual((out["branch"], out["add"], out["del"]), ("main", 0, 0))

    def test_dirty_unknown_status_still_gets_star(self):
        self.result("topic", "UU conflict\n")
        self.assertEqual(git.info(self.path)["text"], "topic* !1")

    def test_conflict_states_count_as_modified(self):
        self.result("topic", "UU a\0AA b\0DD c\0AU d\0")
        out = git.info(self.path)
        self.assertEqual(out["stats"], {"modified": 4, "added": 0, "deleted": 0, "untracked": 0})
        self.assertEqual(out["text"], "topic* !4")

    def test_hud_stats_order_and_single_category_priority(self):
        self.result("topic", " M first\0M  staged\0R  renamed\0old\0C  copied\0source\0A  added\0AD added-deleted\0 D deleted\0MD modified-deleted\0?? untracked\0")
        out = git.info(self.path)
        self.assertEqual(out["stats"], {"modified": 4, "added": 2, "deleted": 2, "untracked": 1})
        self.assertEqual(out["text"], "topic* !4 +2 ✘2 ?1")

    def test_zero_stats_are_omitted_and_html_is_kept_as_data(self):
        self.result("topic<&\"", "?? one\n?? two\n")
        self.assertEqual(git.info(self.path)["text"], "topic<&\"* ?2")

    def test_paths_preserve_unicode_quotes_newlines_and_rename_destination(self):
        changed = ['中文 "文件".py', "new\nline.py", "renamed.py", "conflict.py", "type.py"]
        self.result("topic", ' M 中文 "文件".py\0 M new\nline.py\0R  renamed.py\0old.py\0'
                    'UU conflict.py\0 T type.py\0?? <script>.py\0', ahead=3)
        out = git.info(self.path)
        self.assertEqual(out["changed_files"], changed)
        self.assertEqual(out["untracked_files"], ["<script>.py"])
        self.assertEqual(out["changed"], 5)
        self.assertEqual(out["stats"]["modified"], 4)  # 含 UU 冲突
        self.assertEqual(out["ahead"], 3)
        self.assertEqual(self.run.call_args_list[-2].args[0], ["git", "rev-list", "--count", "main..HEAD"])

    def test_file_lists_are_capped_but_counts_include_every_file(self):
        self.result("topic", "".join(f" M changed-{i}\0?? new-{i}\0" for i in range(23)))
        out = git.info(self.path)
        self.assertEqual(out["changed_files"], [f"changed-{i}" for i in range(20)])
        self.assertEqual(out["untracked_files"], [f"new-{i}" for i in range(20)])
        self.assertEqual(out["changed"], 23)
        self.assertEqual(out["stats"]["untracked"], 23)

    def test_main_worktree_requires_exact_cwd_and_handles_symlink(self):
        for cwd, root, expected in [("/repo", "/repo", True), ("/repo/sub", "/repo", False),
                                    ("/repo/.worktrees/topic", "/repo", False)]:
            with self.subTest(cwd=cwd):
                self.write({"cwd": cwd})
                self.result("main", "", main_root=root)
                self.assertEqual(git.info(self.path)["is_main_worktree"], expected)
        repo = Path(self.tmp.name) / "repo"
        repo.mkdir()
        alias = Path(self.tmp.name) / "alias"
        alias.symlink_to(repo, target_is_directory=True)
        self.write({"cwd": str(alias)})
        self.result("main", "", main_root=str(repo))
        self.assertTrue(git.info(self.path)["is_main_worktree"])

    def test_master_does_not_query_ahead(self):
        self.result("master", "")
        self.assertEqual(git.info(self.path)["ahead"], 0)
        self.assertEqual(self.run.call_count, 4)

    def test_unavailable_metadata_and_main_are_safe_defaults(self):
        for index, error in enumerate([subprocess.CalledProcessError(128, ["git"]),
                                       subprocess.TimeoutExpired(["git"], 2), ValueError()]):
            with self.subTest(error=error):
                self.write({"cwd": f"/metadata-error/{index}"})
                self.run.side_effect = [_output(_v2("topic", " M file\0")), _output(""),
                                        error, error, error]
                out = git.info(self.path)
                self.assertFalse(out["is_main_worktree"])
                self.assertEqual(out["ahead"], 0)
                self.assertEqual(out["changed_files"], ["file"])

    def test_ahead_zero_negative_or_invalid_does_not_report_unmerged_commits(self):
        for index, count in enumerate([0, -3, "invalid"]):
            with self.subTest(count=count):
                self.write({"cwd": f"/ahead/{index}"})
                self.result("topic", "", ahead=count)
                self.assertEqual(git.info(self.path)["ahead"], 0)

    def test_latest_valid_main_cwd_and_no_pane_or_process_fallback(self):
        self.write({"cwd": "/old"}, {"cwd": "/latest ; $(echo bad)"},
                   {"cwd": "/subagent", "isSidechain": True}, {"cwd": "relative"}, {"cwd": "/bad\u0000path"},
                   {"cwd": 42}, {"message": {"cwd": "/nested"}})
        git.info(self.path)
        self.assertEqual(self.run.call_args.kwargs["cwd"], "/latest ; $(echo bad)")

    def test_cwd_follows_changed_transcript(self):
        git.info(self.path)
        self.write({"cwd": "/repo"}, {"cwd": "/other"})
        self.result("other", "")
        self.assertEqual(git.info(self.path)["text"], "other")
        self.assertEqual(self.run.call_args.kwargs["cwd"], "/other")

    def test_missing_cwd_bad_records_and_missing_file_do_not_run_git(self):
        self.path.write_text('broken\nnull\n[]\n{"cwd":""}\n{"cwd":"relative"}\n')
        self.assertIsNone(git.info(self.path))
        self.assertIsNone(git.info(Path(self.tmp.name) / "missing"))
        self.assertIsNone(git.info(None))
        self.run.assert_not_called()

    def big(self, path, first, tail=600 * 1024):
        """首行 + 填充到超出尾部窗口：模拟「cwd 只写在首行、尾部读不到」的真实 pi 记录。"""
        filler = json.dumps({"type": "message", "message": {"role": "assistant"}})
        body = [filler] * (tail // (len(filler) + 1) + 1)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(first) + "\n" + "\n".join(body) + "\n", encoding="utf-8")
        self.assertGreater(Path(path).stat().st_size, 512 * 1024)
        return Path(path)

    def test_pi_session_reads_cwd_from_first_line(self):
        """pi 的 cwd 只在首行 session 记录里；尾部读不到时按路径形状认 pi 文件并回落首行。"""
        path = self.big(Path(self.tmp.name) / "--Users-x-proj--" / "1794417698347_sid.jsonl",
                        {"type": "session", "cwd": "/pi/repo"})
        self.result("main", "")
        self.assertEqual(git._cwd(path), "/pi/repo")
        self.assertEqual(git.info(path)["text"], "main")
        self.assertEqual(self.run.call_args.kwargs["cwd"], "/pi/repo")

    def test_first_line_cwd_is_ignored_for_other_agents(self):
        """非 pi 路径形状不读首行：Claude/Codex 行为与本线之前一致，尾部读不到就是读不到。"""
        path = self.big(Path(self.tmp.name) / "plain" / "transcript.jsonl",
                        {"type": "session", "cwd": "/first/line"})
        self.assertIsNone(git._cwd(path))
        self.assertIsNone(git.info(path))
        self.run.assert_not_called()

    def test_pi_first_line_fallback_is_shared_by_evidence(self):
        """evidence 与 _cwd 同一套判定：pi 首行给 cwd，路径仍按同一批尾部行推断。"""
        path = Path(self.tmp.name) / "--repo--" / "t_sid.jsonl"
        self.big(path, {"type": "session", "cwd": "/pi/repo"})
        call = {"type": "message", "message": {"role": "assistant", "content": [
            {"type": "toolCall", "name": "write", "arguments": {"path": "/pi/repo/a.py"}, "id": "c1"}]}}
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(call) + "\n")
        cwd, strong, weak = git.evidence(path)
        self.assertEqual(cwd, "/pi/repo")
        self.assertEqual([p for p, _ in strong], ["/pi/repo/a.py"])

    def test_cwd_cache_shared_by_transcripts_and_expires_after_ten_seconds(self):
        first = git.info(self.path)
        other = Path(self.tmp.name) / "other.jsonl"
        other.write_text('{"cwd":"/repo"}\n')
        self.clock.return_value = 109.9
        self.assertEqual(git.info(other), first)
        self.assertEqual(self.run.call_count, 4)
        self.clock.return_value = 110
        self.result("changed", " M file\n")
        with mock.patch.object(git.threading, "Thread") as thread:
            self.assertEqual(git.info(other), first)  # 过期先给旧值。
            thread.call_args.kwargs["target"](*thread.call_args.kwargs["args"])
        self.assertEqual(git.info(other)["text"], "changed* !1")
        self.assertEqual(self.run.call_count, 9)

    def test_concurrent_same_cwd_uses_one_query_group(self):
        ready, release = threading.Barrier(6), threading.Event()
        def run(args, **kwargs):
            if args[1] == "status":
                release.wait(2)
                return _output(_v2("main"))
            return _output("worktree /repo\0\0" if args[1] == "worktree" else "")
        def poll():
            ready.wait()
            return git.info(self.path)
        self.run.side_effect = run
        with ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(poll) for _ in range(6)]
            release.set()
            self.assertTrue(all(f.result(timeout=3)["text"] == "main" for f in futures))
        self.assertEqual(self.run.call_count, 4)

    def test_transcript_cache_reuses_tail_until_stat_changes(self):
        with mock.patch.object(git, "_tail_lines", wraps=git._tail_lines) as read:
            git.info(self.path)
            git.info(self.path)
            self.assertEqual(read.call_count, 1)
            self.write({"cwd": "/another"})
            self.result("another", "")
            git.info(self.path)
            self.assertEqual(read.call_count, 2)

    def test_non_git_missing_directory_and_timeouts_are_hidden_and_cached(self):
        errors = [subprocess.CalledProcessError(128, ["git"]), FileNotFoundError(),
                  subprocess.TimeoutExpired(["git"], 2)]
        for index, error in enumerate(errors):
            with self.subTest(error=error):
                self.write({"cwd": f"/error/{index}"})
                self.run.side_effect = error
                calls = self.run.call_count
                self.assertIsNone(git.info(self.path))
                self.assertIsNone(git.info(self.path))
                self.assertEqual(self.run.call_count, calls + 1)

    def test_status_failure_or_timeout_hides_entire_result(self):
        for index, error in enumerate([subprocess.CalledProcessError(128, ["git"]), subprocess.TimeoutExpired(["git"], 2)]):
            with self.subTest(error=error):
                self.write({"cwd": f"/status-error/{index}"})
                self.run.side_effect = [error]
                self.assertIsNone(git.info(self.path))
                calls = self.run.call_count
                self.assertIsNone(git.info(self.path))
                self.assertEqual(self.run.call_count, calls)

    def test_invalid_utf8_from_branch_or_status_hides_entire_result(self):
        for index, values in enumerate([[mock.Mock(stdout=b"\xff")],
                                        [mock.Mock(stdout=(_v2("main") + "? ").encode() + b"\xff\0")]]):
            with self.subTest(index=index):
                self.write({"cwd": f"/encoding/{index}"})
                self.run.side_effect = values
                self.assertIsNone(git.info(self.path))

    def test_detached_head_empty_branch_keeps_status(self):
        self.result("", " M file\n")
        out = git.info(self.path)
        self.assertEqual((out["branch"], out["head"], out["detached"]), ("", "a" * 40, True))
        self.assertEqual(out["changed"], 1)
        self.assertEqual(self.run.call_count, 5)


class RealGitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        subprocess.run(["git", "init", "--initial-branch=main", str(self.repo)],
                       check=True, capture_output=True)

    def test_untracked_directory_lists_and_counts_each_real_file(self):
        directory = self.repo / "新目录"
        directory.mkdir()
        names = ["新目录/one.py", "新目录/二.py"]
        for name in names:
            (self.repo / name).write_text("new")
        out = git._read(str(self.repo))
        self.assertEqual(out["stats"]["untracked"], 2)
        self.assertEqual(set(out["untracked_files"]), set(names))

    def test_real_status_preserves_cr_lf_and_unicode_in_both_groups(self):
        names = ['中文 "引号"\r.py', "new\nline.py"]
        for name in names:
            (self.repo / name).write_text("new")
        self.assertEqual(set(git._read(str(self.repo))["untracked_files"]), set(names))
        subprocess.run(["git", "add", "--", *names], cwd=self.repo, check=True, capture_output=True)
        out = git._read(str(self.repo))
        self.assertEqual(out["changed"], 2)
        self.assertEqual(set(out["changed_files"]), set(names))


if __name__ == "__main__":
    unittest.main()
