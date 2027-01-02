"""exit_session 截止确认与失败快照回归；不调用真实 herdr。"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))
import resident_restart as restart
from tests import resident_table  # noqa: F401  装上编的三台
import tower_app.features.sessions.resident.resident_restart_diagnostics as diagnostics
import tower_app.features.sessions.resident.resident_restart_exit as leaving
import tower_app.features.sessions.resident.resident_restart_runtime as runtime
from tests.test_resident_restart import registered, sample, write_handoffs


def setUpModule():
    """这些用例的仓库路径是假的（/repo 等）：落点登记一律视为通过，不问本机 Git。"""
    global _REGISTERED
    _REGISTERED = registered()
    _REGISTERED.start()


def tearDownModule():
    _REGISTERED.stop()


SNAPSHOT_KEYS = {
    "old_pid", "shell_pid", "fg_pgid", "shell_count",
    "old_pid_alive", "old_pid_in_foreground", "name_registered", "pane_registered",
    "shell_foreground", "shell_unique", "shell_cwd_matches",
    # 只记观测到的 shell 目录，不记 argv/启动参数。
    "agent_cwd", "shell_cwds",
}


def shell_info(cwd="/repo", shell_pid=1, fg_pgid=1, extra=()):
    return {"shell_pid": shell_pid, "foreground_process_group_id": fg_pgid,
            "foreground_processes": [{"pid": shell_pid, "cwd": cwd}, *extra]}


def snapshot(payload):
    text = str(payload)
    return json.loads(text[text.index("{"):])


def advance_clock(clock, step=60):
    def advance(_):
        clock.return_value += step
    return advance


class ExitDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.system = runtime.System(Path("/repo"))
        self.data = sample()
        self.system.agent = Mock(return_value=self.data["agent"])
        self.system.sleep = Mock()

    def test_deadline_round_confirms_ready_shell_instead_of_timeout(self):
        clock = Mock(return_value=0)
        self.system.monotonic = clock
        self.system.sleep = Mock(side_effect=advance_clock(clock))
        self.system.call = Mock(side_effect=[{}, {"agents": []}, {"agents": []}])
        self.system.process_info = Mock(side_effect=[
            shell_info(extra=({"pid": 42, "cwd": "/repo"},)),
            shell_info()])
        with patch.object(self.system, "pid_exists", side_effect=[True, False]):
            self.system.exit_session(self.data)
        self.assertEqual(self.system.sleep.call_count, 1)
        self.assertEqual(clock.return_value, 60)
        self.assertEqual(self.system.process_info.call_count, 2)
        self.assertEqual(sum(c.args[:2] == ("agent", "prompt")
                             for c in self.system.call.call_args_list), 1)

    def test_cwd_mismatch_while_old_pid_alive_waits_for_deadline(self):
        clock = Mock(return_value=0)
        self.system.monotonic = clock
        self.system.sleep = Mock(side_effect=advance_clock(clock))
        self.system.call = Mock(side_effect=[{}, {"agents": []}, {"agents": []}])
        self.system.process_info = Mock(return_value=shell_info(
            cwd="/other-repo", extra=({"pid": 42, "cwd": "/other-repo"},)))
        with patch.object(self.system, "pid_exists", return_value=True):
            with self.assertRaises(TimeoutError) as caught:
                self.system.exit_session(self.data)
        self.assertEqual(self.system.sleep.call_count, 1)
        self.assertFalse(snapshot(caught.exception)["shell_cwd_matches"])

    def test_exited_shell_not_unique_raises_value_error_with_snapshot(self):
        self.system.call = Mock(side_effect=[{}, {"agents": []}])
        self.system.process_info = Mock(return_value={
            "shell_pid": 1, "foreground_process_group_id": 1,
            "foreground_processes": [{"pid": 1, "cwd": "/repo"},
                                     {"pid": 1, "cwd": "/repo"}]})
        self.system.monotonic = Mock(return_value=0)
        with patch.object(self.system, "pid_exists", return_value=False):
            with self.assertRaisesRegex(ValueError, "shell 工作目录") as caught:
                self.system.exit_session(self.data)
        snap = snapshot(caught.exception)
        self.assertEqual(set(snap), SNAPSHOT_KEYS)
        self.assertFalse(snap["shell_unique"])
        self.assertEqual(snap["shell_count"], 2)

    def test_each_remaining_gate_blocks_success(self):
        old = {"pid": 42, "cwd": "/repo"}
        cases = (
            ("name_registered", [{"name": "deploy-desk"}], shell_info(), False),
            ("pane_registered", [{"pane_id": "w9:p39"}], shell_info(), False),
            ("old_pid_in_foreground", [], shell_info(extra=(old,)), False),
            ("shell_not_foreground", [], shell_info(
                fg_pgid=2, extra=({"pid": 2, "cwd": "/repo"},)), False),
        )
        for name, agents, info, pid_alive in cases:
            with self.subTest(name=name):
                self.assert_blocked_until_timeout(agents, info, pid_alive)

    def assert_blocked_until_timeout(self, agents, info, pid_alive):
        clock = Mock(return_value=0)
        self.system.monotonic = clock
        self.system.sleep = Mock(side_effect=advance_clock(clock))
        self.system.call = Mock(side_effect=[{}, {"agents": agents}, {"agents": agents}])
        self.system.process_info = Mock(return_value=info)
        with patch.object(self.system, "pid_exists", return_value=pid_alive):
            with self.assertRaises(TimeoutError):
                self.system.exit_session(self.data)
        self.assertEqual(clock.return_value, 60)
        self.assertEqual(self.system.sleep.call_count, 1)
        self.assertEqual(self.system.process_info.call_count, 2)

    def test_timeout_carries_whitelisted_same_round_snapshot(self):
        self.system.call = Mock(side_effect=[
            {}, {"agents": [{"name": "deploy-desk", "pane_id": "w9:p39"}]}])
        self.system.process_info = Mock(return_value=shell_info(
            shell_pid=7, fg_pgid=8, extra=({"pid": 42, "cwd": "/repo"},)))
        self.system.monotonic = Mock(side_effect=[0, 61])
        with patch.object(self.system, "pid_exists", return_value=True):
            with self.assertRaises(TimeoutError) as caught:
                self.system.exit_session(self.data)
        snap = snapshot(caught.exception)
        self.assertEqual(set(snap), SNAPSHOT_KEYS)
        self.assertEqual((snap["old_pid"], snap["shell_pid"], snap["fg_pgid"],
                          snap["shell_count"]), (42, 7, 8, 1))
        self.assertTrue(snap["old_pid_alive"])
        self.assertTrue(snap["old_pid_in_foreground"])
        self.assertTrue(snap["name_registered"])
        self.assertTrue(snap["pane_registered"])
        self.assertFalse(snap["shell_foreground"])
        self.assertTrue(snap["shell_unique"])
        self.assertTrue(snap["shell_cwd_matches"])
        # 启动参数/进程明细仍不外传；两个 cwd 是本轮明确授权保留的例外。
        for secret in ("--settings", "CLAUDE_CODE_AUTO_COMPACT_WINDOW", "argv",
                       "foreground_processes"):
            self.assertNotIn(secret, str(caught.exception))
        self.assertEqual(sum(c.args[:2] == ("agent", "prompt")
                             for c in self.system.call.call_args_list), 1)

    def test_shell_cwd_mismatch_error_carries_snapshot_with_paths(self):
        self.system.call = Mock(side_effect=[{}, {"agents": []}])
        self.system.process_info = Mock(return_value=shell_info(cwd="/other-repo"))
        self.system.monotonic = Mock(side_effect=[0, 1, 61])
        with patch.object(self.system, "pid_exists", return_value=False):
            with self.assertRaisesRegex(ValueError, "shell 工作目录") as caught:
                self.system.exit_session(self.data)
        snap = snapshot(caught.exception)
        self.assertEqual(set(snap), SNAPSHOT_KEYS)
        self.assertFalse(snap["shell_cwd_matches"])
        # 失败现场必留下原基准目录与实测 shell 目录，才能定性 cwd 不一致。
        self.assertEqual(snap["agent_cwd"], "/repo")
        self.assertEqual(snap["shell_cwds"], ["/other-repo"])

    def test_query_error_stops_instead_of_claiming_stale_state(self):
        self.system.call = Mock(side_effect=[{}, {"agents": []}])
        self.system.process_info = Mock(side_effect=[
            shell_info(extra=({"pid": 42, "cwd": "/repo"},)),
            ValueError("herdr pane process-info 失败（1）")])
        self.system.monotonic = Mock(side_effect=[0, 1, 61])
        with patch.object(self.system, "pid_exists", return_value=True):
            with self.assertRaisesRegex(ValueError, "process-info"):
                self.system.exit_session(self.data)
        self.assertEqual(self.system.process_info.call_count, 2)

    def test_timeout_snapshot_reaches_run_log(self):
        with tempfile.TemporaryDirectory() as directory:
            write_handoffs(directory)  # 有带定时任务的交接书，才走得到退出这一步
            system = runtime.System(Path(directory))
            data = sample()
            clock = Mock(return_value=0)
            system.snapshot = Mock(return_value=data)
            system.prompt = Mock()
            system.stamp = Mock(side_effect=[(1, 10), (2, 20)] * len(restart.RESIDENTS))
            system.valid_handoff = Mock(return_value=True)
            system.agent = Mock(return_value=data["agent"])
            system.monotonic = clock
            system.sleep = Mock(side_effect=advance_clock(clock, step=1000))
            system.call = Mock(side_effect=lambda *args: (
                {} if args[:2] == ("agent", "prompt")
                else {"agents": [{"name": "deploy-desk", "pane_id": "w9:p39"}]}))
            system.process_info = Mock(return_value=shell_info(
                extra=({"pid": 42, "cwd": "/repo"},)))
            system.bark = Mock()
            with patch.object(system, "pid_exists", return_value=True):
                with contextlib.redirect_stdout(io.StringIO()):
                    restart.run(system)
            lines = (Path(directory) / ".local/resident-restart.log").read_text(
                encoding="utf-8").splitlines()
            self.assertEqual(len(lines), len(restart.RESIDENTS))  # 每个常驻台一行失败记录
            for line in lines:
                self.assertIn("失败", line)
                snap = snapshot(line)
                self.assertEqual(set(snap), SNAPSHOT_KEYS)
                self.assertTrue(snap["old_pid_alive"])
                self.assertTrue(snap["old_pid_in_foreground"])
                for secret in ("--settings", "CLAUDE_CODE_AUTO_COMPACT_WINDOW"):
                    self.assertNotIn(secret, line)
                self.assertEqual(snap["agent_cwd"], "/repo")
                self.assertEqual(snap["shell_cwds"], ["/repo"])


class MarkerTests(unittest.TestCase):
    def setUp(self):
        self.system = runtime.System(Path("/repo"))
        self.data = sample()
        self.system.agent = Mock(return_value=self.data["agent"])

    def test_failure_keeps_white_markers_but_never_screen_text(self):
        self.system.call = Mock(side_effect=[{}, {"agents": [{"name": "deploy-desk"}]}])
        self.system.process_info = Mock(return_value=shell_info(
            extra=({"pid": 42, "cwd": "/repo"},)))
        self.system.monotonic = Mock(side_effect=[0, 61])
        secret = "token=SECRET prompt=do-not-log"
        self.system.read_pane = Mock(return_value="Exiting worktree session\n" + secret)
        with patch.object(self.system, "pid_exists", return_value=True):
            with self.assertRaises(TimeoutError) as caught:
                self.system.exit_session(self.data)
        message = str(caught.exception)
        self.assertIn("screen=worktree-keep-frame", message)
        for leaked in ("SECRET", "do-not-log", "token=", "argv"):
            self.assertNotIn(leaked, message)

    def test_unreadable_screen_never_breaks_the_failure(self):
        self.system.call = Mock(side_effect=[{}, {"agents": [{"name": "deploy-desk"}]}])
        self.system.process_info = Mock(return_value=shell_info(
            extra=({"pid": 42, "cwd": "/repo"},)))
        self.system.monotonic = Mock(side_effect=[0, 61])
        self.system.read_pane = Mock(side_effect=ValueError("读屏失败"))
        with patch.object(self.system, "pid_exists", return_value=True):
            with self.assertRaises(TimeoutError) as caught:
                self.system.exit_session(self.data)
        snap = snapshot(caught.exception)
        self.assertEqual(set(snap), SNAPSHOT_KEYS)
        self.assertNotIn("screen=", str(caught.exception))

    def test_marker_reads_only_twenty_lines_but_keep_scan_keeps_120(self):
        self.system.call = Mock(side_effect=[{}, {"agents": [{"name": "deploy-desk"}]}])
        self.system.process_info = Mock(return_value=shell_info(
            extra=({"pid": 42, "cwd": "/repo"},)))
        self.system.monotonic = Mock(side_effect=[0, 61])
        self.system.read_pane = Mock(return_value="Exiting worktree session")
        with patch.object(self.system, "pid_exists", return_value=True):
            with self.assertRaises(TimeoutError) as caught:
                self.system.exit_session(self.data)
        self.assertIn("screen=worktree-keep-frame", str(caught.exception))
        self.assertEqual(self.system.read_pane.call_args_list,
                         [call(self.data["agent"]["pane_id"], lines=20)])

    def test_real_read_pane_default_stays_120_and_marker_passes_20(self):
        commands = []

        def run(command, **kwargs):
            commands.append(command)
            return Mock(returncode=0, stdout="Exiting worktree session", stderr="")

        with patch.dict(os.environ, {"HERDR_ENV": "1"}), patch.object(
                runtime.subprocess, "run", side_effect=run):
            self.system.read_pane(self.data["agent"]["pane_id"])
            self.assertIn("120", commands[-1])
            diagnostics.marker_text(self.system, self.data)
            self.assertIn("20", commands[-1])
            self.assertEqual(commands[-1][:6], [
                "herdr", "pane", "read", self.data["agent"]["pane_id"],
                "--source", "visible"])

    def test_mismatched_shell_cwd_is_logged_with_observed_value(self):
        self.system.call = Mock(side_effect=lambda *args: (
            {} if args[:2] == ("agent", "prompt") else {"agents": []}))
        self.system.process_info = Mock(return_value=shell_info(
            cwd="/observed-shell"))
        self.system.monotonic = Mock(side_effect=[0, 1, 61])
        self.system.read_pane = Mock(return_value="")
        with patch.object(self.system, "pid_exists", return_value=False):
            with self.assertRaises(ValueError) as caught:
                self.system.exit_session(self.data)
        snap = snapshot(caught.exception)
        self.assertEqual(snap["agent_cwd"], "/repo")
        self.assertEqual(snap["shell_cwds"], ["/observed-shell"])
        self.assertNotIn("process_cwd", snap)
        self.assertNotIn("argv", str(caught.exception))

    def test_ambiguous_shell_cwds_are_reported_as_observed(self):
        self.system.call = Mock(side_effect=lambda *args: (
            {} if args[:2] == ("agent", "prompt") else {"agents": []}))
        self.system.process_info = Mock(return_value=shell_info(
            cwd="/one", extra=({"pid": 1, "cwd": "/two"},)))
        self.system.monotonic = Mock(side_effect=[0, 1, 61])
        self.system.read_pane = Mock(return_value="")
        with patch.object(self.system, "pid_exists", return_value=False):
            with self.assertRaises(ValueError) as caught:
                self.system.exit_session(self.data)
        self.assertEqual(snapshot(caught.exception)["shell_cwds"], ["/one", "/two"])

    def test_start_verify_logs_old_and_observed_directories(self):
        fresh = dict(self.data["agent"], agent_session={"value": "new-sid"})
        self.system.agent = Mock(return_value=fresh)
        self.system.claude_process = Mock(return_value={"pid": 9, "cwd": "/other"})
        with self.assertRaisesRegex(ValueError, "工作目录") as caught:
            self.system.verify_started(self.data)
        message = str(caught.exception)
        for cwd in ('"agent_cwd": "/repo"', '"process_cwd": "/repo"',
                    '"new_process_cwd": "/other"'):
            self.assertIn(cwd, message)


KEEP_CWD = "/home/fake/Projects/Acmeco/demo-docs-tools/.claude/worktrees/demo-ms"
SUBSET_CWD = "/home/fake/Projects/Acmeco/demo-docs-tools/.claude/worktrees/clientgg-pstar-dual"
# 取自 keep-worktree-before.txt 的活动框；保留现场的说明、选项与 footer。
KEEP = f"""▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔
   Exiting worktree session
   You have 1 uncommitted file and 12 commits on worktree-demo-line-ms or at the detached HEAD. All will be lost if you remove.

   ❯ 1. Keep worktree    Stays at {KEEP_CWD}
     2. Remove worktree  All changes and commits will be lost.

   Enter to confirm · Esc to cancel
