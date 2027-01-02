"""mirror_model_switch 单测：白名单、忙/不支持拒绝、发送—验证—重试一次—失败、settings 还原接入、并发串行。herdr 与终端全部用 FakeTerm 模拟。"""
import json
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_draft as mirror_draft  # noqa: E402
import tower_app.features.web.chat.mirror_model_settings as ms  # noqa: E402
import tower_app.features.web.chat.mirror_model_switch as sw  # noqa: E402
from tests import claude_models_env as cenv  # noqa: E402

setUpModule = cenv.module()

PANE = {"id": "w1:p1", "agent": "claude", "status": "空闲", "name": "#9 测试", "sid": "s-1"}
SNAP = {"exists": True, "keys": {"model": "fable"}}


def record(text):
    """命令自己的输出在会话记录里的真实写法：独立一条，内容就是这段字。"""
    return json.dumps({"type": "user", "message": {"role": "user", "content": f"<local-command-stdout>{text}</local-command-stdout>"}}, ensure_ascii=False, separators=(",", ":")) + "\n"


class FakeTerm:
    """模拟 claude 终端：send-text 把字放进输入框，Enter 执行 /model、/effort。swallow=前几次 Enter 被吞；lag=执行后几次轮询才看得见。"""

    def __init__(self, model="Haiku 5.5", swallow=0, lag=0, reject="", no_effect=False, transcript=True):
        self.model, self.box, self.swallow, self.lag, self.reject, self.no_effect = model, "", swallow, lag, reject, no_effect
        self.tx, self.calls, self.pending = "", [], None
        self.has_transcript = transcript
        self.effort_lines = 0  # 屏幕上已有的「Set effort level」行数

    def herdr(self, *args):
        self.calls.append(args)
        if args[:2] == ("pane", "send-text"):
            self.box = args[3]
        elif args[:2] == ("pane", "send-keys"):
            key = args[3]
            if key == "Enter" and self.box:
                if self.swallow:
                    self.swallow -= 1
                else:
                    self.run(self.box)
                    self.box = ""
            elif key == "ctrl+u":
                self.box = ""
        return True

    def run(self, cmd):
        if self.reject:
            self.out(self.reject)
        elif cmd.startswith("/model "):
            name = {"opus": "Opus 5.5", "claude-opus-5-5": "Opus 5.5", "claude-fable-5-2": "Fable 5.2", "claude-sonnet-5-5": "Sonnet 5.5", "claude-haiku-5-5": "Haiku 5.5", "sonnet": "Sonnet 5.5"}[cmd[7:]]
            self.pending = ("model", name)
            self.out(f"Set model to `{name}` and saved as your default for new sessions")
        elif cmd.startswith("/effort "):
            self.pending = ("effort", cmd[8:])
            self.out(f"Set effort level to {cmd[8:]} (saved as your default for new sessions): x")

    def out(self, text):
        if self.no_effect:
            return
        self.visible_after = self.lag
        self.new_tx = record(text)
        self.new_line = text

    # --- 读侧（被 patch 到 sw._box / sw._screen / sw._tsize / sw._tnew）
    def tick(self):
        if getattr(self, "new_line", None) is not None:
            if self.visible_after > 0:
                self.visible_after -= 1
                return
            if self.pending and self.pending[0] == "model":
                self.model = self.pending[1]
            self.tx += self.new_tx
            if self.pending and self.pending[0] == "effort":
                self.effort_lines += 1
                self.last_effort = self.pending[1]
            self.new_line = None
            self.pending = None

    def box_(self, pid, rt="claude"):
        return self.box

    def screen(self, pid):
        self.tick()
        return (f"❯ {self.box}\n──────\n  [{self.model}] │ cwd │  │ ⏱️  1m\n  ◐  ██████████ 0% │ ⚡ ██████████ 73% (1h 57m) | 7d: 85% (2d 4h)\n"
                "  ⏵⏵ bypass permissions on (shift+tab to cycle)\n") + f"  ⎿  Set effort level to {self.last_effort}\n" * self.effort_lines

    last_effort = ""

    def tsize(self, pane):
        return ("/x.jsonl", len(self.tx)) if self.has_transcript else None

    def tnew(self, tok):
        return self.tx[tok[1]:] if tok else ""

    def keys(self):
        return [c[3] for c in self.calls if c[:2] == ("pane", "send-keys")]

    def texts(self):
        return [c[3] for c in self.calls if c[:2] == ("pane", "send-text")]


