"""闲置会话自动休眠与按需原地唤醒全链路单测（只 mock herdr / 外部 I/O，不 mock 内部私有函数）。"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_remote as R  # 初始化 scripts 导入路径
from tower_plugins.messages import say as say_mod
from tower_plugins.parking import park_service
from tower_app.features.sessions import session_ready, session_wake
from tower_app.features.sessions.rule_guards import stray_guard
from tower_app.features.web.core import mirror_plugins
from tower_plugins.sleep import (
    mirror_sleep_api as api,
    mirror_sleep_ui as ui,
    sleep_daemon as daemon,
    sleep_guard as guard,
    sleep_ops as ops,
    sleep_store as store,
)
from tower_app.features.web.chat import mirror_send
from tower_app.features.web.core import mirror_approve as appr, mirror_features as features, mirror_route_table as rt
from tower_app.features.web.home import mirror_session_discovery as disc


def _ok(stdout=""):
    return mock.Mock(returncode=0, stdout=stdout, stderr="")


SHELL = json.dumps({"result": {"process_info": {"shell_pid": 9, "foreground_process_group_id": 9, "foreground_processes": []}}})  # 终端回到了命令行


def _fail(stderr="err", rc=1):
    return mock.Mock(returncode=rc, stdout="", stderr=stderr)


class SleepTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.sleep_dir = Path(self._tmp.name) / "sleep"
        self.log_file = Path(self._tmp.name) / "session-sleep.log"
        p = mock.patch.dict(os.environ, {
            "TOWER_SLEEP_DIR": str(self.sleep_dir),
            "TOWER_SLEEP_LOG": str(self.log_file),
        })
        p.start()
        self.addCleanup(p.stop)
        self.enterContext(mock.patch.multiple(session_ready, BOX_SECONDS=0, landed=lambda *a, **kw: True, _reader=lambda rt: None))  # 这里的终端没有画面，送没送到在 test_session_gate 里测
        self.pane = {
            "id": "w1:p1", "name": "#9 演示会话", "status": "空闲",
            "agent": "claude", "sid": "sid-1", "cwd": "/tmp/demo",
            "workspace_id": "w1", "tab_id": "w1:t1",
        }


class TestSleepConfigAndGuard(SleepTestBase):
    def test_defaults_and_exact_blacklist_matching(self):
        cfg = store.get_config()
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["idle_minutes"], 60)
        for name in ("工作总管", "个人总管", "部署台", "单部署多用户", "语音前台"):
            self.assertIn(name, cfg["blacklist"])

        # 短词不误伤包含子串的普通会话
        cfg_short = {**cfg, "blacklist": ["总管"]}
        self.assertFalse(store.is_blacklisted({**self.pane, "name": "#9 修总管页面"}, cfg_short))
        self.assertTrue(store.is_blacklisted({**self.pane, "name": "#9 总管"}, cfg_short))
        self.assertTrue(store.is_blacklisted({**self.pane, "name": "工作总管"}, cfg))

        self.assertEqual(api.post_config({"idle_minutes": 4})[0], 400)
        self.assertEqual(api.post_config({"idle_minutes": 1441})[0], 400)
        code, body = api.post_config({"idle_minutes": 30, "enabled": False})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["config"]["idle_minutes"], 30)

        cfg2, exempt = store.toggle_blacklist("#9 演示会话")
        self.assertTrue(exempt)
        self.assertTrue(store.is_blacklisted(self.pane, cfg2))
        cfg3, exempt = store.toggle_blacklist("#9 演示会话")
        self.assertFalse(exempt)
        self.assertFalse(store.is_blacklisted(self.pane, cfg3))

    def test_guard_real_checks_without_mocking_private_helpers(self):
        now, old = 10_000.0, 6_000.0
        clean_screen = "────────────────────\n❯ \n────────────────────\n"
        draft_screen = "────────────────────\n❯ 这句还没发出去\n────────────────────\n"
        bg_screen = "────────────────────\n❯ \n· 1 shell\n"
        with mock.patch.object(appr, "read_screen", return_value=clean_screen), \
                mock.patch.object(appr, "waiting_ask", return_value=False), \
                mock.patch.object(park_service, "list_status", return_value=[]):
            self.assertEqual(guard.can_sleep(self.pane, now=now, last_active=old)[0], True)
            self.assertEqual(guard.can_sleep({**self.pane, "name": "工作总管"}, now=now, last_active=old)[0], False)
            self.assertEqual(guard.can_sleep({**self.pane, "status": "在跑"}, now=now, last_active=old)[0], False)
            self.assertEqual(guard.can_sleep({**self.pane, "agent": "opencode"}, now=now, last_active=old)[0], False)
            self.assertEqual(guard.can_sleep(self.pane, now=now, last_active=old, viewed_panes={"w1:p1"})[0], False)
            self.assertEqual(guard.can_sleep(self.pane, now=now, last_active=now - 100)[0], False)
            # 内置子代理在跑拦截
            with_sub = {**self.pane, "builtin_subs": [{"name": "sub1", "status": "在跑"}]}
            self.assertIn("子执行者", guard.can_sleep(with_sub, now=now, last_active=old)[1])

        # 真实草稿识别拦截
        from tower_app.features.web.chat import mirror_undo
        with mock.patch.object(mirror_undo, "read_screen", return_value=draft_screen), \
                mock.patch.object(appr, "read_screen", return_value=draft_screen), \
                mock.patch.object(appr, "waiting_ask", return_value=False), \
                mock.patch.object(park_service, "list_status", return_value=[]):
            self.assertIn("未发出", guard.can_sleep(self.pane, manual=True)[1])

        # 真实后台 shell 拦截
        with mock.patch.object(appr, "read_screen", return_value=bg_screen), \
                mock.patch.object(appr, "waiting_ask", return_value=False), \
                mock.patch.object(park_service, "list_status", return_value=[]):
            self.assertIn("后台", guard.can_sleep(self.pane, manual=True)[1])

        # 真实停放中拦截（使用 park_service.list_status 真实键名 origin_pane；已 parked 不拦）
        with mock.patch.object(appr, "read_screen", return_value=clean_screen), \
                mock.patch.object(appr, "waiting_ask", return_value=False), \
                mock.patch.object(park_service, "list_status", return_value=[{"origin_pane": "w1:p1", "status": "running"}]):
            self.assertIn("停放", guard.can_sleep(self.pane, manual=True)[1])
        with mock.patch.object(appr, "read_screen", return_value=clean_screen), \
                mock.patch.object(appr, "waiting_ask", return_value=False), \
                mock.patch.object(park_service, "list_status", return_value=[{"origin_pane": "w1:p1", "status": "parked"}]):
            self.assertTrue(guard.can_sleep(self.pane, manual=True)[0])


    def test_parking_job_blocks_sleep_even_with_the_parking_plugin_off(self):
        busy = [{"origin_pane": "w1:p1", "status": "running"}]
        with mock.patch.object(appr, "read_screen", return_value="────\n❯ \n────\n"), \
                mock.patch.object(appr, "waiting_ask", return_value=False), \
                mock.patch.object(mirror_plugins, "on", side_effect=lambda p: p.id != "parking"), \
                mock.patch.object(park_service, "list_status", return_value=busy):
            self.assertIn("停放", guard.can_sleep(self.pane, manual=True)[1])
        with mock.patch.object(park_service, "list_status", side_effect=OSError("读不到")):
            with self.assertRaises(OSError):
                guard._is_parking(self.pane)


class TestSleepAndWakeOps(SleepTestBase):
    def test_resume_args_for_all_four_runtimes(self):
        cases = [
            ("claude", {"sid": "s1", "model": "m1", "effort": "high"}, ["--resume", "s1", "--model", "m1", "--effort", "high"]),
            ("codex", {"sid": "s1", "model": "m1", "effort": "high"}, ["resume", "s1", "-c", "model=m1", "-c", "model_reasoning_effort=high"]),
            ("agy", {"sid": "s1", "model": "m1", "effort": "high"}, ["--conversation", "s1", "--dangerously-skip-permissions", "--model", "m1", "--effort", "high"]),
            ("pi", {"sid": "s1", "session_path": "/tmp/pi/s1.jsonl", "model": "p/m1", "effort": "high"},
             ["--session", "/tmp/pi/s1.jsonl", "--model", "p/m1", "--thinking", "high"]),
        ]
        for rt_name, extra, want in cases:
            with self.subTest(rt=rt_name):
                snap = {"pane_id": "w1:p1", "runtime": rt_name, "name": "#9 演示", **extra}
                self.assertEqual(ops._build_resume_args(snap), want)

    def test_sleep_writes_snapshot_only_after_exit_to_avoid_discovery_race(self):
        calls, snap_during_exit = [], []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            if cmd[:3] == ["herdr", "pane", "process-info"]:
                return _ok(SHELL)
            if cmd[:3] == ["herdr", "pane", "get"]:
                # 第一次还在退出中，检查此时快照绝不能已落盘（防 discovery 误删）
                if len(snap_during_exit) == 0:
                    snap_during_exit.append(store.load_snapshot("w1:p1"))
                    return _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "agent": "claude"}}}))
                return _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "agent": None}}}))
            return _ok()

        with mock.patch.object(appr, "read_screen", return_value="❯ \n"), \
                mock.patch.object(appr, "waiting_ask", return_value=False), \
                mock.patch.object(park_service, "list_status", return_value=[]), \
                mock.patch("tower_app.features.web.core.mirror_transcript.transcript_path", return_value="/tmp/demo.jsonl"), \
                mock.patch("tower_app.features.web.chat.mirror_ctx.latest", return_value=(None, "claude-opus-4-6", "high", None)), \
                mock.patch("tower_app.features.web.chat.mirror_effort_note.pending_model", return_value=""), \
                mock.patch("tower_app.features.web.chat.mirror_effort_note.pending", return_value=""):
            ok, msg = ops.sleep_pane(self.pane, manual=True, run=fake_run, sleep_fn=lambda _: None)

        self.assertTrue(ok, msg)
        self.assertEqual(snap_during_exit, [None])  # 退出完成前快照未写入，彻底消除竞态
        snap = store.load_snapshot("w1:p1")
        self.assertEqual((snap["model"], snap["effort"]), ("claude-opus-4-6", "high"))
        self.assertEqual(ops._valid_model_id("Opus 4.6"), "")  # 人类展示名绝不传入 CLI
        self.assertTrue(any("asleep.sh" in " ".join(c) for c in calls))

    MOVED = """❯ /exit
