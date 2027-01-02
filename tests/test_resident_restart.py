"""常驻台筛选、参数保留与 dry-run；所有 herdr/Bark 接口使用 mock。"""
import contextlib
import io
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))
import resident_restart as restart
from tests import resident_table  # noqa: F401  装上编的三台


# 落点登记替身：假定任何解析出来的落点都已登记（真校验只留在 target 用例里）。
class AnyRegistered:
    """落点登记替身：一切解析出来的落点都算已登记。"""

    def __contains__(self, _path):
        return True


def registered():
    """绕开真 Git：常驻台其余用例的假路径（/repo 等）不该去问本机 git worktree 列表。"""
    return patch("tower_app.features.sessions.resident.resident_restart_target.registered",
                 return_value=AnyRegistered())


def setUpModule():
    """这些用例的仓库路径是假的（/repo 等）：落点登记一律视为通过，不问本机 Git。"""
    global _REGISTERED
    _REGISTERED = registered()
    _REGISTERED.start()


def tearDownModule():
    _REGISTERED.stop()


def sample(now=1000):
    return {
        "agent": {"name": "deploy-desk", "pane_id": "w9:p39",
                  "agent_status": "idle", "agent_session": {"value": "old-sid"},
                  "cwd": "/repo", "interactive_ready": True},
        "process": {"pid": 42, "cwd": "/repo", "argv": [
            "claude", "--model", "opus", "--effort", "medium",
            "--settings", '{"env":{"CLAUDE_CODE_AUTO_COMPACT_WINDOW":"300000"}}',
            "--worktree", "resident", "-n", "部署台", "--resume", "old-sid"]},
        "board": {"state": "待命", "awaiting": "无"}, "modified": now - 301,
    }


TASKS_DOC = ("# 接管\n\n## 待拍事项\n无\n\n## 定时任务\n"
             "- 每天 08:10（Asia/Shanghai）· 审日报 · 定时巡检\n")
TASKS_REBUILT = "## 定时任务\n- 每天 08:10（Asia/Shanghai）· 审日报 · 定时巡检\n"


def write_handoffs(root):
    """给三个常驻台各写一份带「## 定时任务」段的交接书；没有清单就不许换代。"""
    for resident in restart.RESIDENTS:
        path = Path(root) / ".local/handoff" / f"{resident[0]}-接管.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(TASKS_DOC, encoding="utf-8")


def answer_tasks(system):
    """新会话收到接手提示就把重列清单写盘：交接链的写盘侧，替代真会话。"""
    def prompt(name, text):
        if "3) 重建完" not in text:
            return
        tail = text.split("写进 ", 1)[1]
        Path(tail.split("（", 1)[0].strip()).write_text(TASKS_REBUILT, encoding="utf-8")
    system.prompt.side_effect = prompt