class Base(unittest.TestCase):
    def setUp(self):
        sw.pending.reset()
        self.addCleanup(sw.pending.reset)
        self.t = FakeTerm()
        self.snap = mock.Mock(return_value=SNAP)
        self.rest = mock.Mock(return_value=(True, ""))
        for target, new in (("_herdr", lambda *a: self.t.herdr(*a)), ("_box", lambda p, rt="claude": self.t.box_(p)), ("_screen", lambda p: self.t.screen(p)),
                            ("_tsize", lambda p: self.t.tsize(p)), ("_tnew", lambda tok: self.t.tnew(tok)), ("_sleep", lambda s: None)):
            p = mock.patch.object(sw, target, new)
            p.start()
            self.addCleanup(p.stop)
        import tower_plugins.ai_claude.switch as claude_sw
        for target, new in (("snapshot", self.snap), ("restore", self.rest)):
            p = mock.patch.object(claude_sw, target, new)
            p.start()
            self.addCleanup(p.stop)

    def go(self, body, pane=PANE, **kw):
        return sw.switch(pane, body, **kw)


class TestReadsOnlyTheVisibleScreen(unittest.TestCase):
    def test_never_asks_for_scrollback(self):
        """会话空闲时要滚动历史，终端得往回翻，一次 1 到 2 秒，切一下要读好几遍；只读眼前这一屏是几毫秒。"""
        with mock.patch.object(sw.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="屏")) as run:
            self.assertEqual(sw._screen("w1:p1"), "屏")
        args = run.call_args[0][0]
        self.assertEqual(args[args.index("--source") + 1], "visible")
        self.assertNotIn("--lines", args)


class TestParse(unittest.TestCase):
    def test_whitelist(self):
        for m in ("opus", "fable", "sonnet", "haiku"):
            self.assertEqual(sw.parse({"model": m}), ("model", m))
        for e in ("low", "medium", "high", "xhigh", "max"):
            self.assertEqual(sw.parse({"effort": e}), ("effort", e))

    def test_rejects(self):
        bad = ({}, {"model": "gpt"}, {"model": "claude-opus-5-5"}, {"model": "opus; rm -rf /"}, {"model": "OPUS"}, {"model": "opus\n/exit"}, {"model": 1},
               {"model": None}, {"model": ["opus"]}, {"effort": "auto"}, {"effort": "ultracode"}, {"effort": "low\n"}, {"effort": "Low"}, {"effort": "/exit"},
               {"model": "opus", "effort": "low"}, {"model": "opus", "x": 1}, [], None, "opus", 3, {"cmd": "/exit"})
        for b in bad:
            self.assertIsNone(sw.parse(b), b)