▔▔▔▔▔▔▔▔▔▔▔▔
  Exiting worktree session
  You have 1 uncommitted file and 1 commit on worktree-midway. All
  will be lost if you remove.

  ❯ 1. Keep worktree    Stays at
                        /tmp/demo/.claude/wor
                        ktrees/midway
    2. Remove worktree  All changes and commits will be lost.

  enter to confirm · esc to cancel
"""

    def _sleep(self, screen, exits_on_enter):
        """假窗格：停在退出框上，收到 Enter 才退；时间由 sleep 推着走。"""
        keys, now = [], [0.0]

        def run(cmd, **kw):
            if cmd[:3] == ["herdr", "pane", "get"]:
                gone = exits_on_enter and "Enter" in keys
                return _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "agent": None if gone else "claude"}}}))
            if cmd[:3] == ["herdr", "pane", "read"]:
                return _ok(screen)
            if cmd[:3] == ["herdr", "pane", "send-keys"]:
                keys.append(cmd[4])
            return _ok()

        with mock.patch.object(guard, "can_sleep", return_value=(True, "")), \
                mock.patch.object(ops.time, "monotonic", side_effect=lambda: now[0]):
            got = ops.sleep_pane(self.pane, manual=True, run=run, sleep_fn=lambda s: now.__setitem__(0, now[0] + s))
        return got, keys

    def _rows(self, **pane):
        """列表对账一次，返回这个窗格的那一行。"""
        api_ = mock.Mock()
        api_.pb._herdr.side_effect = lambda kind, _: json.dumps({"result": {
            "panes": [{"pane_id": "w1:p1", "workspace_id": "w1", "cwd": "/tmp/demo", "agent_status": "unknown", **pane}],
            "workspaces": [{"workspace_id": "w1", "number": 1, "label": "甲"}]}})
        api_.DOT, api_.IDLE = {}, ("gray", "空闲")
        api_.appr.waiting_ask.return_value = False
        api_.mirror_parent.link.side_effect = lambda attach, panes, groups: groups
        return [p for _, ps in disc.build(api_) or [] for p in ps]

    def test_keep_is_confirmed_when_the_session_moved_into_a_worktree(self):
        """窗格目录还是主仓库，框里是工作区，路径还折了行：照样认得，只按一次 Enter。"""
        (ok, msg), keys = self._sleep(self.MOVED, True)
        self.assertTrue(ok, msg)
        self.assertEqual(keys[0], "Enter")
        self.assertEqual(session_wake.list_pending(), {})

    def test_only_an_active_dialog_resting_on_keep_gets_enter(self):
        remove = self.MOVED.replace("❯ 1.", "  1.").replace("  2.", "❯ 2.")
        third = self.MOVED.replace("\n\n  enter", "\n    3. Something new\n\n  enter")
        for screen in (remove, third, "```\n" + self.MOVED + "```\n", self.MOVED + "❯ 继续聊\n",
                       self.MOVED.replace("Exiting worktree session", "Other dialog"), "❯ \n"):
            with self.subTest(screen=screen[-90:]):
                (ok, _), keys = self._sleep(screen, True)
                self.assertEqual((ok, keys), (False, []))

    def test_exit_after_the_timeout_still_ends_up_sleeping(self):
        """等超时了用户才在框里选 Keep：列表不能丢这一行，要补成休眠。"""
        (ok, msg), _ = self._sleep("认不出的新框", False)
        self.assertEqual((ok, msg), (False, ops.TIMED_OUT))
        self.assertIsNone(store.load_snapshot("w1:p1"))
        for status in ("blocked", "idle", "done"):  # 还停在确认框上：先不动
            self.assertEqual([r["status"] == "休眠" for r in self._rows(agent="claude", agent_status=status)], [False])
        for _ in range(2):  # 补完以后每次对账都还在
            row = self._rows(agent=None)[0]
            self.assertEqual((row["name"], row["status"], row["sid"]), ("#9 演示会话", "休眠", "sid-1"))
        self.assertNotIn("timed_out", store.load_snapshot("w1:p1"))
        self._rows(agent="claude", agent_session={"value": "sid-1"}, agent_status="blocked")  # 刚才只是一时没认出助手
        self.assertIsNone(store.load_snapshot("w1:p1"))
        self.assertEqual(self._rows(agent=None)[0]["status"], "休眠")  # 真退出了还能再补

    def test_one_failed_lookup_or_a_bad_note_never_loses_the_row_or_the_list(self):
        seen = []

        def run(cmd, **kw):
            if cmd[:3] == ["herdr", "pane", "get"]:
                seen.append(1)
                return _fail() if len(seen) == 1 else _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "agent": None}}}))
            return _ok()

        with mock.patch.object(guard, "can_sleep", return_value=(True, "")):
            self.assertTrue(ops.sleep_pane(self.pane, manual=True, run=run, sleep_fn=lambda _: None)[0])
            store.clear_snapshot("w1:p1")
            gone = lambda cmd, **kw: _fail() if cmd[1] == "pane" else _ok()
            self.assertFalse(ops.sleep_pane(self.pane, manual=True, run=gone, sleep_fn=lambda _: None)[0])
        self.assertEqual(self._rows(agent=None)[0]["status"], "休眠")  # 一直问不到，后来看见已是空壳
        store.clear_snapshot("w1:p1")
        session_wake.save_pending("w1:p1", {"sid": "sid-1", "runtime": "claude", "slept_at": "坏的"})
        self.assertEqual(self._rows(agent="claude")[0]["id"], "w1:p1")

    def test_time_to_exit_restarts_after_keep_is_confirmed(self):
        """框 15 秒才出来：确认后还给足时间退，不接着用快到头的那点时间。"""
        now, keys = [0.0], []

        def run(cmd, **kw):
            if cmd[:3] == ["herdr", "pane", "get"]:
                return _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "agent": None if keys and now[0] > keys[0] + 10 else "claude"}}}))
            if cmd[:3] == ["herdr", "pane", "read"]:
                return _ok(self.MOVED if now[0] > 15 else "❯ ")
            if cmd[:3] == ["herdr", "pane", "send-keys"]:
                keys.append(now[0])
            return _ok()

        with mock.patch.object(guard, "can_sleep", return_value=(True, "")), \
                mock.patch.object(ops.time, "monotonic", side_effect=lambda: now[0]):
            ok, msg = ops.sleep_pane(self.pane, manual=True, run=run, sleep_fn=lambda s: now.__setitem__(0, now[0] + s))
        self.assertTrue(ok, msg)

    def test_working_again_or_another_session_or_a_day_later_drops_the_pending_note(self):
        t = time.time()
        snap = {"runtime": "claude", "sid": "sid-1", "name": "甲", "slept_at": t}
        for case, pane, extra in (("又干活了", {"agent": "claude", "agent_status": "working"}, {"timed_out": True}),
                                  ("看板重启过，没标超时", {"agent": "claude", "agent_status": "working"}, {"slept_at": t - 300}),
                                  ("换了会话", {"agent": "claude", "agent_session": {"value": "sid-2"}}, {}),
                                  ("隔了两天", {"agent": None}, {"slept_at": 1.0})):
            with self.subTest(case):
                session_wake.save_pending("w1:p1", {**snap, **extra})
                for later in (0, 5):
                    with mock.patch.object(session_wake.time, "time", return_value=t + later):
                        self._rows(**pane)
                self.assertEqual(self._rows(agent=None), [])
        with self.subTest("退出途中闪了一下在跑"):
            session_wake.save_pending("w1:p1", {**snap, "timed_out": True})
            self._rows(agent="claude", agent_status="working")
            self.assertEqual(self._rows(agent=None)[0]["status"], "休眠")

    def test_every_way_of_waking_drops_the_pending_note(self):
        """唤醒过就不欠补记了：之后用户自己退出，不该又冒出一行休眠。"""
        snap = {"runtime": "claude", "sid": "sid-1", "name": "甲", "slept_at": time.time()}
        for case, answers in (("正常唤醒", [None, "claude"]), ("早就在跑", ["claude"]), ("窗格没了", [])):
            with self.subTest(case):
                store.save_snapshot("w1:p1", snap)
                session_wake.save_pending("w1:p1", snap)
                left = list(answers)

                def run(cmd, **kw):
                    if cmd[:3] == ["herdr", "pane", "get"]:
                        return _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "agent": left.pop(0), "agent_session": {"value": "sid-1"}}}})) if left else _fail()
                    return _ok()

                ops.wake_pane("w1:p1", run=run)
                self.assertEqual((session_wake.list_pending(), store.load_snapshot("w1:p1")), ({}, None))

    def test_cancelling_for_background_tasks_drops_the_pending_note(self):
        from tower_app.features.sessions.resident import resident_restart_tasks as tasks
        with mock.patch.object(tasks, "has_frame", return_value=True):
            (ok, msg), keys = self._sleep("有定时任务", False)
        self.assertEqual((ok, msg, keys, session_wake.list_pending()), (False, ops.STAYS, ["Escape"], {}))

    def _state(self, root, name):
        tree = {"worktreeName": name, "worktreePath": f"{root}/.claude/worktrees/{name}", "originalCwd": str(root)} if name else None
        return json.dumps({"type": "worktree-state", "worktreeSession": tree}) + "\n"

    def test_the_last_enter_or_leave_line_decides_the_worktree(self):
        log = Path(self._tmp.name) / "s.jsonl"
        talk = json.dumps({"type": "user", "message": {"content": '说到 "type":"worktree-state" 而已'}}) + "\n"
        for case, lines, want in (("还在里面", [self._state("/r", "a"), self._state("/r", "b"), talk], "b"),
                                  ("已经出来", [self._state("/r", "a"), self._state("/r", None), talk], None),
                                  ("从没进过", [talk], None), ("空文件", [], None),
                                  ("最后一行没写完", [self._state("/r", "a"), '{"type":"worktree-state","worktr'], "a")):
            with self.subTest(case):
                log.write_text("".join(lines), encoding="utf-8")
                self.assertEqual(ops._worktree(str(log)).get("name"), want)
        self.assertEqual(ops._worktree("/没有这个文件"), {})
        state = {"worktreeName": "a", "worktreePath": "/r/.claude/worktrees/a"}
        for tree, want in (({**state, "enteredExisting": True}, {"name": "a", "path": state["worktreePath"], "existing": True}),
                           (state, {"name": "a", "path": state["worktreePath"], "existing": False}), ("坏的", {"name": None, "path": None})):
            log.write_text(json.dumps({"type": "worktree-state", "worktreeSession": tree}) + "\n", encoding="utf-8")
            self.assertEqual(ops._worktree(str(log)), want)  # 现成的要认出来：误当自己建的，退出时会连分支删掉

    def _repo(self):
        root = Path(self._tmp.name).resolve() / "repo"
        (root / ".git").mkdir(parents=True)
        (root / "web").mkdir()
        for name in ("fix", "feat+x", "中文 名"):
            (root / ".claude/worktrees" / name).mkdir(parents=True)
            (root / ".claude/worktrees" / name / ".git").write_text("gitdir: x")
        (root / ".claude/worktrees/empty").mkdir()
        return root

    def test_waking_goes_back_into_the_same_worktree(self):
        """在隔离工作区里睡的，醒来要回到那里：位置要在发 /exit 之前读，选保留退出时会再写一行「已离开」。"""
        root, log, starts = self._repo(), Path(self._tmp.name) / "s.jsonl", []
        log.write_text(self._state(root, "fix"), encoding="utf-8")

        def run(cmd, **kw):
            if cmd[:3] == ["herdr", "agent", "prompt"]:
                log.write_text(log.read_text(encoding="utf-8") + self._state(root, None), encoding="utf-8")
            if cmd[:3] == ["herdr", "agent", "start"]:
                starts.append(cmd)
            if cmd[:3] == ["herdr", "pane", "get"]:
                return _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "cwd": str(root), "agent": "claude" if starts else None, "agent_session": {"value": "s1"}}}}))
            return _ok()

        with mock.patch.object(guard, "can_sleep", return_value=(True, "")), \
                mock.patch.object(ops, "_detect_model_effort", return_value=("m1", "high", str(log))):
            self.assertTrue(ops.sleep_pane(self.pane, manual=True, run=run, sleep_fn=lambda _: None)[0])
        self.assertEqual(ops.wake_pane("w1:p1", run=run)[:2], (True, "已唤醒"))
        self.assertEqual(starts[0][-2:], ["--worktree", "fix"])

    def test_only_a_real_worktree_of_this_repo_is_passed_back(self):
        """不是现成工作区时 Claude 会另建一个并重置同名分支，名字不合规它起不来：这些都不带，照实说。"""
        root = self._repo()
        at = lambda name, **kw: {"name": name, "path": str(root / ".claude/worktrees" / name.replace("/", "+")), **kw}
        other = Path(self._tmp.name) / "other"
        (other / ".git").mkdir(parents=True)
        for case, tree, cwd, want in (
                ("在仓库根", at("fix"), root, "fix"), ("在子目录", at("fix"), root / "web", "fix"), ("名字带斜杠", at("feat/x"), root, "feat/x"),
                ("只剩空目录", at("empty"), root, None), ("整个没了", at("gone"), root, None), ("名字不合规", at("中文 名"), root, None),
                ("进的是现成的", at("fix", existing=True), root, None), ("窗口在别的仓库", at("fix"), other, None),
                ("不在默认位置", {"name": "other", "path": str(other)}, root, None),
                ("字段缺失", {"name": None, "path": None}, root, None), ("字段是坏的", "坏的", root, None)):
            with self.subTest(case):
                args, why = session_wake.worktree_args({"runtime": "claude", "worktree": tree}, str(cwd))
                self.assertEqual((args, bool(why)), (["--worktree", want] if want else [], not want))
        self.assertEqual(session_wake.worktree_args({"runtime": "claude"}, "/x"), ([], ""))  # 旧快照没有这一项
        self.assertEqual(session_wake.worktree_args({"runtime": "claude", "worktree": at("fix")}, at("fix")["path"]), ([], ""))  # 窗口本来就在里面
        for tree, want in ((at("fix"), False), (at("empty"), True)):
            store.save_snapshot("w1:p1", {"runtime": "claude", "cwd": str(root), "worktree": tree})
            with mock.patch.object(session_wake, "_pane_info", return_value={"cwd": str(root)}):
                self.assertEqual(session_wake.would_stray("w1:p1"), want)
            with mock.patch.object(session_wake, "_pane_info", return_value={"cwd": str(other)}):
                self.assertTrue(session_wake.would_stray("w1:p1"), "窗口后来换了目录，按此刻的算")
        self.assertFalse(session_wake.would_stray("w1:没睡"))
        store.clear_snapshot("w1:p1")
        falling = {"runtime": "claude", "cwd": str(root), "worktree": at("empty"), "slept_at": time.time()}
        for extra, want in (({}, True), ({"timed_out": True}, False)):  # 正在睡下去的也拦；没退成、还醒着的不拦
            session_wake.save_pending("w1:p1", {**falling, **extra})
            with mock.patch.object(session_wake, "_pane_info", return_value={"cwd": str(root)}):
                self.assertEqual(session_wake.would_stray("w1:p1"), want)

    def test_a_message_still_goes_through_when_waking_strays(self):
        """叫醒后回不到原工作区：话照常送到，同时交代它先回去再动手。"""
        tree = {"name": "gone", "path": "/没有/.claude/worktrees/gone"}
        for send in (lambda run: say_mod.deliver("w1:p1", "w1:p0", "总管", "改代码", run=run)[0],
                     lambda run: mirror_send.send({**self.pane, "sleeping": True}, "改代码")[0] == 202):
            calls = []

            def run(cmd, **kw):
                calls.append(cmd)
                up = any(c[1:3] == ["agent", "start"] for c in calls)
                return _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "cwd": "/tmp", "agent": "claude" if up else None,
                                                           "agent_session": {"value": "s1"} if up else None}}}))

            store.save_snapshot("w1:p1", {"runtime": "claude", "sid": "s1", "name": "甲", "worktree": tree})
            real = session_wake.wake_pane
            with mock.patch.object(session_wake, "wake_pane", side_effect=lambda pid, **kw: real(pid, run=run)), \
                    mock.patch.object(mirror_send, "_send_to_pane", return_value=(202, "已发送")):
                self.assertTrue(send(run))
            start = next(c for c in calls if c[1:3] == ["agent", "start"])
            hook = json.loads(start[start.index("--settings") + 1])["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
            ask = lambda cwd: subprocess.run(hook, shell=True, input=json.dumps({"cwd": cwd}), capture_output=True, text=True).stdout
            self.assertIn(tree["path"], json.loads(ask("/tmp"))["hookSpecificOutput"]["permissionDecisionReason"])
            gone = subprocess.run(hook.replace("stray_guard.py", "没有这个.py"), shell=True, input="{}", capture_output=True, text=True)
            self.assertEqual((gone.returncode, gone.stdout), (0, ""), "脚本没了也不能把它的动作全拦死")

    def test_a_strayed_session_is_stopped_once_before_it_touches_anything(self):
        root = self._repo()
        home, mark = root / ".claude/worktrees/fix", Path(self._tmp.name) / "mark"
        ask = lambda cwd, now, tree=home: stray_guard.check({"cwd": str(cwd)}, mark, str(tree), "原因", now)
        mark.write_text("")
        self.assertIn(f"EnterWorktree（path={home}）", ask(root, 100))
        self.assertTrue(ask(root, 101))  # 同一批并排发的也拦
        self.assertEqual((ask(root, 110), mark.exists()), ("", False))  # 说过了还要做：用户可能就想在这里
        mark.write_text("")
        self.assertEqual((ask(home / "web", 100), mark.exists(), ask(root, 100)), ("", False, ""))  # 已经回去了，以后不再管
        mark.write_text("")
        self.assertIn("先告诉用户", ask(root, 100, root / ".claude/worktrees/gone"))

    def test_the_page_keeps_its_session_while_waking(self):
        """助手起来了、会话号还没认出来的空档：列表仍给原会话，页面不闪成「未就绪」；发送也等认出来才放行。"""
        store.save_snapshot("w1:p1", {"runtime": "claude", "sid": "s1", "name": "甲", "cwd": "/tmp"})
        started, seen, polls = [], [], []
        pane = lambda: {"pane_id": "w1:p1", "workspace_id": "w1", "cwd": "/tmp", "agent": "claude" if started else None,
                        "agent_status": "idle", "agent_session": {"value": "s1"} if len(polls) > 3 else None}

        def run(cmd, **kw):
            if cmd[1:3] == ["agent", "start"]:
                started.append(cmd)
            if cmd[1:3] == ["pane", "get"]:
                if started:
                    polls.append(1)
                    seen.append([(r["sid"], r["identity_pending"]) for r in self._rows(**pane())])
                return _ok(json.dumps({"result": {"pane": pane()}}))
            return _ok()

        with mock.patch.object(session_wake.time, "sleep"):
            self.assertEqual(ops.wake_pane("w1:p1", run=run)[:2], (True, "已唤醒"))
        self.assertEqual((len(polls), seen), (4, [[("s1", False)]] * 4))
        self.assertIsNone(store.load_snapshot("w1:p1"))
        self.assertFalse(session_wake.waking({"waking_at": time.time() - 61}))  # 没叫成的不会一直占着
        self.assertFalse(session_wake.waking({}))

    def test_wake_verifies_ready_and_types_nothing_extra(self):
        store.save_snapshot("w1:p1", {
            "pane_id": "w1:p1", "runtime": "claude", "sid": "sid-1",
            "cwd": "/tmp/demo", "name": "#9 演示\n会话", "model": "claude-sonnet-4-6", "effort": "high",
        })
        calls, started = [], [False]

        def fake_run(cmd, **kw):
            calls.append(cmd)
            if cmd[:3] == ["herdr", "agent", "start"]:
                started[0] = True
                return _ok()
            if cmd[:3] == ["herdr", "pane", "get"]:
                return _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "agent": "claude" if started[0] else None, "agent_session": {"value": "s1"}}}}))
            return _ok()

        ok, msg, pid = ops.wake_pane("w1:p1", run=fake_run)
        self.assertEqual((ok, pid), (True, "w1:p1"))
        self.assertIsNone(store.load_snapshot("w1:p1"))
        self.assertEqual([c for c in calls if c[1:3] == ["pane", "send-keys"]], [])  # 名字恢复时自己会带回来，不用再敲

    def test_wake_fails_clearly_when_pane_gone(self):
        store.save_snapshot("w1:p9", {"pane_id": "w1:p9", "runtime": "claude", "sid": "s9", "name": "#9 消失"})
        ok, msg, _ = ops.wake_pane("w1:p9", run=lambda cmd, **kw: _fail("not found"))
        self.assertFalse(ok)
        self.assertIn("已关闭", msg)
        self.assertIsNone(store.load_snapshot("w1:p9"))


class TestAutoWakeAndModularity(SleepTestBase):
    def test_msg_say_auto_wakes_by_name_and_reports_failure(self):
        store.save_snapshot("w1:p1", {"pane_id": "w1:p1", "runtime": "claude", "sid": "s1", "name": "#9 演示会话"})
        sent, started = [], [False]

        def fake_run(cmd, **kw):
            sent.append(cmd)
            if cmd[:3] == ["herdr", "agent", "start"]:
                started[0] = True
                return _ok()
            if cmd[:3] == ["herdr", "pane", "get"]:
                return _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "agent": "claude" if started[0] else None, "agent_session": {"value": "s1"}}}}))
            return _ok()

        ok, err = say_mod.deliver("#9 演示会话", "w1:p0", "总管", "醒醒干活", run=fake_run)
        self.assertTrue(ok, err)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertIn("step=wake_start", log)
        self.assertIn("step=wake_done", log)
        prompt_cmd = next(c for c in sent if c[:3] == ["herdr", "agent", "prompt"])
        self.assertEqual(prompt_cmd[3], "w1:p1")

        store.save_snapshot("w1:p2", {"pane_id": "w1:p2", "runtime": "claude", "sid": "s2", "name": "#2 坏窗"})
        ok2, err2 = say_mod.deliver("w1:p2", "w1:p0", "总管", "你好", run=lambda cmd, **kw: _fail("boom"))
        self.assertFalse(ok2)
        self.assertIn("自动唤醒失败", err2)

    def test_standalone_process_still_refreshes_the_idle_clock(self):
        code = ("from unittest import mock; from tower_plugins.messages import say as s;"
                "print(s.deliver('w1:p1','w1:p0','总管','hi',run=lambda c,**k: mock.Mock(returncode=0,stdout='',stderr='')))")
        flags = Path(self._tmp.name) / "features.json"
        flags.write_text("{}")
        got = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                             cwd=Path(__file__).resolve().parents[1], env={**os.environ, "TOWER_FEATURES_FILE": str(flags)})
        self.assertIn("True", got.stdout, got.stderr)
        self.assertIn("w1:p1", json.loads((self.sleep_dir / "activity.json").read_text()))

    def test_web_send_auto_wakes_and_reports_502_on_failure(self):
        store.save_snapshot("w1:p1", {"pane_id": "w1:p1", "runtime": "claude", "sid": "s1", "name": "#9 演示会话"})
        with mock.patch.object(session_wake, "wake_pane", return_value=(False, "原窗格已关闭", "w1:p1")):
            code, msg = mirror_send.send({**self.pane, "sleeping": True}, "继续")
        self.assertEqual(code, 502)
        self.assertIn("自动唤醒失败", msg)

        with mock.patch.object(session_wake, "wake_pane", return_value=(True, "已唤醒", "w1:p1")) as wk, \
                mock.patch.object(mirror_send, "_send_to_pane", return_value=(202, "已发送")):
            code, msg = mirror_send.send({**self.pane, "sleeping": True}, "继续")
        self.assertEqual(code, 202)
        wk.assert_called_once(); self.assertEqual(wk.call_args.args, ("w1:p1",))

    def test_sleeping_session_still_auto_wakes_when_plugin_is_off(self):
        feat = Path(self._tmp.name) / "features.json"
        feat.write_text('{"sleep": false}', encoding="utf-8")
        store.save_snapshot("w1:p1", {"pane_id": "w1:p1", "runtime": "claude", "sid": "s1", "name": "#9 演示会话"})
        with mock.patch.dict(os.environ, {"TOWER_FEATURES_FILE": str(feat)}):
            features.reset()
            try:
                self.assertFalse(features.enabled("sleep"))
                self.assertIn("w1:p1", session_wake.list_sleeping())
                with mock.patch.object(session_wake, "wake_pane", return_value=(True, "已唤醒", "w1:p1")) as wk, \
                        mock.patch.object(mirror_send, "_send_to_pane", return_value=(202, "已发送")):
                    code, _ = mirror_send.send({**self.pane, "sleeping": True}, "继续")
                self.assertEqual(code, 202)
                wk.assert_called_once(); self.assertEqual(wk.call_args.args, ("w1:p1",))
            finally:
                features.reset()

    def test_modular_feature_switch_and_optional_route(self):
        self.assertTrue(any(p.id == "sleep" for p in mirror_plugins.ALL))
        self.assertEqual(rt.optional_get("/sleep/config"), "sleep")
        self.assertEqual(rt.optional_post("/sleep/config"), "sleep")
        self.assertIn("唤醒会话", ui.button("w1:p1", {"sleeping": True, "name": "#9 演示会话"}))
        self.assertIn("__tnSleepSync", ui.JS)
        from tower_app.features.web.chat import mirror_ui_ctl
        self.assertIn("window.__tnSleepSync", mirror_ui_ctl.CTL_JS)
        self.assertIn("window.__tnPoll", mirror_ui_ctl.CTL_JS)

    def test_sleeping_sessions_are_folded_and_excluded_from_hub_counts(self):
        from tower_app.features.web.home import mirror_list, mirror_ui_hub as hub_ui
        awake_w = {**self.pane, "id": "w1:p1", "name": "#1 活工作", "status": "在跑", "hub": "work", "color": "var(--run)"}
        sleep_w = {**self.pane, "id": "w1:p2", "name": "#2 睡工作", "status": "休眠", "hub": "work", "color": "var(--faint)", "sleeping": True}
        awake_p = {**self.pane, "id": "w1:p3", "name": "#3 活个人", "status": "空闲", "hub": "personal", "color": "var(--faint)"}
        sleep_p = {**self.pane, "id": "w1:p4", "name": "#4 睡个人", "status": "休眠", "hub": "personal", "color": "var(--faint)", "sleeping": True}

        tabs_html = hub_ui.tabs({"work": [("w1", [awake_w, sleep_w])], "personal": [("w1", [awake_p, sleep_p])]}, set())
        self.assertIn('data-hub-count="all">2<', tabs_html)
        self.assertIn('data-hub-count="work">1<', tabs_html)
        self.assertIn('data-hub-count="personal">1<', tabs_html)

        groups = [("w1", [awake_w, sleep_w, awake_p, sleep_p])]
        states = {"w1:p1": "run", "w1:p2": "idle", "w1:p3": "idle", "w1:p4": "idle"}
        html_out = mirror_list._rows(groups, selected="w1:p1", pins=(), states=states, fold=True)
        self.assertIn('class="idlefold sleepfold"', html_out)
        self.assertIn("休眠 1", html_out)
        self.assertEqual(html_out.count('class="ct sl-mark"'), 2)  # 休眠会话副行各自带月亮图标
        self.assertNotIn('data-key="sleep:work" data-hub="work" open>', html_out)

        # 折叠摘要行保持运行时图标，不再放月亮图标
        from tower_app.features.web.home import mirror_idle
        four = [{**sleep_w, "id": f"w1:s{i}"} for i in range(4)]
        fold4 = mirror_idle.fold(four, "sleep:work", lambda p: "", label="休眠", cls="idlefold sleepfold")
        self.assertNotIn('class="sl-ico"', fold4)
        self.assertIn("+1", fold4)

        html_sel = mirror_list._rows(groups, selected="w1:p2", pins=(), states=states, fold=True)
        self.assertIn('data-key="sleep:work" data-hub="work" open>', html_sel)

        # 全置顶都休眠时，不再给普通活会话多印「全部会话」标题
        html_pin_sleep = mirror_list._rows(groups, selected="w1:p1", pins=("w1:p2",), states=states, fold=True)
        self.assertNotIn("<h3>全部会话</h3>", html_pin_sleep)

        # 前端自动排序保留 sleepfold 在底部、选中项不被 idleApply 合上、左栏右键支持一键休眠/唤醒
        from tower_app.features.web.home import mirror_autosort, mirror_ui_linetag, mirror_ui_rowtips
        self.assertIn("details.stale,details.sleepfold", mirror_autosort.JS)
        self.assertIn("details.idlefold:not(.sleepfold)", mirror_autosort.JS)
        self.assertIn('!!d.querySelector("a.sel")', mirror_ui_rowtips.ROW_JS)
        self.assertIn("ltSleep", mirror_ui_linetag.LT_JS)
        self.assertIn("休眠会话", mirror_ui_linetag.LT_JS)
        self.assertIn('class="mi"', ui.menu_item("w1:p1", {"sleeping": False}))

    def test_agent_label_strict_lowercase_ascii_and_length_limit(self):
        import re
        valid = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
        for snap in (
            {"pane_id": "w3J:p4CC", "name": "#P 中文窗口"},
            {"pane_id": "###中文!!!", "name": "纯中文"},
            {"pane_id": "W" + "A1b2" * 20, "name": "超长窗格"},
            {"pane_id": "", "name": ""},
        ):
            label = ops._agent_label(snap)
            self.assertRegex(label, valid, f"非法 agent_label: {label!r}")
        self.assertEqual(ops._agent_label({"pane_id": "w3J:p4CC"}), "wake-w3j-p4cc")

    def test_daemon_scan_marks_suggestions_and_never_auto_sleeps(self):
        daemon._VIEWED.clear()
        now = 20_000.0
        store.touch_activity("w1:p1", now - 4000)
        daemon.touch_viewed("w1:p2")
        p2 = {**self.pane, "id": "w1:p2", "name": "#10 在看"}
        p3 = {**self.pane, "id": "w1:p3", "name": "工作总管"}
        store.touch_activity("w1:p2", now - 4000)
        store.touch_activity("w1:p3", now - 4000)
        with mock.patch.object(appr, "read_screen", return_value="❯ \n"), \
                mock.patch.object(appr, "waiting_ask", return_value=False), \
                mock.patch.object(park_service, "list_status", return_value=[]), \
                mock.patch.object(ops, "sleep_pane", return_value=(True, "已休眠")) as sp:
            suggested = daemon.scan_once(lambda: [("w1", [self.pane, p2, p3])], now=now)
        # 绝不自动休眠，只标建议（含正在查看的闲置会话），免休眠名单不标
        sp.assert_not_called()
        self.assertEqual(set(suggested), {"w1:p1", "w1:p2"})
        self.assertIsNotNone(store.get_suggestion("w1:p1"))
        self.assertIsNotNone(store.get_suggestion("w1:p2"))
        self.assertIsNone(store.get_suggestion("w1:p3"))

        # 关闭建议开关后巡检会清空既有建议
        store.save_config({"enabled": False})
        with mock.patch.object(ops, "sleep_pane") as sp2:
            self.assertEqual(daemon.scan_once(lambda: [("w1", [self.pane, p2])], now=now), [])
        sp2.assert_not_called()
        self.assertEqual(store.get_suggestions(), {})

    def test_suggest_dismiss_activity_and_ui_rendering(self):
        store.set_suggestion("w1:p1", 75, name="#9 演示会话", ts=1000.0)
        with mock.patch.object(appr, "read_screen", return_value="❯ \n"), \
                mock.patch.object(appr, "waiting_ask", return_value=False), \
                mock.patch.object(park_service, "list_status", return_value=[]):
            info = api.info_for_pane(self.pane)
        self.assertTrue(info["suggested"])
        self.assertEqual(info["idle_minutes_actual"], 75)

        bar = ui.suggest_bar("w1:p1", info)
        self.assertIn('id="sl-suggest"', bar)
        self.assertNotIn(" hidden", bar)
        self.assertIn("已闲置 1 小时 15 分", bar)
        self.assertIn("data-sl-sug-sleep", bar)
        self.assertIn("data-sl-sug-dismiss", bar)

        # 侧栏副行渲染建议休眠轻角标，且整行带 is-sleep-sug 变灰样式类
        from tower_app.features.web.home import mirror_list, mirror_ui_rowtips
        sug_pane = {**self.pane, "hub": "work", "color": "var(--faint)", "sleep_suggested": True}
        row_html = mirror_list._rows([("w1", [sug_pane])], selected="", pins=(), states={"w1:p1": "idle"}, fold=False)
        self.assertIn('class="ct sl-mark sl-sug-mark"', row_html)
        self.assertIn("is-sleep-sug", row_html)
        self.assertIn(".pr.is-sleep-sug>a", mirror_ui_rowtips.ROW_CSS)
        self.assertIn(".pr.is-sleeping>a", mirror_ui_rowtips.ROW_CSS)

        # 点「暂不」后清除建议并刷新活跃时间
        code, body = api.post_dismiss("w1:p1")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["ok"])
        self.assertIsNone(store.get_suggestion("w1:p1"))
        self.assertIn("w1:p1", store.get_activity_map())

        # 发消息（touch_activity）也能立刻消除建议
        store.set_suggestion("w1:p1", 80, name="#9 演示会话")
        store.touch_activity("w1:p1")
        self.assertIsNone(store.get_suggestion("w1:p1"))

        # 加入免休眠名单（post_exempt）与手动休眠（save_snapshot）都能立刻清建议
        store.set_suggestion("w1:p1", 80, name="#9 演示会话")
        code_ex, _ = api.post_exempt("w1:p1", {"exempt": True}, lambda: [("w1", [self.pane])])
        self.assertEqual(code_ex, 200)
        self.assertIsNone(store.get_suggestion("w1:p1"))
        store.toggle_blacklist("#9 演示会话", exempt=False)

        store.set_suggestion("w1:p1", 80, name="#9 演示会话")
        store.save_snapshot("w1:p1", {"pane_id": "w1:p1", "runtime": "claude", "sid": "sid-1"})
        self.assertIsNone(store.get_suggestion("w1:p1"))
        store.clear_snapshot("w1:p1")

        # scan_once 会清理已关闭窗格的孤儿建议
        store.set_suggestion("w9:gone", 90, name="#99 已关")
        daemon.scan_once(lambda: [("w1", [self.pane])], now=20_000.0)
        self.assertIsNone(store.get_suggestion("w9:gone"))

        # 路由正则支持 sleep-dismiss
        self.assertEqual(rt.post_target("/s/w1%3Ap1/sleep-dismiss")[1][1], "chat.action.sleep_dismiss")

        # 会话列表和对话页经插件口子拿到建议；关掉建议就都没有
        from tower_plugins.sleep import hooks
        store.set_suggestion("w1:p1", 80, name="#9 演示会话")
        marked = hooks.suggested()
        self.assertTrue(marked(self.pane))
        self.assertFalse(marked({**self.pane, "id": "w1:p9"}))
        self.assertIn("建议休眠", hooks.chat_notice({**self.pane, "sid": "s"}, {"sleep": {"suggested": True}}, "tok", False))
        self.assertEqual(hooks.chat_notice({**self.pane, "sid": "s"}, {}, "tok", True), "")
        store.save_config({"enabled": False})
        self.assertIsNone(hooks.suggested())

    def test_claude_stale_footer_agents_does_not_block_sleep_but_real_bg_still_blocks(self):
        """Claude 底栏残留 `← 3 agents`（已无在跑子任务）不应误拦休眠；真有 shell/在途 agent 仍须拦。"""
        import tower_app.features.web.chat.mirror_background as bg
        import tower_app.features.web.home.line_bg as line_bg

        pane = {**self.pane, "agent": "claude", "status": "做完", "builtin_subs": []}
        zero_pending = {"agents": 0, "shells": 0, "monitors": 0}
        with mock.patch.object(guard, "_is_parking", return_value=False), \
             mock.patch.object(guard, "_is_waiting_ask", return_value=False), \
             mock.patch.object(guard, "_has_draft", return_value=False):
            # 1) Claude 底栏有 ← 3 agents，但 shells=0 且 line_bg.pending 无在途任务 -> 允许休眠
            with mock.patch.object(bg, "footer", return_value={"shells": 0, "agents": 3}), \
                 mock.patch.object(line_bg, "pending", return_value=zero_pending):
                ok, reason = guard.can_sleep(pane, manual=True)
                self.assertEqual((ok, reason), (True, ""))
            # 2) Claude 有真后台 shell -> 拦
            with mock.patch.object(bg, "footer", return_value={"shells": 1, "agents": 3}), \
                 mock.patch.object(line_bg, "pending", return_value=zero_pending):
                ok, reason = guard.can_sleep(pane, manual=True)
                self.assertEqual((ok, reason), (False, "有后台命令或子任务在运行"))
            # 3) Claude 账本里真有在途 subagent -> 拦
            with mock.patch.object(bg, "footer", return_value={"shells": 0, "agents": 1}), \
                 mock.patch.object(line_bg, "pending", return_value={"agents": 1, "shells": 0, "monitors": 0}):
                ok, reason = guard.can_sleep(pane, manual=True)
                self.assertEqual((ok, reason), (False, "有后台命令或子任务在运行"))
            # 4) 非 Claude 运行时底栏报 agents>0 -> 仍按原口径拦
            codex_pane = {**pane, "agent": "codex"}
            with mock.patch.object(bg, "footer", return_value={"shells": 0, "agents": 1}), \
                 mock.patch.object(line_bg, "pending", return_value=zero_pending):
                ok, reason = guard.can_sleep(codex_pane, manual=True)
                self.assertEqual((ok, reason), (False, "有后台命令或子任务在运行"))

    def test_sleep_uses_agent_prompt_for_exit_and_logs_cmd_stderr_on_failure(self):
        """休眠退出必须用 herdr agent prompt /exit（不能用 pane send-keys /exit），失败须记 rc 与 stderr。"""
        calls = []

        def ok_run(cmd, **kw):
            calls.append(cmd)
            if cmd[:3] == ["herdr", "pane", "process-info"]:
                return _ok(SHELL)
            if cmd[:3] == ["herdr", "pane", "get"]:
                return _ok(json.dumps({"result": {"pane": {"pane_id": "w1:p1", "agent": None}}}))
            return _ok()

        with mock.patch.object(guard, "can_sleep", return_value=(True, "")):
            ok, msg = ops.sleep_pane(self.pane, manual=True, run=ok_run, sleep_fn=lambda _: None)
        self.assertTrue(ok, msg)
        self.assertIn(["herdr", "agent", "prompt", "w1:p1", "/exit"], calls)
        self.assertFalse(any(c[:3] == ["herdr", "pane", "send-keys"] and "/exit" in c for c in calls))
        self.assertTrue(any(c[:3] == ["herdr", "pane", "run"] and "asleep.sh" in " ".join(c) for c in calls))

        store.clear_snapshot("w1:p1")
        with mock.patch.object(guard, "can_sleep", return_value=(True, "")):
            ok2, msg2 = ops.sleep_pane(
                self.pane, manual=True,
                run=lambda cmd, **kw: _fail("invalid target: pane not ready"),
                sleep_fn=lambda _: None,
            )
        self.assertFalse(ok2)
        self.assertIn("发送退出指令失败", msg2)
        log = self.log_file.read_text(encoding="utf-8")
        self.assertIn("rc=1", log)
        self.assertIn("invalid target: pane not ready", log)

    def test_sleep_suggest_bar_formats_human_duration_and_compact_layout(self):
        """超过 60 分钟自动格式化为小时/天，提示条居中紧凑不贴边，手机端按钮 ≥40px。"""
        from tower_plugins.sleep import mirror_sleep_ui as ui

        self.assertEqual(ui.format_idle(45), "45 分钟")
        self.assertEqual(ui.format_idle(60), "1 小时")
        self.assertEqual(ui.format_idle(258), "4 小时 18 分")
        self.assertEqual(ui.format_idle(1440), "1 天")
        self.assertEqual(ui.format_idle(1560), "1 天 2 小时")
        bar = ui.suggest_bar("w1:p1", {"suggested": True, "idle_minutes_actual": 258})
        self.assertIn("已闲置 4 小时 18 分，建议休眠释放内存", bar)
        self.assertIn("margin:4px auto 6px", ui.CSS)
        self.assertIn("min-height:40px", ui.CSS)
        self.assertIn("function slDur(", ui.JS)

    def test_all_agy_launch_and_resume_entrypoints_include_skip_permissions(self):
        """全量守卫：agy 新建、恢复、休眠唤醒入口必须 100% 带 --dangerously-skip-permissions。"""
        from tower_plugins.ai_agy import records as agy_rec, tool as agy_tool

        flag = "--dangerously-skip-permissions"
        self.assertIn(flag, agy_rec.launch_args("gemini-4-neon-medium", ""))
        self.assertIn(flag, agy_rec.launch_args("", ""))
        self.assertIn(flag, agy_tool.start_args())
        self.assertIn(flag, agy_tool.resume_args("conv-1", "gemini-4-neon-medium", ""))
        snap = {"runtime": "agy", "sid": "conv-1", "model": "gemini-4-neon-medium", "effort": ""}
        self.assertIn(flag, ops._build_resume_args(snap))
        self.assertIn(flag, session_wake.build_resume_args(snap))

    def test_running_pane_clears_stale_suggestion_and_ui_prefers_fresh_say_token(self):
        """在跑会话自动清除过期休眠建议；前端优先读 #say[data-tok]、按点击元素定位提示条并友好提示 403。"""
        from tower_app.features.web.chat import mirror_ui_ctl
        from tower_plugins.sleep import mirror_sleep_ui as ui

        store.set_suggestion("w1:p1", 99, name="#9 演示会话")
        running = {**self.pane, "status": "在跑"}
        with mock.patch.object(guard, "_is_parking", return_value=False), \
             mock.patch.object(guard, "_is_waiting_ask", return_value=False), \
             mock.patch.object(guard, "_has_background", return_value=False), \
             mock.patch.object(guard, "_has_draft", return_value=False):
            info = api.info_for_pane(running)
        self.assertFalse(info["suggested"])
        self.assertIsNone(store.get_suggestion("w1:p1"))

        # 前端脚本防回归：优先取 #say[data-tok]、按 closest(".sl-sug") 定位、403 非 JSON 友好报错、在跑自动收起
        self.assertIn('document.getElementById("say")', ui.JS)
        self.assertIn('hitSleep.closest(".sl-sug")', ui.JS)
        self.assertIn('hitDismiss.closest(".sl-sug")', ui.JS)
        self.assertIn("页面凭证已更新，请刷新后重试", ui.JS)
        self.assertIn('addEventListener("submit"', ui.JS)
        self.assertIn('role="alert"', ui.suggest_bar("w1:p1", {"suggested": True}))
        self.assertIn('d.status==="在跑"', mirror_ui_ctl.CTL_JS)


if __name__ == "__main__":
    unittest.main()