"""
# 新版圆角卡片：没有 ▔ 分隔线，也没有 footer，Keep 是默认项。
CARD = f"""Exiting worktree session
You have 36 uncommitted files. These will be lost if you remove the worktree.
Keep worktree Stays at {KEEP_CWD}
Remove worktree All changes and commits will be lost."""
BACKGROUND = """▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔
   Background work is running
   The following will stop when you exit:
   scheduled task · Every day at 8:10 AM · 审日报
   ❯ 1. Exit and stop tasks
     2. Move to background and exit
     3. Stay
   Enter to confirm · Esc to cancel
"""


class KeepFrameWordingTests(unittest.TestCase):
    def test_new_wording_is_recognized_only_for_its_own_folder(self):
        """2.1.357 实拍：页脚改成小写。"""
        screen = (Path(__file__).parent / "fixtures/claude_exit_worktree_v357.txt").read_text(encoding="utf-8")
        cwd = next(line.split("Stays at ")[1] for line in screen.splitlines() if "Stays at " in line)
        self.assertTrue(leaving.keep_frame(screen, cwd))
        self.assertFalse(leaving.keep_frame(screen, "/别的目录"))
        self.assertFalse(leaving.keep_frame(screen.replace("enter to confirm", "press enter"), cwd))


class ExitChainTests(unittest.TestCase):
    """不 mock exit_state：走真实 cwd 比对，只 mock herdr 边界。"""

    def chain(self, shell_cwd=KEEP_CWD, cwd=KEEP_CWD):
        system = runtime.System(Path("/repo"))
        data = sample()
        data["agent"]["agent"] = "claude"
        data["process"]["cwd"] = cwd
        data["agent"]["cwd"] = cwd
        screen = KEEP.replace(KEEP_CWD, cwd)
        keys, now, reads, rounds = [], [0], [0], [0]

        def read(_, **kwargs):
            reads[0] += 1
            return "❯ " if reads[0] == 1 else screen

        def process_info(_):
            rounds[0] += 1
            if rounds[0] <= 2:
                return shell_info(cwd=cwd, extra=(
                    {"pid": data["process"]["pid"], "cwd": cwd},))
            return shell_info(cwd=shell_cwd)

        def call(*args):
            if args[:2] == ("agent", "send-keys"):
                keys.append(args[3])
                return {}
            if args[:2] == ("agent", "list"):
                return {"agents": ([] if rounds[0] > 2 else
                                   [data["agent"]])}
            return {}

        system.agent = Mock(return_value=dict(data["agent"]))
        system.read_pane = Mock(side_effect=read)
        system.process_info = Mock(side_effect=process_info)
        system.call = Mock(side_effect=call)
        system.monotonic = Mock(side_effect=lambda: now[0])
        system.sleep = Mock(side_effect=lambda _: now.__setitem__(0, now[0] + 20))
        system.start = Mock()
        error = None
        with patch.object(system, "pid_exists",
                          side_effect=lambda pid: rounds[0] <= 2):
            try:
                system.exit_session(data)
            except (ValueError, TimeoutError) as caught:
                error = caught
        return system, keys, error

    def test_worktree_cwd_with_keep_frame_confirms_once_and_passes(self):
        system, keys, error = self.chain()
        self.assertIsNone(error)
        self.assertEqual(keys, ["Enter"])
        system.start.assert_not_called()

    def test_observed_shell_cwd_mismatch_stops_before_start(self):
        system, keys, error = self.chain(shell_cwd="/observed-shell")
        self.assertIsInstance(error, ValueError)
        message = str(error)
        self.assertIn("shell 工作目录", message)
        self.assertIn('"shell_cwds": ["/observed-shell"]', message)
        self.assertIn('"agent_cwd": "' + KEEP_CWD + '"', message)
        self.assertEqual(keys, ["Enter"])
        system.start.assert_not_called()


class KeepWorktreeTests(unittest.TestCase):
    def exercise(self, screen=KEEP, before="❯ ", change=None, lingering=False,
                 cwd=KEEP_CWD):
        system = runtime.System(Path("/repo"))
        data = sample()
        data["agent"]["agent"] = "claude"
        data["process"]["cwd"] = cwd
        if cwd != KEEP_CWD:
            data["agent"]["cwd"] = "/home/fake/Projects/Acmeco/demo-docs-tools"
            screen = screen.replace(KEEP_CWD, cwd)
        current = dict(data["agent"])
        keys, now, reads = [], [0], [0]
        def read(_, **kwargs):
            reads[0] += 1
            if reads[0] == 1:
                return before
            if change:
                current.update(change)
            return screen
        def call(*args):
            if args[:2] == ("agent", "send-keys"):
                keys.append(args[3])
            return {}
        ready = dict.fromkeys(SNAPSHOT_KEYS, False)
        ready.update(shell_foreground=True, shell_unique=True, shell_cwd_matches=True)
        waiting = ready | {"old_pid_alive": True, "old_pid_in_foreground": True}
        system.agent = Mock(side_effect=lambda _: dict(current))
        system.read_pane = Mock(side_effect=read)
        system.call = Mock(side_effect=call)
        states = Mock(side_effect=lambda _, __: (
            ready if keys and not lingering else waiting))
        patched = patch.object(runtime, "exit_state", states)
        patched.start()
        self.addCleanup(patched.stop)
        system.monotonic = Mock(side_effect=lambda: now[0])
        system.sleep = Mock(side_effect=lambda _: now.__setitem__(0, now[0] + 20))
        error = None
        try:
            system.exit_session(data)
        except (ValueError, TimeoutError) as caught:
            error = caught
        return states, keys, error

    def test_exact_keep_confirms_once_then_requires_ready_shell(self):
        states, keys, error = self.exercise()
        self.assertIsNone(error)
        self.assertEqual(keys, ["Enter"])
        self.assertGreaterEqual(states.call_count, 2)

    def test_worktree_session_exit_confirms_keep_and_passes(self):
        states, keys, error = self.exercise(screen=KEEP, cwd=SUBSET_CWD)
        self.assertIsNone(error)
        self.assertEqual(keys, ["Enter"])
        self.assertGreaterEqual(states.call_count, 2)

    def test_new_card_without_separators_and_footer_is_confirmed(self):
        # 截图里的真实格式：无 ▔ 分隔线、无 footer，必须能识别并只按一次 Enter。
        states, keys, error = self.exercise(screen=CARD)
        self.assertIsNone(error)
        self.assertEqual(keys, ["Enter"])

    def test_card_with_wrong_cwd_or_missing_remove_is_rejected(self):
        for screen in (CARD.replace(KEEP_CWD, "/other/worktree"),
                       CARD.split("Remove worktree")[0],
                       "> " + CARD.replace("\n", "\n> ")):
            with self.subTest(screen=screen[:40]):
                _, keys, error = self.exercise(screen=screen)
                self.assertEqual(keys, [])
                self.assertIsInstance(error, (ValueError, TimeoutError))

    def test_lingering_dialog_is_not_confirmed_twice_or_treated_as_exit(self):
        _, keys, error = self.exercise(lingering=True)
        self.assertEqual(keys, ["Enter"])
        self.assertIsInstance(error, TimeoutError)

    def test_remove_unknown_background_and_history_never_receive_keys(self):
        remove = KEEP.replace("❯ 1.", "  1.").replace("  2.", "❯ 2.")
        for screen in (remove, BACKGROUND, "unknown", KEEP + "❯ 部署建议\n",
                       "```\n" + KEEP + "```\n", "> " + KEEP.replace("\n", "\n> "),
                       KEEP.replace("Exiting worktree session", "Other dialog")):
            with self.subTest(screen=screen):
                _, keys, error = self.exercise(screen)
                self.assertEqual(keys, [])
                self.assertIsInstance(error, (ValueError, TimeoutError))

    def test_frame_already_visible_before_exit_is_not_new_confirmation(self):
        _, keys, error = self.exercise(before=KEEP)
        self.assertEqual(keys, [])
        self.assertIsInstance(error, TimeoutError)

    def test_identity_change_during_screen_read_never_receives_keys(self):
        for key, value in (("name", "other"), ("pane_id", "other:p1"),
                           ("agent_session", {"value": "other"}), ("cwd", "/other")):
            with self.subTest(key=key):
                _, keys, error = self.exercise(change={key: value})
                self.assertEqual(keys, [])
                self.assertIsInstance(error, ValueError)


if __name__ == "__main__":
    unittest.main()