class TestRefuse(Base):
    def assert_untouched(self):
        self.assertEqual(self.t.calls, [])
        self.snap.assert_not_called()

    def test_missing_pane(self):
        self.assertEqual(self.go({"model": "opus"}, None)[0], 404)
        self.assert_untouched()

    def test_non_claude_runtimes(self):
        for agent in ("pi", "opencode", None):
            code, msg = self.go({"model": "opus"}, dict(PANE, agent=agent))
            self.assertEqual(code, 403, agent)
            self.assertIn("不支持", msg)
        self.assertEqual(self.go({"model": "opus"}, dict(PANE, source="desktop"))[0], 403)
        self.assertEqual(self.go({"model": "opus"}, dict(PANE, agent="codex", source="desktop"))[0], 403)
        self.assertEqual(self.go({"model": "opus"}, dict(PANE, readonly=True))[0], 403)
        self.assert_untouched()

    def test_bad_body_never_reaches_terminal(self):
        for b in ({"model": "opus; /exit"}, {"effort": "ultracode"}, {}, None):
            self.assertEqual(self.go(b)[0], 400)
        self.assert_untouched()

    def test_confirm_state_still_refused(self):
        """等确认时必须先处理：切换命令会被确认框吃掉，照旧拒。"""
        for st in ("等确认",):
            code, msg = self.go({"effort": "low"}, dict(PANE, status=st))
            self.assertEqual(code, 409, st)
            self.assertIn("确认", msg, st)
        self.assert_untouched()

    def test_unknown_status_queues_but_never_runs(self):
        """状态认不出（空/未知）：不拒也不执行，只排队——它不会在未知状态被执行，也不会假称已切。"""
        for st in ("", None, "未知"):
            code, body = self.go({"effort": "low"}, dict(PANE, status=st))
            self.assertEqual(code, 200, st)
            self.assertTrue(json.loads(body)["queued"], st)
        self.assert_untouched()

    def test_queued_answer_says_when(self):
        code, body = self.go({"model": "opus"}, dict(PANE, status="未知"))
        self.assertEqual(code, 200)
        d = json.loads(body)
        self.assertEqual((d["ok"], d["queued"], d["when"], d["model"]), (True, True, "next-turn", "Opus 5.5"))
        self.assert_untouched()  # 排队时不发 slash、不碰 settings

    def test_queued_second_kind_keeps_first(self):
        self.go({"model": "opus"}, dict(PANE, status="未知"))
        code, body = self.go({"effort": "high"}, dict(PANE, status="未知"))
        self.assertEqual(code, 200)
        v = sw.pending.snapshot(dict(PANE, status="未知"))
        self.assertEqual([(i["kind"], i["value"]) for i in v["items"]], [("model", "opus"), ("effort", "high")])
        self.assert_untouched()

    def test_idle_and_done_allowed(self):
        for st in ("空闲", "做完"):
            self.assertEqual(self.go({"model": "sonnet"}, dict(PANE, status=st))[0], 200)
            self.t = FakeTerm()

    def test_refresh_after_waiting_for_lock(self):
        """排队等锁期间会话又变成等确认了：拿到锁后用最新状态再判一次，不写终端也不丢意向。"""
        code, body = self.go({"model": "opus"}, refresh=lambda: dict(PANE, status="等确认"))
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["queued"])
        self.assert_untouched()

    def test_refresh_pane_gone(self):
        self.assertEqual(self.go({"model": "opus"}, refresh=lambda: None)[0], 404)
        self.assert_untouched()

    def test_draft_in_input_box(self):
        self.t.box = "还没发完的话"
        code, msg = self.go({"model": "opus"})
        self.assertEqual(code, 409)
        self.assertIn("切换", msg)
        self.assertNotIn("再回来发送", msg)
        self.assertEqual(self.t.calls, [])
        self.rest.assert_not_called()

    def test_unrecognised_input_box_means_open_menu(self):
        with mock.patch.object(sw, "_box", return_value=None):
            code, msg = self.go({"model": "opus"})
        self.assertEqual(code, 409)
        self.assertIn("菜单", msg)
        self.assertEqual(self.t.calls, [])

    def test_unreadable_settings_refuses_before_send(self):
        self.snap.return_value = None
        code, msg = self.go({"model": "opus"})
        self.assertEqual(code, 502)
        self.assertIn("settings.json", msg)
        self.assertEqual(self.t.calls, [])

    def test_already_on_that_model(self):
        self.t.model = "Sonnet 5.5"
        code, body = self.go({"model": "sonnet"})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["same"])
        self.assertEqual(self.t.calls, [])
        self.snap.assert_not_called()


