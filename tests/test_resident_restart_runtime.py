"""交接和本机接口回归；不会调用真实 herdr 或 Bark。"""
import contextlib
import io
import json
import os
import sys
import tempfile
import itertools
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import ANY, Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))
import resident_restart as restart
from tests import resident_table  # noqa: F401  装上编的三台
import tower_app.features.sessions.resident.resident_restart_identity as identity
import tower_app.features.sessions.resident.resident_restart_runtime as runtime
from tests.test_resident_restart import answer_tasks, registered, sample, write_handoffs


def setUpModule():
    """这些用例的仓库路径是假的（/repo 等）：落点登记一律视为通过，不问本机 Git。"""
    global _REGISTERED
    _REGISTERED = registered()
    _REGISTERED.start()


def tearDownModule():
    _REGISTERED.stop()

class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        write_handoffs(self.directory.name)
        self.system = Mock(root=Path(self.directory.name))
        answer_tasks(self.system)
        self.data = sample()
        self.system.snapshot.return_value = self.data
        self.system.time.return_value = 1000
        self.system.monotonic.side_effect = self.clock()
        # 取 stamp 顺序：previous、循环内判定。
        self.system.started_ns = 0
        self.system.stamp.side_effect = [(1, 10), (2, 20)]
        self.system.valid_handoff.return_value = True
        fresh = deepcopy(self.data["agent"])
        fresh["agent_session"] = {"value": "new-sid"}
        self.system.agent.return_value = fresh
        self.system.verify_started.return_value = fresh
        self.system.verify_awaiting.return_value = True

    @staticmethod
    def clock(step=0):
        """每调用一次走 step 秒，永不耗尽；默认冻结，超时类用例传 step=2。"""
        counter = itertools.count(0, step) if step else None
        return (lambda: next(counter)) if counter else (lambda: 0)

    def test_handoff_before_exit_before_start_before_takeover(self):
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        names = [call[0] for call in self.system.mock_calls]
        self.assertLess(names.index("prompt"), names.index("exit_session"))
        self.assertLess(names.index("exit_session"), names.index("start"))
        self.assertLess(names.index("start"), len(names) - 1)
        prompt = self.system.prompt.call_args_list[0].args[1]
        for text in ("不超过 4000 字符（含路径和 sha）", "覆盖", "用户授权原话照抄",
                     "## 待拍事项", "无"):
            self.assertIn(text, prompt)
        self.assertIn("读 .local/handoff/部署台-接管.md", self.system.prompt.call_args.args[1])

    def test_takeover_from_business_repo_uses_absolute_handoff_and_role(self):
        self.data["agent"]["cwd"] = "/business"
        self.data["process"]["cwd"] = "/business/.claude/worktrees/customer"
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        prompt = self.system.prompt.call_args.args[1]
        self.assertIn(str(Path(self.directory.name) / ".local/handoff/部署台-接管.md"), prompt)
        self.assertIn(str(Path(self.directory.name) / "AGENTS.md"), prompt)

    def test_unchanged_handoff_written_after_start_is_accepted(self):
        # 台在本次启动之后写过一次（如手 touch / 先写书），mtime 不早于运行起点，
        # 之后「内容一致没再写」mtime 也不变 → 仍放行。
        self.system.started_ns = 1_000
        self.system.stamp.side_effect = [(1_500, 10)] * 2000
        self.system.monotonic.side_effect = self.clock(2)
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.exit_session.assert_called_once()
        self.system.start.assert_called_once()

    def test_no_floor_at_all_still_accepts_rewrite(self):
        # 首次运行没有旧文件（previous 为 None）：台新写的文件按 mtime 变化放行。
        self.system.started_ns = 1_000_000_000
        self.system.stamp.side_effect = [None] + [(2_000_000_000, 10)] * 2000
        self.system.monotonic.side_effect = self.clock(0)
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.exit_session.assert_called_once()

    def test_stale_handoff_from_before_floor_times_out(self):
        # 书早于本次启动（隔夜或启动前刚写）：mtime 没变 → 不认，必须台真写一次。
        self.system.started_ns = 1_000_000_000
        self.system.stamp.side_effect = [(10_000, 10)] * 2000
        self.system.monotonic.side_effect = self.clock(2)
        with self.assertRaisesRegex(TimeoutError, "交接超时"):
            restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.exit_session.assert_not_called()
        self.system.start.assert_not_called()

    def test_size_change_without_mtime_change_is_not_rewrite(self):
        # 只比 mtime：别的进程改了大小，且早于交接，不算台重写。
        self.system.started_ns = 1_000_000_000
        self.system.stamp.side_effect = [(10_000, 10)] + [(10_000, 99)] * 2000
        self.system.monotonic.side_effect = self.clock(2)
        with self.assertRaisesRegex(TimeoutError, "交接超时"):
            restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.exit_session.assert_not_called()

    def test_deleted_then_recreated_after_floor_is_accepted(self):
        self.system.started_ns = 1_000_000_000
        self.system.stamp.side_effect = [(10_000, 10)] + [(None)] * 2 + [(2_000_000_000, 10)] * 2000
        self.system.monotonic.side_effect = self.clock(2)
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.exit_session.assert_called_once()

    def test_done_after_handoff_restarts_after_working(self):
        working = deepcopy(self.data)
        working["agent"]["agent_status"] = "working"
        settled = deepcopy(self.data)
        settled["agent"]["agent_status"] = "done"
        settled["modified"] = 1000  # 本轮交接产生的新 transcript 不阻碍完成判据。
        self.system.snapshot.side_effect = [self.data, working, settled]
        self.system.monotonic.side_effect = self.clock()
        self.system.stamp.side_effect = [(1, 10), (1, 10), (2, 20), (2, 20)]
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.exit_session.assert_called_once_with(settled, ANY)
        self.system.start.assert_called_once()

    def test_done_at_initial_handoff_check_is_available(self):
        self.data["agent"]["agent_status"] = "done"
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.exit_session.assert_called_once()

    def test_board_changes_to_awaiting_after_handoff_are_carried_forward(self):
        waiting = deepcopy(self.data)
        waiting["agent"]["agent_status"] = "done"
        waiting["board"]["awaiting"] = "等用户合"
        self.system.snapshot.side_effect = [self.data, waiting]
        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.exit_session.assert_called_once()
        self.assertIn("等用户合", self.system.prompt.call_args.args[1])
        self.system.verify_awaiting.assert_called_once_with(
            self.system.verify_started.return_value, ["等用户合"])

    def test_changed_invalid_handoff_fails_immediately_with_character_count(self):
        with tempfile.TemporaryDirectory() as directory:
            self.system.root = Path(directory)
            handoff = self.system.root / ".local/handoff/部署台-接管.md"
            handoff.parent.mkdir(parents=True)
            for content, reason in (("字" * 6001, "超长"), ("   ", "为空"),
                                     ("在办事项都已写完", "缺少.*待拍事项")):
                with self.subTest(reason=reason):
                    handoff.write_text(content, encoding="utf-8")
                    self.system.started_ns = 10
                    self.system.stamp.side_effect = [(1, 10), (2, 20)]
                    self.system.monotonic.side_effect = self.clock()
                    self.system.valid_handoff.return_value = False
                    with self.assertRaisesRegex(ValueError, f"{reason}.*{len(content)} 字符"):
                        restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
                    self.system.sleep.assert_not_called()
                    self.system.exit_session.assert_not_called()

    def test_identity_change_during_handoff_aborts(self):
        changed = deepcopy(self.data)
        changed["process"]["pid"] = 99
        self.system.snapshot.side_effect = [self.data, changed]
        with self.assertRaisesRegex(ValueError, "身份变化"):
            restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.exit_session.assert_not_called()

    def test_unconfirmed_shutdown_never_starts(self):
        self.system.exit_session.side_effect = TimeoutError("旧进程未退出")
        with self.assertRaises(TimeoutError):
            restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.system.start.assert_not_called()

    def test_unchanged_new_session_never_gets_takeover(self):
        self.system.verify_started.side_effect = ValueError("未确认新会话身份")
        with self.assertRaisesRegex(ValueError, "新会话身份"):
            restart.restart_one(self.system, restart.RESIDENTS[0], self.data)
        self.assertEqual(self.system.prompt.call_count, 1)


    def test_live_skips_record_and_bark_each_resident(self):
        self.system.snapshot.side_effect = ValueError("未知状态")
        with contextlib.redirect_stdout(io.StringIO()):
            restart.run(self.system)
        self.assertEqual(self.system.record.call_count, len(restart.RESIDENTS))
        self.assertEqual(self.system.bark.call_count, len(restart.RESIDENTS))
        self.system.prompt.assert_not_called()

