"""退出确认：Keep worktree 框与「Background work is running」定时任务框；
所有屏幕内容与 handoff 都在临时目录里造，不调用真实 herdr。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"
sys.path.insert(0, str(SCRIPTS))
import tower_app.features.sessions.resident.resident_restart_runtime as runtime
import tower_app.features.sessions.resident.resident_restart_tasks as tasks
from tests.test_resident_restart import registered, sample
from tests.test_resident_restart_exit import KEEP_CWD, KEEP, SNAPSHOT_KEYS


def setUpModule():
    """这些用例的仓库路径是假的（/repo 等）：落点登记一律视为通过，不问本机 Git。"""
    global _REGISTERED
    _REGISTERED = registered()
    _REGISTERED.start()


def tearDownModule():
    _REGISTERED.stop()


def listed_in(zone):
    """交接书里两条任务都写成同一个时区，钟点数与现场框一致。"""
    return tasks.parse_tasks(
        "## 定时任务\n"
        f"- 每天 08:10（{zone}）· 审日报 · 巡检\n"
        f"- 每 60 分钟（{zone}）· 刷新看板 · 心跳\n")


DOC = f"""# 接管

## 待拍事项
无

## 定时任务
- 每天 08:10（Asia/Shanghai）· 审日报 · 定时巡检
- 每 60 分钟（Asia/Shanghai）· 刷新看板 · 看板心跳
"""

BACKGROUND = """▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔
   Background work is running
   The following will stop when you exit:
   scheduled task · Every day at 8:10 AM · 审日报
   scheduled task · Every 60 minutes · 刷新看板
   ❯ 1. Exit and stop tasks
     2. Move to background and exit
     3. Stay
   Enter to confirm · Esc to cancel
