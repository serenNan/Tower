"""Codex 完成守望测试；外部进程、信号与 herdr 全部 mock。"""
import contextlib
import importlib.util
import io
import json
import os
import pathlib
import signal
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

_p = pathlib.Path(__file__).resolve().parents[1] / "tower_plugins/ai_codex/done_watch.py"
_spec = importlib.util.spec_from_file_location("codex_done_watch", _p)
watch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(watch)

class TestCodexDoneWatch(unittest.TestCase):
    command = 'herdr agent prompt worker "任务"'
    name, pane = "worker", "w3J:p5F"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = pathlib.Path(directory.name)
        self.pidfile = self.directory / "codex-done-watch/worker.pid"

    def response(self, **changes):
        agent = dict(agent="codex", name=self.name, pane_id=self.pane, agent_status="done")
        return json.dumps({"result": {"type": "agent_prompted", "agent": agent | changes}})

    def result(self, status="working", agent="codex"):
        body = {"result": {"agent": dict(agent=agent, name=self.name,
                                              pane_id=self.pane, agent_status=status)}}
        return subprocess.CompletedProcess([], 0, json.dumps(body), "")

    def error(self, code):
        return subprocess.CompletedProcess([], 1, json.dumps({"error": {"code": code}}), "")

    def invoke(self, effects=None, command=None, response=None):
        payload = {"tool_input": {"command": command if command is not None else self.command},
                   "tool_response": response if response is not None else self.response()}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"TMPDIR": str(self.directory), "HERDR_BIN_PATH": "/mock/herdr"}), \
                mock.patch.object(watch.sys, "stdin", io.StringIO(json.dumps(payload))), \
                mock.patch.object(watch.subprocess, "run") as run, \
                mock.patch.object(watch.signal, "signal") as signals, \
                mock.patch.object(watch.os, "kill") as kill, \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            run.side_effect = effects if effects is not None else [
                self.result(), self.result("done")]
            try:
                code = watch.main()
            except SystemExit as exc:
                code = exc.code
        self.assertEqual(out.getvalue(), "")
        return code, err.getvalue(), run, kill, signals

    def test_normal_waits_then_wakes_on_stderr(self):
        code, err, run, _, _ = self.invoke()
        self.assertEqual(code, 2)
        self.assertIn(self.pane, err)
        self.assertIn("herdr pane read", err)
        waits = [call.args[0] for call in run.call_args_list if "wait" in call.args[0]]
        self.assertEqual(waits, [
            ["/mock/herdr", "agent", "wait", self.name, "--until", "working", "--timeout", "20000"],
            ["/mock/herdr", "agent", "wait", self.name, "--until", "idle", "--until", "done",
             "--until", "blocked", "--timeout", "3600000"],
        ])
        for call in run.call_args_list:
            self.assertTrue(call.kwargs["capture_output"])
            self.assertTrue(call.kwargs["text"])
            self.assertGreater(call.kwargs["timeout"], 0)
        self.assertFalse(self.pidfile.exists())

    def test_unrelated_wait_claude_and_variable_commands_are_silent(self):
        cases = [("echo hi", self.response()),
                 (self.command + " --wait", self.response()),
                 (self.command, self.response(agent="claude")),
                 ('herdr agent prompt "$VAR" "任务"', "no JSON"),
                 ('herdr agent prompt "$(cat name)" "任务"', "no JSON")]
        for command, response in cases:
            with self.subTest(command=command, response=response):
                code, err, run, kill, _ = self.invoke(command=command, response=response, effects=[])
                self.assertEqual((code, err), (0, ""))
                run.assert_not_called()
                kill.assert_not_called()

    def test_parse_response_json_and_stdout_object(self):
        for response in (self.response(), {"stdout": self.response()}):
            with self.subTest(response=response):
                self.assertEqual(watch.parse_prompted(self.command, response), (self.name, self.pane))
        self.assertIsNone(watch.parse_prompted(self.command,
                          json.dumps({"result": {"type": "agent_created"}})))

    def test_shell_prefix_and_quoted_fallback_name(self):
        commands = ['echo ready && herdr agent prompt "worker" "$(cat task)"',
                    'FOO=1 herdr   agent prompt worker "任务"',
                    'echo ready; herdr agent prompt \'worker\' "任务"']
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(watch.parse_prompted(command, "no JSON"), (self.name, ""))

    def test_partial_prompted_response_falls_back_to_command(self):
        for agent in ({"agent": "codex", "pane_id": self.pane}, "invalid", None):
            with self.subTest(agent=agent):
                response = json.dumps({"result": {"type": "agent_prompted", "agent": agent}})
                self.assertEqual(watch.parse_prompted(self.command, response), (self.name, ""))

    def test_interrupt_immediately_after_pid_write_cleans_own_file(self):
        write = pathlib.Path.write_text

        def interrupted(path, data, *args, **kwargs):
            result = write(path, data, *args, **kwargs)
            if path.suffix == ".pid":
                raise SystemExit(0)
            return result

        with mock.patch.object(pathlib.Path, "write_text", interrupted):
            code, err, run, _, _ = self.invoke(effects=[])
        self.assertEqual((code, err), (0, ""))
        run.assert_not_called()
        self.assertFalse(self.pidfile.exists())

    def test_concurrent_contexts_preserve_successor_until_it_exits(self):
        claimed = [threading.Event(), threading.Event()]
        release = [threading.Event(), threading.Event()]
        errors = []

        def worker(index):
            try:
                with watch.watch_pid(self.name):
                    claimed[index].set()
                    if not release[index].wait(5):
                        raise TimeoutError("test release was not signaled")
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(index,), name=str(pid))
                   for index, pid in enumerate((101, 202))]
        ps = subprocess.CompletedProcess([], 0, "python3 codex_done_watch.py", "")
        with mock.patch.dict(os.environ, {"TMPDIR": str(self.directory)}), \
                mock.patch.object(watch.os, "getpid", side_effect=lambda: int(threading.current_thread().name)), \
                mock.patch.object(watch.os, "kill") as kill, \
                mock.patch.object(watch.subprocess, "run", return_value=ps):
            try:
                threads[0].start()
                self.assertTrue(claimed[0].wait(5), errors)
                threads[1].start()
                self.assertTrue(claimed[1].wait(5), errors)
                self.assertEqual(self.pidfile.read_text(), "202")
                release[0].set()
                threads[0].join(5)
                self.assertFalse(threads[0].is_alive())
                self.assertEqual(self.pidfile.read_text(), "202")
                release[1].set()
                threads[1].join(5)
                self.assertFalse(self.pidfile.exists())
                kill.assert_called_once_with(101, signal.SIGTERM)
            finally:
                for event in release:
                    event.set()
                for thread in threads:
                    if thread.ident is not None:
                        thread.join(5)
        self.assertFalse(errors)

    def test_fallback_checks_agent_type_before_waiting(self):
        code, err, run, _, _ = self.invoke(response="no JSON", effects=[self.result(agent="claude")])
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0], ["/mock/herdr", "agent", "get", self.name])

    def test_fallback_codex_gets_pane_then_waits(self):
        code, err, run, _, _ = self.invoke(response="no JSON", effects=[
            self.result(), self.result(), self.result("done")])
        self.assertEqual(code, 2)
        self.assertIn(self.pane, err)
        self.assertEqual(run.call_args_list[0].args[0], ["/mock/herdr", "agent", "get", self.name])

    def test_idle_and_blocked_messages(self):
        for status in ("idle", "blocked"):
            with self.subTest(status=status):
                code, err, _, _, _ = self.invoke(effects=[self.result(), self.result(status)])
                self.assertEqual(code, 2)
                self.assertIn(self.pane, err)
                if status == "blocked":
                    self.assertIn("卡在", err)
                    self.assertIn("blocked", err)
                    self.assertNotIn("已完成", err)
                else:
                    self.assertIn("已完成", err)

    def test_start_timeout_rechecks_status_before_waking(self):
        code, err, run, _, _ = self.invoke(effects=[self.error("timeout"), self.result("idle")])
        self.assertEqual(code, 2)
        self.assertIn("20 秒", err)
        self.assertIn("working", err)
        self.assertEqual(run.call_args.args[0], ["/mock/herdr", "agent", "get", self.name])
        self.assertEqual(run.call_count, 2)

    def test_start_timeout_but_now_working_continues(self):
        code, err, run, _, _ = self.invoke(effects=[self.error("timeout"),
                                                 self.result("working"), self.result("done")])
        self.assertEqual(code, 2)
        self.assertIn("已完成", err)
        self.assertEqual(run.call_count, 3)

    def test_hour_timeout_reports_current_status(self):
        code, err, run, _, _ = self.invoke(effects=[self.result(),
                                                 self.error("timeout"), self.result("working")])
        self.assertEqual(code, 2)
        self.assertIn("1 小时", err)
        self.assertIn("working", err)
        self.assertEqual(run.call_args.args[0], ["/mock/herdr", "agent", "get", self.name])

    def test_herdr_errors_and_process_failures_wake_and_cleanup(self):
        failures = [self.error("agent_not_found"), self.error("permission_denied"),
                    subprocess.CompletedProcess([], 0, "not json", ""),
                    OSError("cannot execute"), subprocess.TimeoutExpired("herdr", 25)]
        for failure in failures:
            with self.subTest(failure=failure):
                code, err, _, _, _ = self.invoke(effects=[failure])
                self.assertEqual(code, 2)
                self.assertTrue(err.strip())
                self.assertFalse(self.pidfile.exists())

    def test_agent_not_found_during_either_wait_wakes(self):
        for effects in ([self.error("agent_not_found")],
                        [self.result(), self.error("agent_not_found")]):
            with self.subTest(effects=effects):
                code, err, _, _, _ = self.invoke(effects=effects)
                self.assertEqual(code, 2)
                self.assertIn("agent_not_found", err)

    def test_old_pid_is_killed_only_when_command_matches(self):
        old_pid = os.getpid() + 10000
        for command in ("python3 codex_done_watch.py", "python3 unrelated.py", ""):
            with self.subTest(command=command):
                self.pidfile.parent.mkdir(exist_ok=True)
                self.pidfile.write_text(str(old_pid))
                ps = subprocess.CompletedProcess([], 0 if command else 1, command, "")
                calls = []

                def execute(args, **kwargs):
                    calls.append(args)
                    if args[0] == "ps":
                        return ps
                    if "get" in args or "working" in args:
                        return self.result()
                    return self.result("done")

                code, _, _, kill, _ = self.invoke(effects=execute)
                self.assertEqual(code, 2)
                self.assertIn(["ps", "-p", str(old_pid), "-o", "command="], calls)
                if "codex_done_watch.py" in command:
                    kill.assert_called_once_with(old_pid, signal.SIGTERM)
                else:
                    kill.assert_not_called()
                self.assertFalse(self.pidfile.exists())

    def test_corrupt_pid_is_ignored(self):
        self.pidfile.parent.mkdir()
        self.pidfile.write_text("not a pid")
        code, _, run, kill, _ = self.invoke()
        self.assertEqual(code, 2)
        kill.assert_not_called()
        self.assertFalse(any(call.args[0][0] == "ps" for call in run.call_args_list))
        self.assertFalse(self.pidfile.exists())

    def test_cleanup_does_not_remove_successor_pid(self):
        def execute(args, **kwargs):
            if "get" in args or "working" in args:
                return self.result()
            self.pidfile.write_text(str(os.getpid() + 10000))
            return self.result("done")

        code, _, _, _, _ = self.invoke(effects=execute)
        self.assertEqual(code, 2)
        self.assertEqual(self.pidfile.read_text(), str(os.getpid() + 10000))

    def test_sigterm_exits_silently_and_cleans_own_pid(self):
        count = 0

        def execute(args, **kwargs):
            nonlocal count
            count += 1
            if count == 2:
                watch.stop(signal.SIGTERM, None)
            return self.result()

        code, err, _, _, registered = self.invoke(effects=execute)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(any(call.args[0] == signal.SIGTERM for call in registered.call_args_list))
        self.assertFalse(self.pidfile.exists())

if __name__ == "__main__":
    unittest.main()