class PlanTests(unittest.TestCase):
    def test_each_skip_condition(self):
        cases = [("agent", "agent_status", status, "herdr")
                 for status in ("working", "busy", "blocked", "unknown")]
        for section, key, value, reason in cases:
            with self.subTest(value=value):
                data = sample()
                data[section][key] = value
                self.assertIn(reason, restart.skip_reason(data, 1000))

    def test_idle_and_done_are_both_available(self):
        for status in ("idle", "done"):
            with self.subTest(status=status):
                data = sample()
                data["agent"]["agent_status"] = status
                self.assertEqual(restart.skip_reason(data, 1000), "")

    def test_recent_transcript_including_boundary(self):
        for status in ("idle", "done"):
            for modified in (700, 999, 1001):
                data = sample()
                data["agent"]["agent_status"] = status
                data["modified"] = modified
                self.assertIn("transcript", restart.skip_reason(data, 1000))

    def test_empty_or_no_awaiting_allows_plan(self):
        for state in ("待命", "待合", "卡住"):
            for awaiting in ("", "无", " 无 ", "等用户批准合并"):
                with self.subTest(state=state, awaiting=awaiting):
                    data = sample()
                    data["board"].update(state=state, awaiting=awaiting)
                    self.assertEqual(restart.skip_reason(data, 1000), "")

    def test_new_command_preserves_parameter_boundaries(self):
        data = sample()
        command = restart.start_command(data)
        self.assertEqual(command[:8], ["herdr", "agent", "start", "deploy-desk",
                                      "--kind", "claude", "--pane", "w9:p39"])
        args = command[9:]
        self.assertEqual(args[args.index("--model") + 1], "sonnet")
        self.assertNotIn("opus", args)
        self.assertNotIn("--resume", args)
        self.assertNotIn("old-sid", args)
        for flag in ("--effort", "--settings", "--worktree", "-n"):
            old = data["process"]["argv"]
            self.assertEqual(args[args.index(flag) + 1], old[old.index(flag) + 1])

    def test_resume_equals_continue_and_session_id_removed(self):
        data = sample()
        data["process"]["argv"] = ["claude", "--model=opus", "--resume=abc",
                                      "--continue", "--session-id", "same-id", "-n", "部署台"]
        command = restart.start_command(data)
        self.assertNotIn("--resume=abc", command)
        self.assertNotIn("--continue", command)
        self.assertNotIn("same-id", command)
        self.assertEqual(command[-2:], ["--model", "sonnet"])

    def test_module_subset_starts_opus_medium_without_duplicate_effort(self):
        resident = next(r for r in restart.RESIDENTS if r[0] == "单部署多用户")
        data = sample()
        argv = data["process"]["argv"]
        argv[argv.index("--effort") + 1] = "low"
        command = restart.start_command(data, *resident[3:])
        args = command[9:]
        self.assertEqual(args[args.index("--model") + 1], "opus")
        self.assertEqual(args.count("--effort"), 1)
        self.assertEqual(args[args.index("--effort") + 1], "medium")

    def test_residents_come_from_this_machine_only(self):
        """名单只在本机文件里：没有就什么都不重启，写坏了要报错，代码里不留兜底。"""
        file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "residents.json"
        self.enterContext(patch.dict(os.environ, {"TOWER_RESIDENTS_FILE": str(file)}))
        self.enterContext(patch.object(restart, "RESIDENTS", ()))
        system, out = Mock(), io.StringIO()
        with contextlib.redirect_stdout(out):
            restart.run(system)
        self.assertEqual(system.mock_calls, [])
        self.assertIn("没配常驻台", out.getvalue())
        file.write_text('[["甲台", "desk-a", "w1:p1", "sonnet", null]]', encoding="utf-8")
        self.assertEqual(restart.residents(), (("甲台", "desk-a", "w1:p1", "sonnet", None),))
        for broken in ("{", "{}", '[["甲台"]]', '[["甲台", "", "w1:p1", "sonnet", "high"]]', '[["甲台", "desk-a", "w1:p1", "sonnet", 3]]'):
            file.write_text(broken, encoding="utf-8")
            system = Mock()
            with self.assertRaisesRegex(ValueError, "residents.json", msg=broken):
                restart.run(system)
            self.assertEqual((system.record.call_count, system.bark.call_count, system.snapshot.call_count), (1, 1, 0), broken)
        file.write_text('[["乙台", "desk-b", "w1:p2", "opus", "high"]]', encoding="utf-8")
        with patch.dict(os.environ, {"TOWER_LOCAL_ENV": str(file.with_name("tower.env"))}):   # 默认跟 tower.env 放一起
            del os.environ["TOWER_RESIDENTS_FILE"]
            self.assertEqual(restart.residents()[0][0], "乙台")

    def test_subset_and_daily_use_moving_identifiers(self):
        moving = [resident[1] for resident in restart.RESIDENTS
                  if restart.identifier_pattern(resident[1])]
        self.assertEqual(moving, ["herdr-module-subset", "herdr-daily-desk"])
        self.assertIsNone(restart.identifier_pattern("deploy-desk"))

    def test_identifier_only_accepts_numeric_suffix(self):
        pattern = restart.identifier_pattern("herdr-module-subset")
        for name, hit in (("herdr-module-subset", True),
                          ("herdr-module-subset-3", True),
                          ("herdr-module-subset-backup", False),
                          ("herdr-module-subset-b", False),
                          ("herdr-module-subset-3x", False),
                          ("xherdr-module-subset-3", False)):
            with self.subTest(name=name):
                self.assertEqual(bool(pattern and pattern.fullmatch(name)), hit)

    def test_settings_and_worktree_equals_preserved_with_same_agent_name(self):
        data = sample()
        data["agent"]["name"] = "herdr-module-subset-2"
        settings = '{"env":{"CLAUDE_CODE_AUTO_COMPACT_WINDOW":"300000"}}'
        data["process"]["argv"] = ["claude", "--settings=" + settings,
                                      "--worktree=demo-ms", "--effort=low"]
        command = restart.start_command(data, "opus", "medium")
        self.assertEqual(command[3], "herdr-module-subset-2")
        self.assertEqual(command[command.index("--settings") + 1], settings)
        self.assertEqual(command[command.index("--worktree") + 1], "demo-ms")
        self.assertEqual(command.count("--effort"), 1)

    def test_explicit_label_replaces_any_old_name_form(self):
        for old_name in (["--name", "旧名"], ["--name=旧名"], ["-n", "旧名"], ["-n=旧名"]):
            with self.subTest(old_name=old_name):
                data = sample()
                data["process"]["argv"] = ["claude", *old_name, "--model", "opus"]
                command = restart.start_command(data, label="部署台")
                names = [(command[i], command[i + 1]) for i in range(len(command) - 1)
                         if command[i] in ("-n", "--name")]
                self.assertEqual(names, [("-n", "部署台")])
                self.assertNotIn("旧名", command)

    def test_explicit_label_is_added_when_original_has_no_name(self):
        data = sample()
        data["process"]["argv"] = ["claude", "--model", "opus"]
        command = restart.start_command(data, label="日报台")
        self.assertIn(["-n", "日报台"], [command[i:i + 2] for i in range(len(command) - 1)])

    def test_resident_labels_are_unique(self):
        labels = [resident[0] for resident in restart.RESIDENTS]
        self.assertEqual(len(labels), len(set(labels)))

    def test_restart_one_starts_new_session_with_resident_label(self):
        resident = restart.RESIDENTS[0]
        data = sample()
        with tempfile.TemporaryDirectory() as directory:
            write_handoffs(directory)
            system = Mock(root=Path(directory))
            system.snapshot.return_value = data
            system.time.return_value = 1000
            system.monotonic.return_value = 0
            system.stamp.side_effect = [None, (1, 1)]
            system.verify_started.return_value = data["agent"]
            answer_tasks(system)
            self.assertEqual(restart.restart_one(system, resident, data), "")
            command = system.start.call_args.args[0]
            self.assertEqual(command.count("-n"), 1)
            self.assertEqual(command[command.index("-n") + 1], resident[0])

    def test_old_positional_prompt_or_unknown_option_rejected(self):
        for arg in ("旧任务 prompt", "--unrecognized"):
            data = sample()
            data["process"]["argv"].append(arg)
            with self.assertRaises(ValueError):
                restart.start_command(data)

    def test_run_line_reports_the_observed_pane_not_the_recorded_one(self):
        """台账里的旧窗号会被别的会话复用，不能当「任务书位置」印出来。"""
        with tempfile.TemporaryDirectory() as directory:
            write_handoffs(directory)
            system = Mock(root=Path(directory))
            data = sample()
            data["agent"]["pane_id"] = "w9:pNEW"
            system.snapshot.return_value = data
            system.time.return_value = 1000
            system.monotonic.return_value = 0
            system.stamp.return_value = (1, 1)
            system.verify_started.return_value = data["agent"]
            system.valid_handoff.return_value = True
            answer_tasks(system)
            system.record = Mock()
            system.bark = Mock()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                restart.run(system)
            first = out.getvalue().strip().splitlines()[0]
            self.assertIn("w9:pNEW", first)
            self.assertNotIn(restart.RESIDENTS[0][2], first)

    def test_dry_run_has_no_side_effects_and_shows_command_for_skips(self):
        with tempfile.TemporaryDirectory() as directory:
            system = Mock(root=Path(directory))
            data = sample()
            data["board"]["awaiting"] = "待用户批准"
            system.snapshot.return_value = data
            system.time.return_value = 1000
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                restart.run(system, dry_run=True)
            for label in ("部署台", "单部署多用户", "日报台"):
                self.assertIn(label, output.getvalue())
            self.assertEqual(output.getvalue().count(" 重启："), 3)
            self.assertNotIn("跳过", output.getvalue())
            self.assertIn("herdr agent start", output.getvalue())
            for resident in restart.RESIDENTS:
                self.assertIn(f"-n {shlex.quote(resident[0])}", output.getvalue())
            for method in ("prompt", "exit_session", "start", "bark", "record", "lock"):
                getattr(system, method).assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_identifier_mismatch_reaches_log_with_reason_not_exit_code(self):
        system = Mock()
        system.snapshot.side_effect = ValueError(
            "标识 herdr-module-subset 未匹配（0 个 claude，1 个缺 name）")
        with contextlib.redirect_stdout(io.StringIO()):
            restart.run(system)
        recorded = [call.args for call in system.record.call_args_list]
        subset = next(args for args in recorded if args[0] == "单部署多用户")
        self.assertEqual(subset[1], "跳过")
        self.assertIn("未匹配", subset[2])
        self.assertNotIn("失败（1）", subset[2])

    def test_unreadable_state_skips_without_pane_input(self):
        system = Mock()
        system.snapshot.side_effect = ValueError("看板缺失")
        with contextlib.redirect_stdout(io.StringIO()):
            restart.run(system, dry_run=True)
        system.prompt.assert_not_called()
        system.start.assert_not_called()

    def test_type_error_in_one_resident_does_not_stop_the_rest(self):
        system = Mock()
        system.time.return_value = 1000
        system.snapshot.side_effect = [TypeError("argv 里有 None")] + [ValueError("看板缺失")] * 3
        with contextlib.redirect_stdout(io.StringIO()):
            restart.run(system)
        self.assertEqual(system.snapshot.call_count, len(restart.RESIDENTS))
        self.assertEqual(system.record.call_count, len(restart.RESIDENTS))

    def test_second_instance_exits_zero_with_one_line(self):
        import fcntl
        with tempfile.TemporaryDirectory() as directory:
            system = restart.System(Path(directory))
            (Path(directory) / ".local").mkdir()
            with (Path(directory) / ".local/resident-restart.lock").open("a") as held:
                fcntl.flock(held, fcntl.LOCK_EX)
                output = io.StringIO()
                with contextlib.redirect_stdout(output), self.assertRaises(SystemExit) as caught:
                    with system.lock():
                        self.fail("不该拿到锁")
            self.assertEqual(caught.exception.code, 0)
            self.assertEqual(len(output.getvalue().strip().splitlines()), 1)
            self.assertIn("已有重启在跑", output.getvalue())

    def test_cli_dry_run_never_takes_lock(self):
        with patch.object(restart, "System") as factory, patch.object(restart, "run") as run:
            restart.main(["--dry-run", "--repo", "/repo"])
            run.assert_called_once_with(factory.return_value, dry_run=True)
            factory.return_value.lock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