"""
UNKNOWN_TASK = BACKGROUND.replace(
    "   ❯ 1. Exit", "   scheduled task · Every day at 9:00 AM · 没写进交接书的任务\n   ❯ 1. Exit")
CHANGED_OPTION = BACKGROUND.replace("Move to background and exit", "Keep tasks running")
QUOTED = "> " + BACKGROUND.replace("\n", "\n> ")
STAY_SELECTED = BACKGROUND.replace("❯ 1.", "  1.").replace("   3. Stay", "❯ 3. Stay")
EMPTY_FRAME = "\n".join(
    line for line in BACKGROUND.splitlines() if "scheduled task" not in line) + "\n"
DUPLICATE_TASK = BACKGROUND.replace(
    "   ❯ 1. Exit", "   scheduled task · Every 60 minutes · 刷新看板\n   ❯ 1. Exit")
WRONG_ORDER = BACKGROUND.replace(
    "     2. Move to background and exit\n     3. Stay",
    "     3. Stay\n     2. Move to background and exit")
FENCED = "```\n" + BACKGROUND + "```\n"


class FrameTests(unittest.TestCase):
    def test_exact_frame_is_parsed_with_tasks_and_selected_option(self):
        board = tasks.frame(BACKGROUND)
        self.assertEqual(board["selected"], 1)
        self.assertEqual([item["label"] for item in board["items"]], ["审日报", "刷新看板"])
        self.assertEqual(board["items"][0]["rule"], ("daily", 8 * 60 + 10))
        self.assertEqual(board["items"][1]["rule"], ("interval", 60))

    def test_new_wording_is_parsed(self):
        """2.1.357 实拍：页脚和 every day 改成小写，别的没变。"""
        board = tasks.frame((Path(__file__).parent / "fixtures/claude_exit_tasks_v357.txt").read_text(encoding="utf-8"))
        self.assertEqual(board, {"items": [{"rule": ("daily", 9 * 60 + 3), "label": "说你好"}], "selected": 1})
        self.assertEqual(tasks.frame(BACKGROUND.replace("Every 60", "every 60"))["items"][1]["rule"], ("interval", 60))

    def test_unknown_task_mixed_into_the_frame_is_refused(self):
        board = tasks.frame(UNKNOWN_TASK)  # 结构照样能读出来，认不认得出看清单
        self.assertIn("没写进交接书的任务", tasks.verify_items(board, tasks.parse_tasks(DOC)))

    def test_changed_options_are_refused(self):
        for screen in (CHANGED_OPTION, BACKGROUND.replace("❯ 1.", "  1."),
                       BACKGROUND.replace("Enter to confirm", "Press Enter"),
                       BACKGROUND + "   scheduled task · Every 5 minutes · 之后又加了一条\n"):
            with self.subTest(screen=screen[-40:]):
                self.assertIsNone(tasks.frame(screen))

    def test_quoted_or_fenced_frames_are_refused(self):
        for screen in (QUOTED, FENCED,
                       BACKGROUND.replace("Background work is running", "Other dialog")):
            with self.subTest(screen=screen[:30]):
                self.assertIsNone(tasks.frame(screen))

    def test_empty_or_misordered_frames_are_refused(self):
        for screen in (EMPTY_FRAME, WRONG_ORDER,
                       BACKGROUND.replace("❯ 1. Exit", "❯ 2. Exit")):
            with self.subTest(screen=screen[-40:]):
                self.assertIsNone(tasks.frame(screen))

    def test_frames_listing_the_same_task_twice_are_refused(self):
        board = tasks.frame(DUPLICATE_TASK)
        self.assertIn("不止一次", tasks.verify_items(board, tasks.parse_tasks(DOC)))

    def test_a_shorter_or_longer_list_than_the_handoff_is_refused(self):
        board = tasks.frame(BACKGROUND)
        longer = tasks.parse_tasks(
            "## 定时任务\n"
            "- 每天 08:10（Asia/Shanghai）· 审日报 · 定时巡检\n"
            "- 每 60 分钟（Asia/Shanghai）· 刷新看板 · 看板心跳\n"
            "- 每 30 分钟（Asia/Shanghai）· 收拾日志 · 日志清理\n")
        self.assertIn("数量不一致", tasks.verify_items(board, longer))
        declared = tasks.parse_tasks(DOC)
        self.assertIn("数量不一致", tasks.recheck(declared[:1], declared))
        self.assertIn("没有列出", tasks.verify_items({"items": []}, declared))

    def test_handoff_section_is_required_and_written_in_full(self):
        self.assertEqual([task["label"] for task in tasks.parse_tasks(DOC)],
                         ["审日报", "刷新看板"])
        self.assertEqual(tasks.parse_tasks("## 定时任务\n无\n"), [])
        for text, reason in (("", "缺少"),
                             ("## 待拍事项\n无\n", "缺少"),
                             ("## 定时任务\n", "空"),
                             ("## 定时任务\n- 每天 08:10 · 审日报\n", "时间规则"),
                             ("## 定时任务\n- 每天 25:99（UTC）· 审日报 · 巡检\n", "不合法")):
            with self.subTest(text=text[:20]):
                with self.assertRaisesRegex(ValueError, reason):
                    tasks.parse_tasks(text)

    def test_every_frame_task_must_be_listed_with_a_matching_timezone(self):
        board = tasks.frame(BACKGROUND)
        self.assertEqual(tasks.verify_items(board, tasks.parse_tasks(DOC)), "")
        missing = tasks.parse_tasks("## 定时任务\n- 每天 08:10（Asia/Shanghai）· 审日报 · 巡检\n")
        self.assertIn("刷新看板", tasks.verify_items(board, missing))
        # 同样的钟点数、不同的时区：换算不到同一时刻就不许按。
        for zone in ("Asia/Shanghai", "UTC", "Atlantic/Reykjavik"):
            with self.subTest(zone=zone):
                same_zone = tasks._offset_minutes(zone) == tasks.local_offset_minutes()
                why = tasks.verify_items(board, listed_in(zone))
                if same_zone:
                    self.assertEqual(why, "")
                else:
                    self.assertIn("时区", why)

    def test_same_label_with_a_different_rule_is_refused(self):
        board = tasks.frame(BACKGROUND)
        drifted = tasks.parse_tasks(
            "## 定时任务\n"
            "- 每天 09:10（Asia/Shanghai）· 审日报 · 巡检\n"
            "- 每 90 分钟（Asia/Shanghai）· 刷新看板 · 心跳\n")
        self.assertIn("时间规则", tasks.verify_items(board, drifted))

    def test_unknown_zone_or_malformed_frame_rule_is_refused(self):
        weird = BACKGROUND.replace("Every day at 8:10 AM", "Every other day")
        self.assertIn("认不出", tasks.verify_items(tasks.frame(weird), tasks.parse_tasks(DOC)))
        board = tasks.frame(BACKGROUND)
        unknown = tasks.parse_tasks(
            "## 定时任务\n"
            "- 每天 08:10（Mars/Olympus）· 审日报 · 巡检\n"
            "- 每 60 分钟（Mars/Olympus）· 刷新看板 · 心跳\n")
        self.assertIn("时区", tasks.verify_items(board, unknown))


class HandoffLoadTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "部署台-接管.md"

    def test_load_reads_the_section(self):
        self.path.write_text(DOC, encoding="utf-8")
        self.assertEqual([task["label"] for task in tasks.from_handoff(self.path)],
                         ["审日报", "刷新看板"])

    def test_missing_or_broken_handoff_is_refused_with_reason(self):
        with self.assertRaisesRegex(ValueError, "读不到"):
            tasks.from_handoff(self.path)
        self.path.write_text("## 定时任务\n- 每天八点（UTC）· 审日报 · 巡检\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "时间规则"):
            tasks.from_handoff(self.path)


class TasksAndKeepTests(unittest.TestCase):
    """KeepWorktree 在真实 System 上跑：只 mock 屏幕、agent 与 send-keys。"""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.handoff = self.root / ".local/handoff/部署台-接管.md"
        self.handoff.parent.mkdir(parents=True)
        self.handoff.write_text(DOC, encoding="utf-8")
        self.data = sample()
        self.data["agent"]["agent"] = "claude"
        self.data["agent"]["cwd"] = KEEP_CWD
        self.data["process"]["cwd"] = KEEP_CWD

    def exercise(self, screens, handoff=None, data=None, agent=None):
        """每一轮看一屏（同轮两次读同一屏）；屏幕按顺序推进，末尾那屏一直停留。"""
        from tower_app.features.sessions.resident.resident_restart_exit import KeepWorktree
        data = data or self.data
        system = runtime.System(self.root)
        clock = {"round": 0}

        def take(_pane):
            return screens[min(clock["round"], len(screens) - 1)]

        system.read_pane = Mock(side_effect=take)
        system.agent = Mock(side_effect=agent or (lambda _name: dict(data["agent"])))
        keys = []

        def send(*args):
            if args[:2] == ("agent", "send-keys"):
                keys.append(args[3])
            return {}
        system.call = Mock(side_effect=send)
        errors = []
        try:
            keep = KeepWorktree(system, data, str(self.handoff if handoff is None else handoff))
        except ValueError as caught:
            return keys, [caught]
        for _ in range(len(screens) + 1):
            for step in (keep.confirm_tasks, keep.confirm):
                try:
                    step()
                except ValueError as caught:
                    errors.append(caught)
            clock["round"] += 1
        return keys, errors

    def test_tasks_frame_then_keep_frame_both_get_exactly_one_enter(self):
        keys, errors = self.exercise(["❯ ", BACKGROUND, KEEP, KEEP, KEEP])
        self.assertEqual(errors, [])
        self.assertEqual(keys, ["Enter", "Enter"])

    def test_keep_frame_first_and_tasks_frame_later_still_both_confirm(self):
        keys, errors = self.exercise(["❯ ", KEEP, BACKGROUND, KEEP, KEEP])
        self.assertEqual(errors, [])
        self.assertEqual(keys, ["Enter", "Enter"])

    def test_frame_with_a_task_missing_from_the_handoff_is_refused(self):
        keys, errors = self.exercise(["❯ ", UNKNOWN_TASK, UNKNOWN_TASK])
        self.assertEqual(keys, [])
        self.assertIn("不在交接书清单", str(errors[0]))

    def test_option_change_and_quote_never_receive_keys(self):
        for screen in (CHANGED_OPTION, STAY_SELECTED, QUOTED):
            with self.subTest(screen=screen[-30:]):
                keys, errors = self.exercise(["❯ ", screen, screen])
                self.assertEqual(keys, [])

    def test_missing_handoff_blocks_the_tasks_frame(self):
        keys, errors = self.exercise(["❯ ", BACKGROUND, BACKGROUND],
                                     handoff=self.root / "nope.md")
        self.assertEqual(keys, [])
        self.assertIn("读不到交接书", str(errors[0]))

    def test_tasks_frame_already_visible_before_exit_is_not_confirmed(self):
        keys, errors = self.exercise([BACKGROUND, BACKGROUND, BACKGROUND])
        self.assertEqual(keys, [])
        self.assertEqual(errors, [])

    def test_identity_change_before_confirming_tasks_blocks_keys(self):
        # 真正按 Enter 之前要再查一次身份：查出来变了就不许按。
        changed = dict(self.data["agent"], pane_id="other:p1")
        keys, errors = self.exercise(["❯ ", BACKGROUND, BACKGROUND, BACKGROUND],
                                     agent=lambda _name: changed)
        self.assertEqual(keys, [])
        self.assertIn("身份变化", str(errors[0]))

    def test_unsafe_frames_still_time_out_without_keys(self):
        # 与既有行为一致：认不出就不按任何键，交回 exit_session 判截止。
        for screen in ("unknown", KEEP.replace("❯ 1.", "  1.")):
            with self.subTest(screen=screen[:20]):
                keys, _ = self.exercise(["❯ ", screen, screen])
                self.assertEqual(keys, [])


class ExitSessionWiringTests(unittest.TestCase):
    def test_exit_session_passes_the_handoff_to_the_confirmation(self):
        with tempfile.TemporaryDirectory() as directory:
            system = runtime.System(Path(directory))
            data = sample()
            seen = {}

            def fake_keep(_, data_arg, handoff=None):
                seen["handoff"] = handoff
                raise TimeoutError("stop here")
            system.agent = Mock(return_value=data["agent"])
            system.call = Mock(side_effect=lambda *args: {} if args[:2] == ("agent", "prompt")
                                 else {"agents": []})
            system.process_info = Mock(return_value={
                "shell_pid": 1, "foreground_process_group_id": 1,
                "foreground_processes": [{"pid": 1, "cwd": "/repo"}]})
            system.monotonic = Mock(return_value=0)
            with patch("tower_app.features.sessions.resident.resident_restart_exit.KeepWorktree",
                       side_effect=fake_keep):
                with self.assertRaises(TimeoutError):
                    system.exit_session(data, Path("/repo/.local/handoff/部署台-接管.md"))
            self.assertEqual(seen["handoff"], Path("/repo/.local/handoff/部署台-接管.md"))


class ReadySnapshotTests(unittest.TestCase):
    """exit_state 的键集不因本次改动变化（防止顺手把 argv 之类带进日志）。"""

    def test_snapshot_keys_unchanged(self):
        from tower_app.features.sessions.resident import resident_restart_diagnostics as diag
        system = Mock()
        system.process_info.return_value = {
            "shell_pid": 1, "foreground_process_group_id": 1,
            "foreground_processes": [{"pid": 1, "cwd": "/repo"}]}
        system.call.return_value = {"agents": []}
        with patch.object(system, "pid_exists", return_value=True):
            state = diag.exit_state(system, sample())
        self.assertEqual(set(state), SNAPSHOT_KEYS)


if __name__ == "__main__":
    unittest.main()