class TestSendVerify(Base):
    def test_commands_are_fixed_strings(self):
        want = {"opus": "/model claude-opus-5-5", "fable": "/model claude-fable-5-2", "sonnet": "/model claude-sonnet-5-5", "haiku": "/model claude-haiku-5-5"}
        for m, cmd in want.items():
            self.t = FakeTerm(model="Zzz 1")
            code, body = self.go({"model": m})
            self.assertEqual(code, 200, (m, body))
            self.assertEqual(self.t.texts(), [cmd])
            self.assertEqual(self.t.keys(), ["Enter"])
            self.assertEqual(json.loads(body)["model"], {"opus": "Opus 5.5", "fable": "Fable 5.2", "sonnet": "Sonnet 5.5", "haiku": "Haiku 5.5"}[m])
        for lv in ("low", "medium", "high", "xhigh", "max"):
            self.t = FakeTerm()
            code, body = self.go({"effort": lv})
            self.assertEqual(code, 200, (lv, body))
            self.assertEqual(self.t.texts(), [f"/effort {lv}"])
            self.assertEqual(json.loads(body)["effort"], lv)

    def test_herdr_called_with_list_args(self):
        self.go({"model": "sonnet"})
        self.assertEqual(self.t.calls[0], ("pane", "send-text", "w1:p1", "/model claude-sonnet-5-5"))
        self.assertEqual(self.t.calls[1], ("pane", "send-keys", "w1:p1", "Enter"))

    def test_brand_new_session_confirmed_from_screen(self):
        """刚开的会话：没有记录文件、底栏版式也认不出，只有屏幕上的确认行；旧的确认行不算数。"""
        line = "  ⎿  Set model to {} and saved as your default for new sessions\n"
        by = sw.by_id("claude")
        self.assertTrue(sw._applied("claude", "model", "opus", "", line.format("Opus 5.5"), "", by))
        old = line.format("Opus 5.5")
        self.assertFalse(sw._applied("claude", "model", "opus", "", old, old, by))
        self.assertFalse(sw._applied("claude", "model", "opus", "", old + line.format("Haiku 5.5"), old, by))

    def test_long_session_confirm_dialog_is_accepted_once_for_the_same_target(self):
        """长会话切换会弹确认框（实测屏幕）；目标一致才替用户按一次回车，别的框不碰。"""
        def box(target):
            return ("  Change effort level?\n  Your next response will be slower and use more tokens\n\n"
                    f"  ❯ 1. Yes, switch to {target}\n    2. No, go back\n\n  Enter to confirm · Esc to cancel\n")
        for body, target, code, enters in (({"effort": "xhigh"}, "xhigh", 200, 2), ({"model": "opus"}, "Opus 5.5", 200, 2),
                                           ({"model": "opus"}, "claude-opus-5-5", 200, 2), ({"effort": "xhigh"}, "high", 502, 1)):
            t = self.t = FakeTerm()
            state = {"open": False}
            run, herdr, screen = t.run, t.herdr, t.screen

            def fake_run(cmd):
                state.update(open=True, cmd=cmd)

            def fake_herdr(*a):
                if state["open"] and a[:2] == ("pane", "send-keys"):
                    t.calls.append(a)
                    state["open"] = False
                    if a[3] == "Enter":
                        run(state["cmd"])
                    return True
                return herdr(*a)
            t.run, t.herdr = fake_run, fake_herdr
            t.screen = lambda pid: box(target) if state["open"] else screen(pid)
            t.box_ = lambda pid, rt="claude": None if state["open"] else t.box
            self.assertEqual(self.go(body)[0], code, (body, target))
            self.assertEqual(t.keys().count("Enter"), enters, (body, target))

    def test_confirm_never_presses_for_other_or_old_dialogs(self):
        by = sw.by_id("claude")
        box = "  ❯ 1. Yes, switch to {}\n    2. No, go back\n\n  Enter to confirm · Esc to cancel\n"
        ask = lambda screen, kind, value: sw._own("claude").asking(screen, kind, value, by)
        self.assertTrue(ask(box.format("xhigh"), "effort", "xhigh"))
        self.assertTrue(ask(box.format("Opus 5.5 (1M context)"), "model", "opus"))
        self.assertTrue(ask(box.format("Opus 5.5").replace("Enter to", "enter to").replace("Esc to", "esc to"), "model", "opus"))  # 2.1.355 实测是小写
        perm = "  Do you want to proceed?\n  ❯ 1. Yes\n    2. No\n  Esc to cancel\n"
        self.assertFalse(ask("  ❯ 1. Yes, switch to xhigh\n" + perm, "effort", "xhigh"))  # 历史旧行 + 当前是权限框
        self.assertFalse(ask(box.format("xhigh") + perm, "effort", "xhigh"))
        self.assertFalse(ask(box.format("xhigh") + box.format("high"), "effort", "xhigh"))  # 只认当前这个框的目标
        self.assertTrue(ask(box.format("claude-opus-5-5"), "model", "opus"))  # 老版本显示原始编号
        for other in ("Opus 5.5 Extra", "Opus 55", "Opus 5.5 中文", "claude-opus-5-5[other]", "Opus 5.6"):
            self.assertFalse(ask(box.format(other), "model", "opus"), other)
        self.assertFalse(ask(box.format("xhigh (1M context)"), "effort", "xhigh"))
        self.assertFalse(ask(box.format("xhigh") + "❯ \n  [Opus 5.5] │ repo\n", "effort", "xhigh"))  # 框已经关了

    def test_model_removed_between_check_and_queue(self):
        gone = [sw.by_id("claude"), {}]
        with mock.patch.object(sw, "by_id", side_effect=lambda rt: gone.pop(0)):
            code, msg = self.go({"model": "opus"}, dict(PANE, status="未知"))
        self.assertEqual((code, msg), (409, sw.GONE))

    def test_success_waits_for_lagging_effect(self):
        self.t = FakeTerm(lag=4)
        code, _ = self.go({"model": "sonnet"})
        self.assertEqual(code, 200)
        self.assertEqual(self.t.keys(), ["Enter"])  # 输入框已空，只是还没生效显示：不重按

    def test_swallowed_enter_retried_once(self):
        self.t = FakeTerm(swallow=1)
        code, _ = self.go({"model": "opus"})
        self.assertEqual(code, 200)
        self.assertEqual(self.t.keys(), ["Enter", "Enter"])
        self.assertEqual(self.t.texts(), ["/model claude-opus-5-5"])  # 文字不重发

    def test_still_swallowed_after_retry_fails_without_third_try(self):
        self.t = FakeTerm(swallow=5)
        code, msg = self.go({"model": "opus"})
        self.assertEqual(code, 502)
        self.assertIn("没生效", msg)
        self.assertEqual(self.t.keys().count("Enter"), 2)
        self.assertEqual(self.t.keys()[-1], "ctrl+u")  # 命令还躺在输入框里，清掉，免得用户下条消息被拼上
        self.rest.assert_called_once()

    def test_no_effect_at_all_is_failure_not_optimistic(self):
        self.t = FakeTerm(no_effect=True)
        code, msg = self.go({"model": "opus"})
        self.assertEqual(code, 502)
        self.assertIn("没生效", msg)
        self.assertEqual(self.t.keys(), ["Enter"])  # 输入框已空：不是被吞，不重按
        self.rest.assert_called_once()

    def test_wrong_model_shown_is_failure(self):
        """footer 一直是旧模型、记录里也没有确认：失败。"""
        self.t = FakeTerm(no_effect=True, model="Haiku 5.5")
        self.assertEqual(self.go({"model": "sonnet"})[0], 502)

    def test_claude_rejects_effort(self):
        self.t = FakeTerm(reject="Invalid argument: xhigh. Valid options are: low, medium")
        code, msg = self.go({"effort": "xhigh"})
        self.assertEqual(code, 502)
        self.assertIn("Invalid argument", msg)

    def test_other_model_confirmation_not_accepted(self):
        self.t = FakeTerm()
        orig = self.t.run

        def wrong(cmd):  # 终端实际切成了别的
            self.t.pending = ("model", "Opus 5.5")
            self.t.out("Set model to `Opus 5.5` and saved as your default for new sessions")
        self.t.run = wrong
        self.assertEqual(self.go({"model": "sonnet"})[0], 502)
        del orig

    def test_effort_confirmed_by_screen_when_no_transcript(self):
        self.t = FakeTerm(transcript=False)
        self.t.last_effort = "high"
        code, body = self.go({"effort": "high"})
        self.assertEqual(code, 200)

    def test_effort_old_screen_line_does_not_count(self):
        """屏幕上早就有一条「Set effort level to high」（旧操作）；这次没生效不能算成功。"""
        self.t = FakeTerm(transcript=False, no_effect=True)
        self.t.last_effort = "high"
        self.t.effort_lines = 1
        self.assertEqual(self.go({"effort": "high"})[0], 502)

    def test_old_transcript_confirmation_does_not_count(self):
        self.t = FakeTerm(no_effect=True)
        self.t.tx = record("Set effort level to low (saved)")
        self.assertEqual(self.go({"effort": "low"})[0], 502)

    def test_send_text_failure(self):
        with mock.patch.object(sw, "_herdr", return_value=False):
            code, msg = self.go({"model": "opus"})
        self.assertEqual(code, 502)
        self.rest.assert_called_once()

    def test_enter_failure_clears_typed_command(self):
        def herdr(*a):
            self.t.herdr(*a)
            return a[3] != "Enter"
        with mock.patch.object(sw, "_herdr", herdr):
            code, msg = self.go({"model": "opus"})
        self.assertEqual(code, 502)
        self.assertIn("ctrl+u", self.t.keys())
        self.assertEqual(self.t.box, "")


