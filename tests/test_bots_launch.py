"""机器人启动与换工具：herdr 全部 mock，只写临时目录。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_sessions as mirror_sessions  # noqa: F401 先把核心加载起来
from tower_app.features.sessions.launch import mirror_new_session as new
from tower_app.plugin_api import Request
from tower_plugins.bots import launch, snapshot, store, web
from tower_plugins.sleep import hooks as sleep_hooks

TOOLS = [{"key": k, "name": k, "note": "", "first": False} for k in ("claude", "agy", "pi")]


def bot(**more):
    return {"id": "b1", "name": "测试助手", "hub": "personal", "group": "工具", "role": "看测试", "boss": False, "pane": "", "state": "offline", "agent": "", **more}


class LaunchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_BOTS_FILE": str(self.tmp / "bots.json"), "TOWER_BOTS_LOG": str(self.tmp / "bots.log"),
            "TOWER_SESSION_META_FILE": str(self.tmp / "meta.json"), "TOWER_SLEEP_DIR": str(self.tmp / "sleep"),
            "TOWER_MODEL_CATALOG": str(self.tmp / "models.json")}))
        (self.tmp / "models.json").write_text(json.dumps({"agy": [
            {"id": "gemini-x", "label": "Gemini X", "arg": "gemini-x-medium", "levels": ["medium", "high"]}]}))
        new._RECENT.clear()
        self.bot, self.calls = bot(), []
        self.panes = [{"pane_id": "w1:p1", "tab_id": "w1:t1", "workspace_id": "w1", "cwd": str(self.tmp), "label": "别的"}]
        self.enterContext(mock.patch.object(new, "tools", return_value=TOOLS))
        self.enterContext(mock.patch.object(new, "_run", side_effect=self.herdr))
        self.enterContext(mock.patch.object(snapshot, "snapshot", side_effect=lambda *_: {"bots": [self.bot]}))
        self.live = self.enterContext(mock.patch.object(mirror_sessions, "sessions", return_value=[]))
        self.enterContext(mock.patch.object(mirror_sessions, "_enrich"))
        self.daily = {}
        self.enterContext(mock.patch.object(launch.plugins, "ask", side_effect=lambda hook, *a, **k: self.daily if hook == "resident.daily_names" else k.get("default")))
        self.enterContext(mock.patch.object(launch.session_live, "pane_agent", return_value={"session": "s1"}))

    def herdr(self, *args, timeout=10):
        self.calls.append(args)
        if args[:2] == ("workspace", "list"):
            return {"workspaces": [{"workspace_id": "w1", "label": "甲"}]}
        if args[:2] == ("pane", "list"):
            return {"panes": list(self.panes)}
        if args[:2] == ("pane", "get"):
            return {"pane": next(p for p in self.panes if p["pane_id"] == args[2])}
        if args[:2] == ("tab", "create"):
            n = 7 + len(self.panes)
            self.panes.append({"pane_id": f"w1:p{n}", "tab_id": f"w1:t{n}", "workspace_id": "w1", "cwd": str(self.tmp)})
            return {"tab": {"tab_id": f"w1:t{n}", "workspace_id": "w1"}, "root_pane": self.panes[-1]}
        if args[:2] == ("agent", "start"):
            return {"agent": {"interactive_ready": True, "pane_id": args[args.index("--pane") + 1]}}
        return {}

    def body(self, **more):
        return {"id": "b1", "tool": "claude", "model": "sonnet", "effort": "medium", "workspace": "w1", "cwd": str(self.tmp), **more}

    def did(self, *head):
        return [c for c in self.calls if c[:len(head)] == head]

    def refused(self, body, words):
        with self.assertRaises(launch.Refused) as got:
            launch.start(body)
        self.assertIn(words, str(got.exception))
        self.assertEqual(self.did("tab", "create"), [])

    def test_start_uses_picked_model_names_window_and_remembers(self):
        self.assertEqual(launch.start(self.body())["pane"], "w1:p8")
        args = self.did("agent", "start")[0]
        self.assertEqual(args[args.index("--") + 1:], ("--model", "sonnet", "--effort", "medium"))
        self.assertIn(("pane", "rename", "w1:p8", "测试助手"), self.calls)
        self.assertIn("看测试", self.did("agent", "prompt")[0][3])
        self.assertEqual(store.last_launches()["b1"]["model"], "sonnet")
        store.save_profile({"name": "另一个", "hub": "work"})
        self.assertIn("b1", store.last_launches())  # 改档案不丢上次的选择
        made = store.save_profile({"name": "临时的", "hub": "work"})["id"]
        store.remember_launch(made, {"tool": "pi"})
        store.delete_profile(made)
        self.assertEqual(list(store.last_launches()), ["b1"])

    def test_agy_level_goes_into_model_and_fixed_tool_keeps_own_args(self):
        launch.start(self.body(tool="agy", model="gemini-x", effort="high"))
        self.assertIn("gemini-x-high", self.did("agent", "start")[0])
        self.assertIsNone(launch._args("pi", "", ""))

    def test_two_bots_same_folder_do_not_share_one_window(self):
        for tool in ({}, {"tool": "pi", "model": "", "effort": ""}):
            self.calls.clear()
            self.bot = bot()
            first = launch.start(self.body(**tool))["pane"]
            self.bot = bot(id="b2", name="第二个")
            self.assertNotEqual(launch.start(self.body(id="b2", **tool))["pane"], first)
            self.assertEqual(len(self.did("tab", "create")), 2)
        self.live.assert_called_with(force=True)

    def test_retry_after_failure_really_starts_again(self):
        real, fails = self.herdr, [1]

        def flaky(*args, **more):
            if args[:2] == ("agent", "start") and fails:
                fails.pop()
                raise RuntimeError("起不来")
            return real(*args, **more)
        with mock.patch.object(new, "_run", side_effect=flaky):
            with self.assertRaises(launch.Refused):
                launch.start(self.body())
            launch.start(self.body(model="opus"))
        self.assertIn("opus", self.did("agent", "start")[0])

    def test_daily_restart_desk_only_claude_and_keeps_its_id(self):
        self.daily = {"测试助手": "test-desk"}
        self.refused(self.body(tool="agy", model="gemini-x", effort="high"), "只认 Claude")
        self.bot = bot(pane="w1:p1", state="online", agent="agy")
        self.refused(self.body(swap=True, pane="w1:p1"), "只认 Claude")
        self.bot = bot()
        pane = launch.start(self.body())["pane"]
        self.assertIn(("agent", "rename", pane, "test-desk"), self.calls)

    def test_refuses_bad_choice_and_duplicates(self):
        self.refused(self.body(tool="rm"), "选择工具")
        self.refused(self.body(model="--evil"), "选择模型")
        self.refused(self.body(tool="agy", model="gemini-x", effort="max"), "档位")
        self.refused(self.body(tool="pi", model="sonnet"), "不能指定")
        self.panes.append({"pane_id": "w1:p3", "label": "测试助手", "agent": "claude"})
        self.refused(self.body(), "已经启动")
        self.bot = bot(name="语音前台")
        self.refused(self.body(), "语音功能")

    def test_swap_keeps_old_window_renamed(self):
        self.bot = bot(pane="w1:p1", state="online", agent="agy")
        launch.start(self.body(swap=True, pane="w1:p1"))
        old = "#old 测试助手（agy）"
        self.assertIn(("pane", "rename", "w1:p1", old), self.calls)
        self.assertIn(("tab", "rename", "w1:t1", old), self.calls)
        self.assertEqual(self.did("pane", "close"), [])
        self.assertFalse(snapshot.is_resident_pane({"id": "w1:p1", "name": old, "sid": "s"}))
        self.assertIn("pane read w1:p1", self.did("agent", "prompt")[0][3])

    def test_swap_failure_leaves_old_window_alone(self):
        self.bot = bot(pane="w1:p1", state="online", agent="agy")
        with mock.patch.object(new, "create", return_value=(502, json.dumps({"error": "起不来"}))), self.assertRaises(launch.Refused):
            launch.start(self.body(swap=True, pane="w1:p1"))
        self.assertEqual(self.did("pane", "rename"), [])

    def test_swap_refusals(self):
        live = {"pane": "w1:p1", "state": "online", "agent": "agy"}
        for more, words in (({"state": "running"}, "正在干活"), ({"state": "sleeping"}, "先唤醒"), ({"boss": True}, "总管"),
                            ({"agent": "claude"}, "已经是这个工具"), ({"pane": "w1:p7"}, "刚变过")):
            self.bot = bot(**{**live, **more})
            self.refused(self.body(swap=True, pane="w1:p1"), words)
        self.bot = bot(**live)
        for claim in ({"owner": "管家"}, ("refused", "认不清")):
            with mock.patch.object(launch.plugins, "ask", return_value=claim):
                self.refused(self.body(swap=True, pane="w1:p1"), "管家页面")

    def test_tab_rename_failure_is_told_apart(self):
        self.bot = bot(pane="w1:p1", state="online", agent="agy")
        real = self.herdr

        def no_tab(*args, **more):
            if args[:2] == ("tab", "rename"):
                raise RuntimeError("x")
            return real(*args, **more)
        with mock.patch.object(new, "_run", side_effect=no_tab):
            self.assertIn("旧窗口没能全部改名", launch.start(self.body(swap=True, pane="w1:p1"))["note"])

    def test_rename_goes_back_when_the_window_refuses(self):
        launch.rename("w1:p1", "旧名", "新名", "work")
        self.assertIn(("tab", "rename", "w1:t1", "新名"), self.calls)
        real = self.herdr

        def refuse(*args, **more):
            if args[:2] == ("tab", "rename") and args[3] == "新名":
                raise RuntimeError("x")
            return real(*args, **more)
        self.calls.clear()
        with mock.patch.object(new, "_run", side_effect=refuse), self.assertRaises(launch.Refused):
            launch.rename("w1:p1", "旧名", "新名", "work")
        self.assertEqual(self.did("pane", "rename")[-1], ("pane", "rename", "w1:p1", "旧名"))

    def test_sleep_switch_edits_the_real_list(self):
        self.enterContext(mock.patch.object(launch.plugins, "ask", side_effect=lambda hook, *a, **k: sleep_hooks.set_exempt(*a) if hook == "session.set_sleep_exempt"
                                              else sleep_hooks.exempt_names() if hook == "session.sleep_exempt_names" else k.get("default")))
        ask = lambda **data: web.save(Request(path="/bots/save", data=data))
        ask(name="甲助手", hub="work", no_sleep_tip=True)
        made = next(b for b in store.list_profiles() if b["name"] == "甲助手")
        self.assertIn("甲助手", sleep_hooks.exempt_names())
        self.assertEqual(ask(id=made["id"], name="乙助手", no_sleep_tip=True).status, 200)
        self.assertNotIn("甲助手", sleep_hooks.exempt_names())
        self.assertIn("乙助手", sleep_hooks.exempt_names())


if __name__ == "__main__":
    unittest.main()
