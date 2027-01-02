"""闲置 Codex pane 清理测试；herdr 全部 mock，不关闭真实 pane。"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

_p = pathlib.Path(__file__).resolve().parents[1] / "tower_plugins/ai_codex/close_idle.py"
_spec = importlib.util.spec_from_file_location("close_idle_codex", _p)
close_idle_codex = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(close_idle_codex)


class TestCloseIdleCodex(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.cwd = str(pathlib.Path(self.directory.name) / "deleted-worktree")

    def pane(self, pane_id="w1:p1", **changes):
        return dict(agent="codex", agent_status="idle", cwd=self.cwd,
                    pane_id=pane_id, label="已合并") | changes

    def listed(self, panes):
        return subprocess.CompletedProcess([], 0, json.dumps({"result": {"panes": panes}}), "")

    def invoke(self, argv=None, *, panes=None, effects=None, env=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        environment = {"HERDR_BIN_PATH": "/mock/herdr", "HERDR_PANE_ID": ""}
        environment.update(env or {})
        with mock.patch.dict(os.environ, environment), \
                mock.patch.object(close_idle_codex.subprocess, "run") as run, \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            if effects is None:
                run.return_value = self.listed(panes if panes is not None else [self.pane()])
            else:
                run.side_effect = effects
            code = close_idle_codex.main(argv or [])
        return code, stdout.getvalue(), stderr.getvalue(), run

    def test_idle_and_done_with_deleted_cwd_match(self):
        panes = [self.pane(), self.pane("w1:p2", agent_status="done")]
        self.assertEqual(close_idle_codex.find_idle_codex(panes, ""), panes)

    def test_excludes_live_non_codex_busy_and_empty_cwd(self):
        variants = [dict(cwd=self.directory.name), dict(agent="claude"),
                    dict(agent="Codex"), dict(agent_status="working"),
                    dict(agent_status="unknown"), dict(agent_status="blocked"),
                    dict(cwd=""), dict(cwd=None)]
        for changes in variants:
            with self.subTest(changes=changes):
                self.assertEqual(close_idle_codex.find_idle_codex([self.pane(**changes)], ""), [])
        for missing in ("agent", "cwd", "agent_status"):
            with self.subTest(missing=missing):
                pane = self.pane()
                del pane[missing]
                self.assertEqual(close_idle_codex.find_idle_codex([pane], ""), [])

    def test_excludes_own_pane(self):
        self.assertEqual(close_idle_codex.find_idle_codex([self.pane()], "w1:p1"), [])

    def test_dry_run_lists_candidates_and_calls_only_list(self):
        code, stdout, stderr, run = self.invoke()
        self.assertEqual(code, 0)
        self.assertEqual(stderr, "")
        self.assertIn(f"w1:p1\tidle\t已合并\t{self.cwd}", stdout)
        self.assertIn("共 1 个（dry-run，加 --apply 才关）", stdout)
        self.assertEqual([call.args[0] for call in run.call_args_list], [["/mock/herdr", "pane", "list"]])

    def test_label_is_optional(self):
        pane = self.pane()
        del pane["label"]
        code, stdout, _, _ = self.invoke(panes=[pane])
        self.assertEqual(code, 0)
        self.assertIn(f"w1:p1\tidle\t\t{self.cwd}", stdout)

    def test_empty_list_is_successful_and_does_not_close(self):
        for argv in ([], ["--apply"]):
            with self.subTest(argv=argv):
                code, stdout, _, run = self.invoke(argv, panes=[])
                self.assertEqual(code, 0)
                self.assertIn("没有可关的 Codex pane", stdout)
                self.assertEqual(run.call_count, 1)

    def test_apply_closes_each_candidate(self):
        panes = [self.pane(), self.pane("w1:p2", agent_status="done")]
        ok = subprocess.CompletedProcess([], 0, "", "")
        code, stdout, _, run = self.invoke(["--apply"], effects=[self.listed(panes), ok, ok])
        self.assertEqual(code, 0)
        self.assertEqual([call.args[0] for call in run.call_args_list], [
            ["/mock/herdr", "pane", "list"],
            ["/mock/herdr", "pane", "close", "w1:p1"],
            ["/mock/herdr", "pane", "close", "w1:p2"],
        ])
        for pane in panes:
            self.assertIn(pane["pane_id"], stdout)

    def test_close_failure_or_exception_continues(self):
        failures = [subprocess.CompletedProcess([], 1, "", "close failed"),
                    subprocess.TimeoutExpired("herdr", 10), OSError("cannot execute")]
        for failure in failures:
            with self.subTest(failure=failure):
                panes = [self.pane(), self.pane("w1:p2")]
                ok = subprocess.CompletedProcess([], 0, "", "")
                code, stdout, stderr, run = self.invoke(
                    ["--apply"], effects=[self.listed(panes), failure, ok])
                self.assertEqual(code, 1)
                self.assertEqual(run.call_count, 3)
                self.assertEqual(run.call_args.args[0], ["/mock/herdr", "pane", "close", "w1:p2"])
                self.assertIn("w1:p1", stdout + stderr)
                self.assertIn("w1:p2", stdout)

    def test_list_failure_or_malformed_response_never_closes(self):
        failures = [subprocess.CompletedProcess([], 1, "", "list failed"),
                    subprocess.TimeoutExpired("herdr", 10), OSError("cannot execute")]
        malformed = ["bad json", "{}", '{"result": {}}', '{"result": []}',
                     '{"result": {"panes": null}}', '{"result": {"panes": {}}}',
                     '{"result": {"panes": "invalid"}}']
        failures.extend(subprocess.CompletedProcess([], 0, value, "") for value in malformed)
        for failure in failures:
            with self.subTest(failure=failure):
                code, _, stderr, run = self.invoke(["--apply"], effects=[failure])
                self.assertEqual(code, 2)
                self.assertTrue(stderr.strip())
                self.assertEqual(run.call_count, 1)

    def test_environment_is_read_at_main_call_time(self):
        for binary in ("/mock/first-herdr", "/mock/second-herdr"):
            with self.subTest(binary=binary):
                code, _, _, run = self.invoke(["--apply"], env={
                    "HERDR_BIN_PATH": binary, "HERDR_PANE_ID": "w1:p1"})
                self.assertEqual(code, 0)
                self.assertEqual([call.args[0] for call in run.call_args_list], [[binary, "pane", "list"]])

    def test_default_herdr_path(self):
        with mock.patch.dict(os.environ), mock.patch.object(close_idle_codex.subprocess, "run") as run, \
                contextlib.redirect_stdout(io.StringIO()):
            os.environ.pop("HERDR_BIN_PATH", None)
            run.return_value = self.listed([])
            self.assertEqual(close_idle_codex.main([]), 0)
        self.assertEqual(run.call_args.args[0], [os.path.expanduser("~/.local/bin/herdr"), "pane", "list"])


if __name__ == "__main__":
    unittest.main()