class TestLockFresh(Base):
    """拿到锁之后必须用真实刷新复核身份与状态：换人 / 弹确认一律不写终端；排队里的那条只在空闲时执行。"""

    def queued(self, pane=PANE):
        v = sw.pending.snapshot(pane)
        return [(i["kind"], i["value"], i["state"]) for i in v["items"]] if v else []

    def test_immediate_path_refresh_into_confirm_queues_without_writing(self):
        code, body = self.go({"model": "opus"}, refresh=lambda: dict(PANE, status="等确认"))
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["queued"])
        self.assertEqual(self.t.calls, [])  # 等锁期间弹了确认框：一个字符都不许进终端
        self.assertEqual(self.queued(dict(PANE, status="等确认")), [("model", "opus", "queued")])

    def test_immediate_path_identity_change_blocks(self):
        for other, want in ((dict(PANE, sid="s-2"), 409), (dict(PANE, agent="codex"), 409), (dict(PANE, readonly=True), 403)):
            self.t = FakeTerm()
            code, msg = self.go({"model": "opus"}, refresh=lambda o=other: dict(o, status="空闲"))
            self.assertEqual(code, want, other)
            self.assertEqual(self.t.calls, [], other)  # 换了人 / 变只读：一个字都不写
        self.snap.assert_not_called()

    def test_apply_writes_nothing_when_lock_time_recheck_says_busy(self):
        for st in ("在跑", "等确认"):
            self.assertIsNone(sw._apply(PANE, "model", "opus", (lambda s=st: dict(PANE, status=s))))
            self.assertEqual(self.t.calls, [], st)  # 变忙/等确认：保留待执行，不注入 slash

    def test_apply_identity_change_after_lock_blocks(self):
        for other, want in ((dict(PANE, sid="s-2"), 409), (dict(PANE, agent="codex"), 409), (dict(PANE, readonly=True), 403)):
            code, _ = sw._apply(PANE, "model", "opus", lambda o=other: dict(o, status="空闲"))
            self.assertEqual(code, want, other)
            self.assertEqual(self.t.calls, [], other)

    def test_apply_pane_gone_after_lock(self):
        self.assertEqual(sw._apply(PANE, "model", "opus", lambda: None)[0], 404)
        self.assertEqual(self.t.calls, [])

    def test_apply_runs_on_the_fresh_pane(self):
        code, _ = sw._apply(PANE, "model", "opus", lambda: dict(PANE, status="空闲"))
        self.assertEqual(code, 200)
        self.assertEqual(self.t.texts(), ["/model claude-opus-5-5"])

    def test_pending_keeps_intent_when_recheck_says_busy(self):
        sw.pending.put(dict(PANE, status="在跑"), "model", "opus")
        sw.pending.run(dict(PANE, status="空闲"), lambda p, k, v: sw._apply(p, k, v, lambda: dict(PANE, status="在跑")), sw.IDLE)
        self.assertEqual(self.t.calls, [])
        self.assertEqual(self.queued(), [("model", "opus", "queued")])  # 留着，下次刷新再说

    def wait_idle(self):
        for _ in range(200):
            if not sw.pending.INFLIGHT:
                return
            threading.Event().wait(0.02)

    def test_deferred_thread_rechecks_before_writing(self):
        release = threading.Event()
        self.addCleanup(release.set)
        sw.pending.put(dict(PANE, status="在跑"), "model", "opus")
        self.assertTrue(sw.deferred(dict(PANE, status="空闲"), lambda: (release.wait(5), dict(PANE, status="在跑"))[1]))
        release.set()
        self.wait_idle()
        self.assertEqual(self.t.calls, [])
        self.assertEqual(self.queued(), [("model", "opus", "queued")])

    def test_deferred_thread_applies_when_refresh_still_idle_and_same_session(self):
        sw.pending.put(dict(PANE, status="在跑"), "model", "opus")
        self.assertTrue(sw.deferred(dict(PANE, status="空闲"), lambda: dict(PANE, status="空闲")))
        self.wait_idle()
        self.assertEqual(self.t.texts(), ["/model claude-opus-5-5"])
        self.assertEqual(self.queued(), [])


