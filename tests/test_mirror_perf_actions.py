"""POST /perf/action 白名单运维操作与前端按钮渲染测试（全 mock，不碰真实进程）。"""
import json
import os
import signal
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_nav as nav
import tower_plugins.machine.mirror_perf_actions as act
import tower_app.features.web.core.mirror_route_table as routes


class PerfActionsTests(unittest.TestCase):
    def setUp(self):
        self.uid = os.getuid()
        p_log = mock.patch.object(act, "_log")
        p_ref = mock.patch.object(act, "_trigger_refresh")
        p_log.start()
        self.ref = p_ref.start()
        self.addCleanup(p_log.stop)
        self.addCleanup(p_ref.stop)
        for name, value in (("wait_gone", {}), ("memory", 0), ("identity_error", "")):  # 假 pid 不去问真系统
            patcher = mock.patch.object(act.verify, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_route_registered_and_ui_present(self):
        self.assertEqual(routes.post_target("/perf/action"), ("_p_plugin", None))
        from tower_plugins.machine import ui as machine_ui
        src = machine_ui.JS
        self.assertIn("/perf/action", src)
        # WKWebView (Tower.app) 未实现 runJavaScriptConfirmPanel，禁止调用 window.confirm
        self.assertNotIn("confirm(", src)

    def test_rejects_bad_body_and_unknown_action(self):
        code, body = act.post("bad")
        self.assertEqual(code, 400)
        self.assertFalse(json.loads(body)["ok"])
        code, body = act.post({"action": "kill_claude"})
        self.assertEqual(code, 400)
        self.assertFalse(json.loads(body)["ok"])
        self.ref.assert_not_called()

    def auto(self, action, alive, left=(), memory=(3 * 1024 ** 3, 200 * 1024 ** 2)):
        """alive：每次列同名进程的结果；left：每次等退出后还剩谁。"""
        states, waits = list(alive), list(left) or [{}]
        with mock.patch.object(act, "_auto_pids", side_effect=lambda name: states.pop(0) if len(states) > 1 else states[0]), \
             mock.patch.object(act.verify, "memory", side_effect=list(memory)), \
             mock.patch.object(act.verify, "wait_gone", side_effect=lambda pids, seconds: waits.pop(0) if len(waits) > 1 else waits[0]), \
             mock.patch.object(act.smart_actions.time, "sleep"), mock.patch.object(act.os, "kill") as kill:
            code, body = act.post({"action": action})
        return code, json.loads(body), kill.call_args_list

    def test_finder_restart_reports_before_and_after(self):
        code, got, kills = self.auto("finder", [[43639], [], [50001]])
        self.assertEqual((code, got["message"]), (200, "访达 3.0G → 200M（刚启动，用着会涨一些）"))
        self.assertEqual(kills, [mock.call(43639, signal.SIGTERM)])
        self.ref.assert_called_once()

    def test_finder_stuck_is_killed_then_checked_again(self):
        code, got, kills = self.auto("finder", [[43639], [43639], [50001]], left=[{43639: "S"}, {}])
        self.assertEqual((code, kills), (200, [mock.call(43639, signal.SIGTERM), mock.call(43639, signal.SIGKILL)]))
        code, got, _ = self.auto("finder", [[43639]], left=[{43639: "U"}])  # 强杀也没退
        self.assertEqual((code, got["ok"]), (500, False))
        self.assertIn("没退出", got["error"])

    def test_auto_services_that_do_not_come_back(self):
        code, got, _ = self.auto("finder", [[43639], []])
        self.assertEqual((code, got["ok"]), (500, False))
        self.assertIn("没看到重新打开", got["error"])
        code, got, _ = self.auto("finder", [[43639], [50001], []])  # 起来了又退了，不算重启好
        self.assertEqual((code, got["ok"]), (500, False))
        code, got, _ = self.auto("chronod", [[7], []], memory=(1024 ** 3,))  # 小组件服务用到才会再起
        self.assertEqual((code, got["message"]), (200, "小组件服务 已退出，腾出 1.0G，需要时系统会自动打开"))

    def test_finder_ignores_other_apps_same_named_executable(self):
        with mock.patch.object(act, "_own_pids_by_name", return_value=[789]), \
             mock.patch.object(act, "_ps_query", side_effect=["/Applications/Other.app/Contents/MacOS/Finder", str(self.uid)]), \
             mock.patch.object(act.os, "kill") as kill:
            _, body = act.post({"action": "finder"})
        kill.assert_not_called()
        self.assertTrue(json.loads(body)["skipped"])

    def test_failed_lookup_is_not_a_skip(self):
        from subprocess import CompletedProcess
        with mock.patch.object(act.subprocess, "run", return_value=CompletedProcess([], 2, "", "lookup failed")):
            code, body = act.post({"action": "finder"})
        self.assertEqual((code, json.loads(body)["ok"]), (500, False))

    def test_replaced_picker_actions_are_gone(self):
        for action in ("app_overview", "lark", "wechat", "maccy"):
            self.assertEqual(act.post({"action": action})[0], 400, action)

    def test_pytest_high_n_verifies_uid_and_high_concurrency(self):
        # 合法高并发 pytest (-n 8 / -n auto) -> 允许 SIGTERM
        with mock.patch.object(act, "_ps_query", side_effect=[str(self.uid), "python -m pytest -n 8 scripts/tests"]), \
             mock.patch.object(act.os, "kill") as kill:
            code, body = act.post({"action": "pytest_high_n", "pid": 66863, "started": 500})
        self.assertEqual(code, 200)
        kill.assert_called_once_with(66863, signal.SIGTERM)

        # 会话本身的命令里提到 pytest -n 8，或编号换了主人 -> 拒绝
        for cmd, identity, want in (("claude -p 跑 pytest -n 8", "", 400), ("python3 report.py --title pytest -n 8", "", 400),
                                    ("python -m pytest -n 8", "目标已经变了", 409)):
            with mock.patch.object(act, "_ps_query", side_effect=[str(self.uid), cmd]), \
                 mock.patch.object(act.verify, "identity_error", return_value=identity), mock.patch.object(act.os, "kill") as kill:
                self.assertEqual(act.post({"action": "pytest_high_n", "pid": 66863, "started": 500})[0], want)
            kill.assert_not_called()

        # 合规 -n 2 -> 拒绝
        with mock.patch.object(act, "_ps_query", side_effect=[str(self.uid), "python -m pytest -n 2 scripts/tests"]), \
             mock.patch.object(act.os, "kill") as kill:
            code, _ = act.post({"action": "pytest_high_n", "pid": 66864})
        self.assertEqual(code, 400)
        kill.assert_not_called()

        # 非当前用户 uid -> 403 拒绝
        with mock.patch.object(act, "_ps_query", side_effect=[str(self.uid + 1), "python -m pytest -n auto"]), \
             mock.patch.object(act.os, "kill") as kill:
            code, _ = act.post({"action": "pytest_high_n", "pid": 66865})
        self.assertEqual(code, 403)
        kill.assert_not_called()

        # 缺失/非法 pid -> 400
        code, _ = act.post({"action": "pytest_high_n", "pid": True})
        self.assertEqual(code, 400)

    def test_ios_reinstall_spawns_and_dedups(self):
        # 已在运行 -> 去重不重复拉起
        with mock.patch.object(act, "_own_pids_by_match", return_value=[55555]), \
             mock.patch.object(act.subprocess, "Popen") as popen:
            code, body = act.post({"action": "ios_reinstall"})
        self.assertEqual(code, 200)
        self.assertIn("正在后台运行中", json.loads(body)["message"])
        popen.assert_not_called()

        # 未运行 -> 后台拉起 --force
        with mock.patch.object(act, "_own_pids_by_match", return_value=[]), \
             mock.patch.object(act.subprocess, "Popen", return_value=mock.Mock(pid=88888)) as popen:
            code, body = act.post({"action": "ios_reinstall"})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])
        self.assertIn("88888", json.loads(body)["message"])
        cmd = popen.call_args[0][0]
        self.assertTrue(cmd[1].endswith("ios_reinstall.py"))
        self.assertIn("--force", cmd)

        # 指定单台设备 -> 透传 --device <udid>
        with mock.patch.object(act, "_own_pids_by_match", return_value=[]), \
             mock.patch.object(act.subprocess, "Popen", return_value=mock.Mock(pid=99999)) as popen:
            code, body = act.post({"action": "ios_reinstall", "device": "DEV-0001-ABCD"})
        self.assertEqual(code, 200)
        cmd2 = popen.call_args[0][0]
        self.assertIn("--device", cmd2)
        self.assertIn("DEV-0001-ABCD", cmd2)

        # 非法设备标识 -> 400 拒绝
        code, body = act.post({"action": "ios_reinstall", "device": "bad;rm -rf"})
        self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main()
