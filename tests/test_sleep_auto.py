"""自动休眠：默认关；拿不准就不睡；没睡成的歇十分钟，不耽误别人。"""
import datetime
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.sessions import ai, session_gate, session_ready, session_wake
from tower_app.features.web.chat import mirror_crons, mirror_undo
from tower_app.features.web.home import line_bg
from tower_plugins.sleep import mirror_sleep_api as api, mirror_sleep_ui as ui, sleep_auto as auto, sleep_daemon as daemon, sleep_guard as guard, sleep_ops as ops, sleep_store as store

NOW = 2_000_000_000.0
EMPTY = {"shells": 0, "agents": 0, "monitors": 0}


class AutoSleep(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_SLEEP_DIR": str(self.dir / "sleep"), "TOWER_SLEEP_LOG": str(self.dir / "s.log")}))
        self.log = self.dir / "a.jsonl"
        self.spoke(NOW - 90_000)
        self.pane = {"id": "w1:p1", "name": "#9 演示会话", "status": "空闲", "agent": "claude", "sid": "s1", "cwd": "/tmp"}
        self.argv, self.env, self.shell_env = ["claude", "--model", "opus", "--effort", "high"], "", ""
        self.real_can_sleep = guard.can_sleep
        for obj, name, value in ((auto, "_transcript", lambda _: str(self.log)), (guard, "can_sleep", mock.Mock(return_value=(True, ""))),
                                 (line_bg, "pending", mock.Mock(return_value=EMPTY)), (mirror_crons, "collect", mock.Mock(return_value=[])),
                                 (mirror_undo, "read_screen", mock.Mock(return_value="❯ \n")), (auto.ai, "fact", lambda *_: self.box)):
            self.enterContext(mock.patch.object(obj, name, value))
        self.box = lambda screen: ""
        auto._tried.clear()
        store.save_config({"auto_enabled": True})
        store.touch_activity("w1:p1", NOW - 7300)

    def spoke(self, at):
        """最后一次说话在 at；后面跟着 Claude 空着时也会补写的行，文件时间总是新的。"""
        stamp = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).isoformat()
        rows = {"type": "assistant", "timestamp": stamp, "message": {"content": "好了"}}, {"type": "custom-title", "customTitle": "甲"}
        self.log.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def run_cmd(self, cmd, **kw):
        if cmd[0] == "ps":
            return subprocess.CompletedProcess(cmd, 0, "claude " + (self.env if cmd[-1] == "11" else self.shell_env), "")
        info = {"shell_pid": 10, "foreground_processes": [{"argv": ["/x/python", "-c", "x"], "pid": 12}, {"argv": self.argv, "pid": 11}]}
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"result": {"process_info": info}}), "")

    def why(self, pane=None):
        return auto.why_not(pane or self.pane, store.get_activity_map(), now=NOW, run=self.run_cmd)

    def test_off_until_asked_and_only_offered_hours_are_kept(self):
        self.assertEqual(self.why(), "")
        fresh = store.normalize_config({"enabled": True})
        self.assertEqual((fresh["auto_enabled"], fresh["auto_hours"]), (False, 2))
        self.assertEqual(store.normalize_config({"auto_enabled": "no", "auto_hours": 1})["auto_enabled"], False)
        self.assertEqual([api.post_config(b)[0] for b in ({"auto_hours": 4}, {"auto_hours": 1}, {"auto_enabled": 1})], [200, 400, 400])
        store.save_config({"auto_enabled": False})
        with mock.patch.object(ops, "sleep_pane") as sleep:
            daemon.auto_once(lambda: self.fail("没打开就不该去查会话"))
        self.assertFalse(sleep.called)

    def test_anything_that_would_be_lost_keeps_it_awake(self):
        cases = {
            "输入框有字": lambda: setattr(self, "box", lambda s: "写了一半"),
            "输入框读不出": lambda: setattr(self, "box", lambda s: None),
            "没法读输入框": lambda: setattr(self, "box", None),
            "监视": lambda: setattr(line_bg.pending, "return_value", {**EMPTY, "monitors": 1}),
            "后台情况读不出": lambda: setattr(line_bg.pending, "return_value", {}),
            "定时任务": lambda: setattr(mirror_crons.collect, "return_value", [{"id": "a"}]),
            "手动那套说不行": lambda: setattr(guard.can_sleep, "return_value", (False, "在免休眠黑名单中")),
            "刚说过话": lambda: self.spoke(NOW - 60),
            "在带不回去的工作区里": lambda: self.log.write_text(self.log.read_text() + json.dumps({"type": "worktree-state", "worktreeSession": {
                "worktreeName": "fix", "worktreePath": "/r/.claude/worktrees/fix", "enteredExisting": True}}) + "\n"),
            "记录读不清": lambda: self.log.write_text("{坏"),
            "记录没了": lambda: self.log.unlink(),
        }
        for name, spoil in cases.items():
            with self.subTest(name):
                self.assertEqual(self.why(), "")
                spoil()
                self.assertNotEqual(self.why(), "")
                self.doCleanups()
                self.setUp()
        for extra in ({"owner": "w1:p9"}, {"readonly": True}, {"agent": "pi"}, {"id": "w1:p8"}):
            self.assertNotEqual(self.why({**self.pane, **extra}), "", extra)

    def test_a_launch_that_cannot_be_repeated_keeps_it_awake(self):
        def odd(agent, *argv):
            self.argv = [agent, *argv]
            return bool(auto.launch_problem({**self.pane, "agent": agent}, self.run_cmd))
        for agent, *argv in (("claude", "--resume", "s1", "-n", "--怪名字", "--dangerously-skip-permissions"), ("claude", "--model=opus", "先读任务书 --settings x"),
                             ("claude", "--", "--settings"), ("codex", "resume", "s1", "-c", "model=m"), ("agy", "--conversation", "c", "--effort", "high", "--dangerously-skip-permissions")):
            self.assertFalse(odd(agent, *argv), argv)
        for agent, *argv in (("claude", "--settings", "x.json"), ("claude", "--append-system-prompt=x"), ("codex", "-p", "pool"), ("codex", "-c", "sandbox=off"), ("agy", "--conversation", "c"), ("node", "x")):
            self.assertTrue(odd("claude" if agent == "node" else agent, *argv) if agent != "node" else self._no_process(), argv)

    def _no_process(self):
        self.argv = ["node", "x"]
        return bool(auto.launch_problem(self.pane, self.run_cmd))

    def test_its_own_account_keeps_it_awake_but_a_shared_one_does_not(self):
        self.env = self.shell_env = "HOME=/x ANTHROPIC_BASE_URL=https://a.example"
        self.assertEqual(self.why(), "")
        self.env = "HOME=/x ANTHROPIC_BASE_URL=https://b.example"
        self.assertIn("账号", self.why())

    def test_longest_idle_first_two_a_round_and_a_failure_rests_ten_minutes(self):
        panes = [{**self.pane, "id": f"w1:p{i}"} for i in range(1, 6)]
        for i in range(1, 6):
            store.touch_activity(f"w1:p{i}", NOW - 8000 - i)
        done = []

        def sleep(pane, **kw):
            done.append(pane["id"])
            self.assertTrue(kw["confirm"])
            return pane["id"] != "w1:p5", ""
        with mock.patch.object(ops, "sleep_pane", side_effect=sleep), mock.patch.object(auto, "launch_problem", return_value=""):
            self.assertEqual(auto.sweep(panes, now=NOW), ["w1:p4"])
            self.assertEqual(auto.sweep(panes[:3] + panes[4:], now=NOW + 60), ["w1:p3", "w1:p2"])
            auto.sweep(panes[4:], now=NOW + 700)
        self.assertEqual(done, ["w1:p5", "w1:p4", "w1:p3", "w1:p2", "w1:p5"])

    def test_it_is_asked_once_more_right_before_leaving(self):
        for status, agent, want in (("working", "claude", False), ("idle", "codex", False), ("idle", "claude", True)):
            run = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, json.dumps({"result": {"pane": {"agent": agent, "agent_status": status}}}), "")
            self.assertEqual(ops._still_idle("w1:p1", self.pane, run)[0], want)

    def test_permission_mode_is_read_past_what_follows_it_and_unreadable_keeps_it_awake(self):
        pane, run = {**self.pane, "sid": "s1"}, lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "{}", "")
        for bar, want in (("bypass permissions on · 1 shell · ← 3 agents", "bypassPermissions"), ("plan mode on", "plan"), ("manual mode on · ← 3 agents", "default"), ("", None), ("新模式 on", None), (None, None)):
            with self.subTest(bar=bar), mock.patch.object(ai, "fact", return_value=lambda s: None if bar is None else {"mode": bar}):
                self.assertEqual(ops._identity(pane, run).get("permission_mode"), want)
                if want is None:
                    with mock.patch.object(ops, "_still_idle", return_value=(True, "")), mock.patch.object(ops, "_exit_agent") as leave:
                        self.assertFalse(ops.sleep_pane(pane, confirm=True, run=run)[0])
                    self.assertFalse(leave.called)

    def nothing_else(self):
        """除了时刻，没有别的拦着它睡。"""
        return mock.patch.multiple(guard, _is_parking=lambda p: False, _is_waiting_ask=lambda p: False, _has_background=lambda p: False, _has_active_children=lambda *a: False, _has_draft=lambda p: False)

    def test_a_session_just_woken_is_not_put_back_to_sleep_by_a_scan_that_decided_earlier(self):
        """扫描判完「闲够了」才等到锁，这中间有人把它叫醒、还发了话：动手前要按最新情况再判一次。"""
        later = {"有人叫醒": lambda: session_ready.note_woke("w1:p1"), "有人发了话": lambda: store.touch_activity("w1:p1", NOW), "它刚说过话": lambda: self.spoke(NOW - 5), "照旧闲着": lambda: None}
        for name, happens in later.items():
            with self.subTest(name), mock.patch.object(auto, "launch_problem", return_value=""), mock.patch.object(ops, "_exit_agent", return_value=(False, "停")) as leave, \
                    mock.patch.object(ops, "_still_idle", side_effect=lambda *_: (happens(), (True, ""))[1]), mock.patch.object(ops, "_identity", return_value={"permission_mode": "plan"}), \
                    mock.patch.object(guard, "can_sleep", self.real_can_sleep), self.nothing_else():
                auto.sweep([self.pane], now=NOW)
                self.assertEqual(leave.called, name == "照旧闲着")
            self.doCleanups()
            self.setUp()

    def test_a_just_woken_session_rests_ten_minutes_whatever_the_idle_clock_says(self):
        pane = {**self.pane, "status": "空闲"}
        with self.nothing_else():
            real = self.real_can_sleep
            ask = lambda **kw: real(pane, now=time.time(), last_active=0, cfg=store.get_config(), **kw)[0]
            self.assertTrue(ask())
            session_ready.note_woke("w1:p1")
            self.assertEqual((ask(), ask(manual=True)), (False, True))
            os.utime(self.dir / "sleep/woke/w1_p1", (time.time() - 601,) * 2)
            self.assertTrue(ask())

    def test_idle_time_is_kept_even_with_suggestions_off(self):
        store.save_config({"enabled": False, "auto_enabled": True})
        self.assertEqual(daemon.scan_once(lambda: [("g", [{**self.pane, "id": "w1:p7"}])], now=NOW), [])
        self.assertEqual((store.get_activity_map().get("w1:p7"), store.get_suggestions()), (NOW, {}))

    def test_old_sleepers_get_the_gate_and_one_left_by_hand_stays_left(self):
        store.save_snapshot("w1:p1", {"runtime": "claude", "sid": "s1", "name": "甲"})
        info = {"shell_pid": 10, "foreground_process_group_id": 10}

        def put(pid, careful=False):
            self.assertTrue(careful, "可能有人正用着这个命令行")
            session_wake.note_gate(pid, info["shell_pid"])
        with mock.patch.object(session_gate, "process_info", side_effect=lambda *a: dict(info)), mock.patch.object(session_gate, "shut", side_effect=put) as shut:
            auto.guard_terminals()
            auto.guard_terminals()  # 用户按 Ctrl+C 回到命令行：同一个命令行不再放回去
            self.assertEqual(shut.call_count, 1)
            info.update(shell_pid=20, foreground_process_group_id=20)  # herdr 重开，换了命令行
            auto.guard_terminals()
            self.assertEqual(shut.call_count, 2)

    def test_settings_show_the_switch_and_every_choice(self):
        box = ui.dialog({})
        self.assertIn("闲置后自动休眠", box)
        self.assertEqual([f"<option value={h}>" in box for h in store.AUTO_HOURS], [True] * 4)
        self.assertNotIn("data-sl-auto checked", box)

    def test_agy_dim_placeholder_uses_ansi_screen_and_does_not_block_auto_sleep(self):
        from tower_plugins.ai_agy import switch as agy_switch

        rule = "─" * 40
        dim_placeholder = f"{rule}\n> \x1b[2mAuto mode: edits & safe commands auto-approved (shift+tab to cycle)\x1b[0m\n{rule}\n"
        real_typed = f"{rule}\n> 写了一半的话\n{rule}\n"
        agy_pane = {**self.pane, "agent": "agy"}
        self.box = agy_switch.input_text

        with mock.patch.object(mirror_undo, "read_screen", return_value=dim_placeholder) as read_ansi:
            self.assertEqual(auto.content_problem(agy_pane, str(self.log)), "")
            read_ansi.assert_called_once_with("w1:p1")

        with mock.patch.object(mirror_undo, "read_screen", return_value=real_typed):
            self.assertIn("输入框", auto.content_problem(agy_pane, str(self.log)))

    def test_sleep_guard_has_draft_ignores_dim_placeholder_for_claude_codex_agy(self):
        from tower_app.features.web.chat import mirror_draft
        from tower_plugins.ai_agy import switch as agy_switch
        from tower_plugins.ai_codex import switch as codex_switch

        rule = "─" * 40
        cases = (
            ("claude", mirror_draft.input_text,
             f"{rule}\n❯ \x1b[2mTry \"fix lint errors\"\x1b[0m\n{rule}\n",
             f"{rule}\n❯ 还没发出去的字\n{rule}\n"),
            ("codex", codex_switch.input_text,
             "› \x1b[2mAsk Codex to do anything\x1b[0m\n",
             "› 还没发出去的字\n"),
            ("agy", agy_switch.input_text,
             f"{rule}\n> \x1b[2mAuto mode: edits & safe commands auto-approved (shift+tab to cycle)\x1b[0m\n{rule}\n",
             f"{rule}\n> 还没发出去的字\n{rule}\n"),
        )
        for agent, parser, dim_screen, typed_screen in cases:
            with self.subTest(agent=agent), mock.patch.object(ai, "fact", return_value=parser):
                pane = {**self.pane, "agent": agent}
                with mock.patch.object(mirror_undo, "read_screen", return_value=dim_screen):
                    self.assertFalse(guard._has_draft(pane))
                with mock.patch.object(mirror_undo, "read_screen", return_value=typed_screen):
                    self.assertTrue(guard._has_draft(pane))


if __name__ == "__main__":
    unittest.main()