class IdentifierTests(unittest.TestCase):
    """标识解析：精确名优先，稳定前缀只认 -数字 后缀，0/多命中失败关闭。"""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.system = runtime.System(Path(self.directory.name))

    def agent(self, name):
        return {"name": name, "agent": "claude", "pane_id": "w9:p8R",
                "agent_session": {"value": "sid-" + name}}

    def test_handoff_prompt_goes_to_resolved_actual_name(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        write_handoffs(directory.name)
        system = Mock(root=Path(directory.name))
        data = sample()
        data["agent"]["name"] = "herdr-module-subset-3"
        resolved = deepcopy(data)
        system.snapshot.return_value = resolved
        system.time.return_value = 1000
        system.monotonic.return_value = 0
        system.stamp.side_effect = [None, (1, 1)]
        system.valid_handoff.return_value = True
        fresh = deepcopy(data["agent"])
        fresh["agent_session"] = {"value": "new-sid"}
        system.verify_started.return_value = fresh
        system.verify_awaiting.return_value = True
        answer_tasks(system)
        resident = ("单部署多用户", "herdr-module-subset", "w9:p8R", "sonnet", "high")
        restart.restart_one(system, resident, resolved)
        self.assertEqual(system.prompt.call_args_list[0].args[0],
                         "herdr-module-subset-3")

    def test_snapshot_uses_resolved_name_for_downstream_calls(self):
        actual = self.agent("herdr-module-subset-3")
        actual["cwd"] = str(self.directory.name)
        process = {"pid": 42, "cwd": str(self.directory.name), "argv": ["claude"]}
        root = Path(self.directory.name)
        board = root / ".local/board-status"
        board.mkdir(parents=True)
        (root / "t.jsonl").write_text("{}")
        (board / "sid-herdr-module-subset-3.json").write_text(json.dumps({
            "session_id": "sid-herdr-module-subset-3", "state": "待命", "awaiting": "无",
            "transcript": str(root / "t.jsonl")}))
        self.system.call = Mock(side_effect=[
            {"agents": [actual]}, {"agent": actual},
            {"process_info": {"foreground_processes": [process]}}])
        resident = ("单部署多用户", "herdr-module-subset", "w9:p8R", "sonnet", "high")
        data = self.system.snapshot(resident)
        self.assertEqual(data["agent"]["name"], "herdr-module-subset-3")
        self.assertEqual([c.args[:2] for c in self.system.call.call_args_list],
                         [("agent", "list"), ("agent", "get"),
                          ("pane", "process-info")])

    def test_error_code_is_length_and_charset_limited(self):
        cases = (("agent_not_found", "agent_not_found"),
                 ("bad code", None), ("x" * 41, None), ("", None))
        for code, expected in cases:
            with self.subTest(code=code[:12]):
                stderr = json.dumps({"error": {"code": code}})
                self.assertEqual(runtime.error_code("", stderr), expected)

    def test_failed_call_keeps_code_but_never_the_raw_streams(self):
        completed = Mock(returncode=1, stdout='{"error":{"code":"agent_not_found"}}',
                         stderr="token=SECRET prompt=do-not-log")
        with patch.dict(os.environ, {"HERDR_ENV": "1"}), patch.object(
                runtime.subprocess, "run", return_value=completed):
            with self.assertRaises(runtime.HerdrError) as caught:
                self.system.call("agent", "get", "herdr-module-subset")
        message = str(caught.exception)
        self.assertIn("code=agent_not_found", message)
        for secret in ("SECRET", "do-not-log", "token="):
            self.assertNotIn(secret, message)

    def test_identity_module_owns_the_only_suffix_rule(self):
        # 规则只留 identity 一处，runtime 不再保留未使用的 SUFFIX。
        self.assertFalse(hasattr(runtime, "SUFFIX"))
        self.assertIsNone(identity.identifier_pattern("deploy-desk"))
        self.assertTrue(identity.identifier_pattern("herdr-module-subset").fullmatch(
            "herdr-module-subset-3"))

    def test_runtime_module_stays_within_size_budget(self):
        path = Path(runtime.__file__)
        self.assertLessEqual(len(path.read_text(encoding="utf-8").splitlines()), 300)

    def test_screen_markers_never_carry_screen_text(self):
        secret = "token=SECRET prompt=do-not-log"
        self.assertEqual(runtime.screen_markers(
            "Exiting worktree session\n" + secret), ["worktree-keep-frame"])
        self.assertEqual(runtime.screen_markers(
            "Background work is running\n" + secret), ["background-tasks-frame"])
        self.assertEqual(runtime.screen_markers(secret), [])
        self.assertEqual(runtime.screen_markers(Mock()), [])

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.system = runtime.System(self.root)

    def test_snapshot_uses_raw_argv_and_foreground_claude_not_wrapper(self):
        agent = sample()["agent"] | {"agent": "claude"}
        transcript = self.root / "old-sid.jsonl"
        transcript.write_text("{}")
        directory = self.root / ".local/board-status"
        directory.mkdir(parents=True)
        (directory / "old-sid.json").write_text(json.dumps({
            "session_id": "old-sid", "state": "待命", "awaiting": "无",
            "transcript": str(transcript)}))
        claude = sample()["process"]
        wrapper = {"pid": 41, "argv": ["/bin/sh", "-c", "claude ..."]}
        self.system.call = Mock(side_effect=[{"agent": agent}, {
            "process_info": {"foreground_processes": [wrapper, claude]}}])
        data = self.system.snapshot(restart.RESIDENTS[0])
        self.assertEqual(data["process"]["argv"], claude["argv"])
        self.assertEqual(data["modified"], transcript.stat().st_mtime)

    def test_missing_board_fails_closed(self):
        self.system.agent = Mock(return_value=sample()["agent"])
        self.system.process_info = Mock(return_value={
            "foreground_processes": [sample()["process"]]})
        with self.assertRaises(FileNotFoundError):
            self.system.snapshot(restart.RESIDENTS[0])

    def test_unknown_or_relative_cwd_fails_closed_before_board(self):
        for field in ("agent", "process"):
            for cwd in (None, "", "relative/path"):
                with self.subTest(field=field, cwd=cwd):
                    data = sample()
                    data[field]["cwd"] = cwd
                    self.system.agent = Mock(return_value=data["agent"])
                    self.system.claude_process = Mock(return_value=data["process"])
                    with self.assertRaisesRegex(ValueError, "工作目录"):
                        self.system.snapshot(restart.RESIDENTS[0])

    def test_exit_waits_for_shell_and_agent_name_release(self):
        for status in ("idle", "done"):
            with self.subTest(status=status):
                self.check_exit_waits_for_shell_and_agent_name_release(status)

    def check_exit_waits_for_shell_and_agent_name_release(self, status):
        data = sample()
        data["agent"]["agent_status"] = status
        data["process"]["cwd"] = "/repo/.claude/worktrees/resident"
        self.system.agent = Mock(return_value=data["agent"])
        self.system.call = Mock(side_effect=[{}, {"agents": []}])
        self.system.process_info = Mock(return_value={"shell_pid": 1,
            "foreground_process_group_id": 1,
            "foreground_processes": [{"pid": 1, "cwd": "/repo"}]})
        self.system.monotonic = Mock(side_effect=[0, 1, 61])
        with patch.object(self.system, "pid_exists", return_value=False):
            self.system.exit_session(data)
        self.system.call.assert_any_call("agent", "prompt", "deploy-desk", "/exit")

    def test_busy_before_exit_never_receives_exit(self):
        for status in ("working", "busy", "blocked", "unknown"):
            with self.subTest(status=status):
                data = sample()
                data["agent"]["agent_status"] = status
                self.system.agent = Mock(return_value=data["agent"])
                self.system.call = Mock()
                with self.assertRaisesRegex(ValueError, "状态发生变化"):
                    self.system.exit_session(data)
                self.system.call.assert_not_called()

    def test_old_pid_alive_in_background_prevents_restart(self):
        data = sample()
        self.system.agent = Mock(return_value=data["agent"])
        self.system.call = Mock(side_effect=[{}, {"agents": []}, {"agents": []}])
        self.system.process_info = Mock(return_value={"shell_pid": 1,
            "foreground_process_group_id": 1,
            "foreground_processes": [{"pid": 1, "cwd": "/repo"}]})
        self.system.monotonic = Mock(side_effect=[0, 1, 61])
        self.system.sleep = Mock()
        with patch.object(self.system, "pid_exists", return_value=True):
            with self.assertRaises(TimeoutError):
                self.system.exit_session(data)

    def test_changed_shell_cwd_aborts_after_exit(self):
        data = sample()
        self.system.agent = Mock(return_value=data["agent"])
        self.system.call = Mock(side_effect=[{}, {"agents": []}])
        self.system.process_info = Mock(return_value={"shell_pid": 1,
            "foreground_process_group_id": 1,
            "foreground_processes": [{"pid": 1, "cwd": "/other-repo"}]})
        self.system.monotonic = Mock(side_effect=[0, 1, 61])
        with patch.object(self.system, "pid_exists", return_value=False):
            with self.assertRaisesRegex(ValueError, "shell 工作目录"):
                self.system.exit_session(data)

    def test_restart_verifies_actual_worktree_cwd(self):
        data = sample()
        data["process"]["cwd"] = "/repo/.claude/worktrees/resident"
        fresh = deepcopy(data["agent"])
        fresh["agent_session"] = {"value": "new-sid"}
        self.system.agent = Mock(return_value=fresh)
        process = deepcopy(data["process"])
        process["pid"] = 99
        self.system.process_info = Mock(return_value={"foreground_processes": [process]})
        self.assertEqual(self.system.verify_started(data), fresh)
        process["cwd"] = "/other-worktree"
        with self.assertRaisesRegex(ValueError, "工作目录"):
            self.system.verify_started(data)

    def test_agent_retries_empty_session_then_succeeds(self):
        full = {"name": "deploy-desk", "agent": "claude",
                "agent_session": {"value": "sid"}}
        empty = dict(full, agent_session={"value": ""})
        self.system.call = Mock(side_effect=[{"agent": empty}, {"agent": full}])
        self.system.sleep = Mock()
        self.assertEqual(self.system.agent("deploy-desk")["agent_session"]["value"], "sid")
        self.assertEqual(self.system.sleep.call_count, 1)

    def test_agent_gives_up_after_three_empty_sessions(self):
        empty = {"name": "deploy-desk", "agent": "claude", "agent_session": {"value": ""}}
        self.system.call = Mock(return_value={"agent": empty})
        self.system.sleep = Mock()
        with self.assertRaisesRegex(ValueError, "会话 ID 为空"):
            self.system.agent("deploy-desk")
        self.assertEqual(self.system.call.call_count, 3)

    def test_stamp_returns_nanosecond_mtime_and_none_when_missing(self):
        path = self.root / "handoff.md"
        path.write_text("x", encoding="utf-8")
        stamp = self.system.stamp(path)
        self.assertEqual(stamp[0], path.stat().st_mtime_ns)
        self.assertIsNone(self.system.stamp(self.root / "missing.md"))

    def test_real_call_only_mock_subprocess_and_herdr_guard(self):
        completed = Mock(returncode=0, stdout='{"result":{"agents":[]}}')
        with patch.dict(os.environ, {"HERDR_ENV": "1"}), patch.object(
                runtime.subprocess, "run", return_value=completed) as command:
            self.assertEqual(self.system.call("agent", "list"), {"agents": []})
            self.assertEqual(command.call_args.args[0], ["herdr", "agent", "list"])
        with patch.dict(os.environ, {"HERDR_ENV": "0"}), patch.object(
                runtime.subprocess, "run") as command:
            with self.assertRaises(ValueError):
                self.system.call("agent", "list")
            command.assert_not_called()

    def test_handoff_must_be_nonempty_and_limited(self):
        handoff = self.root / "handoff.md"
        header = "## 待拍事项\n无\n"
        cases = [("", False), ("   ", False), ("接手", False), (header, True)]
        cases += [(header + "字" * (size - len(header)), valid)
                  for size, valid in ((2018, True), (2522, True), (2373, True),
                                      (6000, True), (6001, False))]
        cases += [("说明里提到 ## 待拍事项，不是标题", False)]
        for content, valid in cases:
            handoff.write_text(content, encoding="utf-8")
            self.assertEqual(self.system.valid_handoff(handoff), valid)

    def test_log_and_bark_use_requested_repo(self):
        self.system.record("部署台", "跳过", "忙碌\n下一行")
        lines = (self.root / ".local/resident-restart.log").read_text().splitlines()
        self.assertEqual(len(lines), 1)
        with patch("tg_bark.bark_notify") as bark:
            self.system.bark("重启", "跳过")
            bark.assert_called_once_with("重启", "跳过", "resident")

if __name__ == "__main__":
    unittest.main()