class TestFreshFromRealSource(Base):
    """复核必须来自绕过 2 秒缓存的实时源，而且要发生在 pane 锁之后：缓存说旧人空闲、实时已换人/已弹确认，一律 0 写。"""

    def cache(self, pane=PANE):
        """模拟 2 秒发现缓存：一直是旧身份、旧状态（stale）。"""
        return lambda: dict(pane, status="空闲")

    def queued(self, pane=PANE):
        v = sw.pending.snapshot(pane)
        return [(i["kind"], i["value"], i["state"]) for i in v["items"]] if v else []

    def test_immediate_path_ignores_stale_cache_and_sees_new_owner(self):
        """缓存说 idle 同人，实时源已换 sid：409，一个字符不写。"""
        self.assertEqual(self.go({"model": "opus"}, refresh=lambda: dict(PANE, sid="s-2"))[0], 409)
        self.assertEqual(self.t.calls, [])

    def test_immediate_path_ignores_stale_cache_and_sees_confirm(self):
        """缓存说 idle 同人，实时源已弹确认框：排队，不写终端。"""
        code, body = self.go({"model": "opus"}, refresh=lambda: dict(PANE, status="等确认"))
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["queued"])
        self.assertEqual(self.t.calls, [])

    def test_apply_ignores_stale_cache_and_sees_new_id(self):
        """deferred 执行：pane 号被别的会话复用（id 不可比就当成已变）→ 绝不往新占者终端写。"""
        self.assertEqual(sw._apply(PANE, "model", "opus", lambda: dict(PANE, id="w1:p9"))[0], 409)
        self.assertEqual(self.t.calls, [])

    def test_refresh_happens_after_inner_pane_lock(self):
        """刷新必须在 pane 锁里做：不先拿锁就取快照，等于锁外判完再写，等锁期间换人/开跑全漏。"""
        order = []
        real = mirror_draft.pane_lock

        def lock(pid):
            order.append(("lock", pid))
            return real(pid)

        def refresh():
            order.append(("refresh", ""))
            return dict(PANE, status="空闲")

        with mock.patch.object(mirror_draft, "pane_lock", lock):
            self.assertEqual(sw._apply(PANE, "model", "opus", refresh)[0], 200)
        names = [name for name, _ in order]
        self.assertIn("lock", names, order)
        self.assertGreater(names.index("refresh"), names.index("lock"), order)

    def test_switch_path_refresh_also_inside_pane_lock(self):
        order = []
        real = mirror_draft.pane_lock

        def lock(pid):
            order.append("lock")
            return real(pid)

        with mock.patch.object(mirror_draft, "pane_lock", lock):
            self.assertEqual(self.go({"model": "opus"}, refresh=lambda: (order.append("refresh"), dict(PANE, status="空闲"))[1])[0], 200)
        self.assertGreater(order.index("refresh"), order.index("lock"), order)

    def test_deferred_thread_reads_real_source_not_cache(self):
        """deferred 的 refresh 每次触发都去实时源：缓存旧 idle，worker 拿锁时实时已忙 → 不写、意向留着。"""
        stale, live = self.cache(), {"pane": dict(PANE, status="在跑")}
        sw.pending.put(dict(PANE, status="在跑"), "model", "opus")
        self.assertTrue(sw.deferred(dict(PANE, status="空闲"), lambda: live["pane"]))
        self.wait_idle()
        self.assertEqual(self.t.calls, [])
        self.assertEqual(self.queued(), [("model", "opus", "queued")])
        self.assertEqual(stale()[ "status"], "空闲")  # 旧缓存确实是 idle，证明拦下来的是实时源

    def wait_idle(self):
        for _ in range(200):
            if not sw.pending.INFLIGHT:
                return
            threading.Event().wait(0.02)


if __name__ == "__main__":
    unittest.main()
