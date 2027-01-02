"""会话在跑时直接切模型 / 思考档位（Claude）：不排队、只在输入框里正好是这条命令时按回车、绝不裸按 Esc、不把任务自己的输出当回执。
终端行为照真会话实测（Claude Code 2.1.358）模拟：/effort 只在屏幕上多一行确认、不写会话记录；/model 先弹「Switch model?」。"""
import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_effort_note as note  # noqa: E402
import tower_app.features.web.core.mirror_approve as appr  # noqa: E402
import tower_app.features.web.chat.mirror_model_switch as sw  # noqa: E402
from tests.test_mirror_model_switch import PANE, SNAP, Base, FakeTerm  # noqa: E402
from tests import claude_models_env as cenv  # noqa: E402

setUpModule = cenv.module()

RUN = dict(PANE, status="在跑")


RULE = "─" * 60
EFFORT_OK = "Set effort level to high (saved as your default for new sessions): x"


def tool(text):
    """任务自己读到、打印出来的同样一段字：在工具结果里。"""
    return json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": f"<local-command-stdout>{text}</local-command-stdout>"}]}}, separators=(",", ":")) + "\n"


class LiveTerm(FakeTerm):
    """屏幕照真画面排：任务输出、转圈那行、确认字样（紧贴输入框上边线）、输入框、底栏。
    land=字打进去后输入框里实际是什么；late=打完字后头几次读到的（机器忙、重画慢）；asks=切换框里写的目标（默认就是要切的）；
    hint=切换框下面有没有按键提示（2.1.325 没有）；mode=底栏里的权限模式；tx_noise / log=任务自己写进会话记录 / 屏幕的东西；
    notice=上次切换留下的确认字样；menu=回车之后弹出了认不出的框（比如权限框）；typed=第一次回车被吞后有人在终端接着打的字；
    ended=命令执行时这一轮刚好结束了：确认字样改为写进对话和会话记录，输入框上方没有。"""

    def __init__(self, land=None, late=(), asks="", hint=True, mode="bypass permissions", tx_noise="", log="", notice="", menu=False, typed="", ended=False, **kw):
        super().__init__(**kw)
        self.ended = ended
        self.land, self.late, self.asks, self.hint, self.mode = land, list(late), asks, hint, mode
        self.tx_noise, self.log, self.notice, self.menu, self.typed = tx_noise, log, notice, menu, typed
        self.dialog, self.blocked, self.shown = "", False, []

    def herdr(self, *args):
        if self.dialog and args[:2] == ("pane", "send-keys"):
            self.calls.append(args)
            cmd, self.dialog = self.dialog, ""
            if args[3] == "Enter":
                super().run(cmd)
            return True
        eaten = self.swallow
        super().herdr(*args)
        if args[:2] == ("pane", "send-text"):
            self.shown = list(self.late)
            if self.land is not None:
                self.box = self.land
        if self.swallow < eaten:
            self.box, self.typed = self.box + self.typed, ""
        return True

    def run(self, cmd):
        self.tx, self.sent = self.tx + self.tx_noise, cmd
        self.blocked = self.menu
        if cmd.startswith("/model ") and not self.no_effect:
            self.dialog = cmd
        else:
            super().run(cmd)

    def out(self, text):
        super().out(text)
        if not self.ended:
            self.new_tx = ""

    def tick(self):
        line = getattr(self, "new_line", None)
        super().tick()
        if line is not None and self.new_line is None and self.ended:
            self.log += f"❯ {self.sent}\n  ⎿  {line}\n"
        elif line is not None and self.new_line is None:
            self.notice = line.replace("`", "")

    def box_(self, pid, rt="claude"):
        if self.shown:
            return self.shown.pop(0)
        return None if self.dialog or self.blocked else self.box

    def screen(self, pid):
        self.tick()
        if self.dialog:
            tail = "\n   Enter to confirm · Esc to cancel\n" if self.hint else ""
            return f"{self.log}▔▔▔▔\n   Switch model?\n   This conversation is cached for the current model.\n\n   ❯ 1. Yes, switch to {self.asks or 'Opus 5.5'}\n     2. No, go back\n{tail}"
        return (f"{self.log}✳ Scurrying… (6s · ↓ 82 tokens)\n  {self.notice}\n{RULE}\n❯ {self.box}\n{RULE}\n"
                f"  [{self.model}] │ cwd │  │ ⏱️  1m\n  ◐  ██████████ 0% │ ⚡ ██████████ 73% (1h 57m) | 7d: 85% (2d 4h)\n"
                f"  ⏵⏵ {self.mode} on (shift+tab to cycle) · esc to interrupt · ← 3 agents\n")


class TestRunning(Base):
    def setUp(self):
        super().setUp()
        self.t = LiveTerm()
        p = mock.patch.object(note, "remember")
        self.noted = p.start()
        self.addCleanup(p.stop)

    def test_effort_is_switched_at_once(self):
        code, body = self.go({"effort": "high"}, RUN)
        self.assertEqual(code, 200, body)
        d = json.loads(body)
        self.assertEqual((d["effort"], d["next"], "queued" in d), ("high", True, False))  # Claude 一轮内锁定档位：下一句起用
        self.assertEqual((self.t.texts(), self.t.keys()), (["/effort high"], ["Enter"]))
        self.assertIsNone(sw.pending.snapshot(RUN))
        self.rest.assert_called_once_with(SNAP)

    def test_model_is_switched_at_once_and_its_dialog_confirmed(self):
        code, body = self.go({"model": "opus"}, RUN)
        self.assertEqual(code, 200, body)
        d = json.loads(body)
        self.assertEqual((d["model"], d["next"], "queued" in d), ("Opus 5.5", False, False))  # 模型这一轮下一步就用
        self.assertEqual((self.t.texts(), self.t.keys()), (["/model claude-opus-5-5"], ["Enter", "Enter"]))
        self.assertEqual(self.t.model, "Opus 5.5")

    def test_idle_switch_never_says_next_message(self):
        self.t = FakeTerm()
        self.assertIs(json.loads(self.go({"effort": "high"})[1])["next"], False)

    def test_started_running_while_waiting_for_the_lock(self):
        code, body = self.go({"effort": "low"}, PANE, refresh=lambda: dict(RUN))
        self.assertEqual((code, json.loads(body)["next"]), (200, True))
        self.assertEqual(self.t.texts(), ["/effort low"])

    def test_text_swallowed_by_a_dialog_is_queued_without_enter(self):
        """打字那一下刚好弹了确认框：字没进输入框，这时回车等于替用户点「同意」。"""
        self.t = LiveTerm(land="")
        code, body = self.go({"effort": "high"}, RUN)
        self.assertEqual((code, json.loads(body)["queued"]), (200, True))
        self.assertEqual(self.t.keys(), [])
        self.rest.assert_called_once_with(SNAP)
        self.assertEqual([(i["kind"], i["value"]) for i in sw.pending.snapshot(RUN)["items"]], [("effort", "high")])

    def test_slow_redraw_is_waited_for(self):
        """机器忙时，打进去的字要过一会儿才露面：多等等，别当成被框吃掉、把命令落在人家输入框里。"""
        self.t = LiveTerm(late=["", None, "", ""])
        code, body = self.go({"effort": "high"}, RUN)
        self.assertEqual((code, "queued" in json.loads(body)), (200, False))
        self.assertEqual((self.t.keys(), self.t.box), (["Enter"], ""))

    def test_command_already_lying_in_the_box_is_just_entered(self):
        """上次没来得及按的同一条命令还躺在输入框里：不用再打一遍，按回车就行。"""
        for pane in (RUN, PANE):
            self.t = LiveTerm()
            self.t.box = "/effort high"
            self.assertEqual(self.go({"effort": "high"}, pane)[0], 200)
            self.assertEqual((self.t.texts(), self.t.keys()), ([], ["Enter"]))
        self.t = LiveTerm(model="Opus 5.5")  # 模型已经是它了，也别把这行字晾在人家输入框里
        self.t.box = "/model claude-opus-5-5"
        self.assertEqual(self.go({"model": "opus"}, RUN)[0], 200)
        self.assertEqual(self.t.box, "")

    def test_command_that_fell_into_a_question_is_wiped(self):
        """打字那一下刚好弹出选择题：字落进「自己填」那一栏（真会话实测），不回车，清掉。"""
        self.t = LiveTerm(land="")
        self.t.screen = lambda pid: "Ask · Color\n  Pick a color\n    1. Red\n  ❯ 5. /effort high\n  ↑/↓ to navigate · enter to submit\n"
        self.assertTrue(json.loads(self.go({"effort": "high"}, RUN)[1])["queued"])
        self.assertEqual(self.t.keys(), ["ctrl+u"])

    def test_someone_typing_in_the_terminal_is_left_alone(self):
        self.t = LiveTerm(land="先别急/effort high")
        code, msg = self.go({"effort": "high"}, RUN)
        self.assertEqual(code, 502)
        self.assertIn("/effort high", msg)
        self.assertEqual(self.t.keys(), [])  # 不回车、不清别人的字
        self.assertEqual(self.t.box, "先别急/effort high")

    def test_command_wrapped_by_a_narrow_window_is_still_ours(self):
        self.t = LiveTerm(land="/effort\nhigh")
        self.t.run = lambda cmd: FakeTerm.run(self.t, "/effort high")
        self.assertEqual(self.go({"effort": "high"}, RUN)[0], 200)
        self.assertEqual(self.t.keys(), ["Enter"])

    def test_never_presses_esc_into_a_running_turn(self):
        """没生效又认不出输入框：空闲时按 Esc 关菜单，在跑时 Esc 会把这一轮打断。"""
        self.t = LiveTerm(no_effect=True, menu=True)
        self.assertEqual(self.go({"effort": "high"}, RUN)[0], 502)
        self.assertEqual(self.t.keys(), ["Enter"])
        self.t = LiveTerm(no_effect=True, menu=True)
        self.assertEqual(self.go({"effort": "high"})[0], 502)
        self.assertEqual(self.t.keys(), ["Enter", "esc"])

    def test_our_own_switch_dialog_is_closed_when_target_differs(self):
        """切换框写的不是要切的目标：不确认，按 Esc 关掉（实测只关框、不打断这一轮）。"""
        for hint in (True, False):
            self.t = LiveTerm(asks="Opus 5.6", hint=hint)
            self.assertEqual(self.go({"model": "opus"}, RUN)[0], 502)
            self.assertEqual(self.t.keys(), ["Enter", "esc"])
            self.assertEqual((self.t.dialog, self.t.model), ("", "Haiku 5.5"))

    def test_older_dialog_without_key_hints_is_confirmed_too(self):
        self.t = LiveTerm(hint=False)
        self.assertEqual(self.go({"model": "opus"}, RUN)[0], 200)
        self.assertEqual((self.t.keys(), self.t.model), (["Enter", "Enter"], "Opus 5.5"))

    def test_command_left_in_the_box_is_cleared(self):
        self.t = LiveTerm(swallow=9)
        self.assertEqual(self.go({"effort": "high"}, RUN)[0], 502)
        self.assertEqual((self.t.keys(), self.t.box), (["Enter", "Enter", "ctrl+u"], ""))
        self.t = LiveTerm(swallow=9, land="/effort\nhigh")  # 窄窗口折成两行：也认得出是自己的，一行一行清
        self.assertEqual(self.go({"effort": "high"}, RUN)[0], 502)
        self.assertEqual((self.t.keys(), self.t.box), (["Enter", "Enter", "ctrl+u", "ctrl+u"], ""))

    def test_words_typed_after_a_swallowed_enter_are_not_submitted(self):
        """第一次回车被吞，有人接着在终端打字：补的那次回车会把他的半句话一起发出去，不补也不清。"""
        self.t = LiveTerm(swallow=1, typed=" 然后看看")
        self.assertEqual(self.go({"effort": "high"}, RUN)[0], 502)
        self.assertEqual((self.t.keys(), self.t.box), (["Enter"], "/effort high 然后看看"))

    def test_transcript_noise_from_the_running_task_is_ignored(self):
        """任务正在读这份代码：会话记录里新出现的「Set model to…」「Unknown command」不是这次的回执。"""
        self.t = LiveTerm(tx_noise=tool("Set model to `Opus 5.5` and saved as your default"))
        self.assertEqual(self.go({"model": "opus"}, RUN)[0], 200)
        self.assertEqual((self.t.keys(), self.t.dialog), (["Enter", "Enter"], ""))  # 真确认了，没把切换框晾在那
        self.t = LiveTerm(tx_noise=tool("Unknown command: /x"), lag=2)
        self.assertEqual(self.go({"effort": "high"}, RUN)[0], 200)
        wrote = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "input": {"content": f"<local-command-stdout>{EFFORT_OK}</local-command-stdout>"}}]}}, separators=(",", ":")) + "\n"
        for noise in (tool(EFFORT_OK), wrote):  # 后一种：任务自己写了个以这段标记开头的文件
            self.t = LiveTerm(tx_noise=noise, no_effect=True)
            self.assertEqual(self.go({"effort": "high"}, RUN)[0], 502)

    def test_turn_ending_at_that_moment_still_counts(self):
        """点的时候在跑，命令执行时这一轮刚好结束（真会话碰到过）：确认字样写进对话和会话记录，不在输入框上方。"""
        for body in ({"effort": "high"}, {"model": "opus"}):
            self.t = LiveTerm(ended=True, mode="auto mode")
            code, out = self.go(body, RUN)
            self.assertEqual((code, "queued" in out), (200, False), body)
        self.t = LiveTerm(ended=True, reject="Model 'x' not found")
        code, msg = self.go({"effort": "high"}, RUN)
        self.assertEqual(code, 502)
        self.assertIn("not found", msg)

    def test_turn_starting_at_that_moment_is_remembered_too(self):
        """反过来：点的时候空闲，刚好又跑起来（后台任务收工会自己接着跑）：终端不写记录，状态行一样得靠记号。"""
        self.t = LiveTerm()
        self.assertEqual(self.go({"effort": "high"}, PANE)[0], 200)
        self.noted.assert_called_once_with("/x.jsonl", 0, "effort", "high")

    def noisy(self, log, **kw):
        self.t = LiveTerm(no_effect=True, **kw)
        real = self.t.run
        self.t.run = lambda cmd: (real(cmd), setattr(self.t, "log", log))

    def test_same_words_printed_by_the_task_are_not_a_receipt(self):
        """任务正在读这份代码，屏幕上冒出一模一样的字：命令其实没生效，不能报成功。"""
        for mode in ("bypass permissions", "auto mode"):  # 后一种底栏认不出模型，只剩确认字样可看
            self.noisy("  Set model to Opus 5.5 and saved as your default for new sessions\n", mode=mode)
            self.assertEqual(self.go({"model": "opus"}, RUN)[0], 502, mode)
        self.noisy(f"  {EFFORT_OK}\n")
        self.assertEqual(self.go({"effort": "high"}, RUN)[0], 502)
        self.noted.assert_not_called()

    def test_status_line_reads_the_screen_afresh_after_a_switch(self):
        """状态行读屏有 5 秒缓存：切完不清，期间别的数据一变，就把旧模型又送到页面上。"""
        key = (RUN["id"], ("claude", "s-1", "t1"))
        appr._screen_cache[key] = (time.monotonic(), "旧底栏")
        self.addCleanup(appr._screen_cache.pop, key, None)
        self.t = LiveTerm()
        self.assertEqual(self.go({"model": "opus"}, RUN)[0], 200)
        self.assertNotIn(key, appr._screen_cache)

    def test_readable_footer_beats_a_notice_left_from_last_time(self):
        self.t = LiveTerm(notice="Set model to Opus 5.5 and saved as your default for new sessions", no_effect=True)
        self.assertEqual(self.go({"model": "opus"}, RUN)[0], 502)

    def test_unreadable_footer_falls_back_to_the_notice(self):
        self.t = LiveTerm(mode="auto mode")
        self.assertEqual(self.go({"model": "opus"}, RUN)[0], 200)

    def test_notice_left_from_last_time_does_not_hide_a_swallowed_enter(self):
        """上次切到 high 的字样还挂着，这次回车又被吞了：命令还在输入框里就不算切成。"""
        self.t = LiveTerm(notice=EFFORT_OK, swallow=1)
        self.assertEqual(self.go({"effort": "high"}, RUN)[0], 200)
        self.assertEqual((self.t.keys(), self.t.box), (["Enter", "Enter"], ""))

    def test_waiting_for_confirmation_is_still_refused(self):
        self.assertEqual(self.go({"effort": "high"}, dict(PANE, status="等确认"))[0], 409)
        code, body = self.go({"effort": "high"}, RUN, refresh=lambda: dict(PANE, status="等确认"))
        self.assertEqual((code, json.loads(body)["queued"], self.t.calls), (200, True, []))

    def test_draft_in_the_terminal_is_still_protected(self):
        self.t.box = "写到一半"
        self.assertEqual(self.go({"effort": "high"}, RUN)[0], 409)
        self.assertEqual(self.t.calls, [])

    def test_status_bar_remembers_a_mid_turn_switch(self):
        """在跑时切换，终端不往会话记录写任何东西：得自己记下来，不然状态行会弹回旧值。"""
        self.go({"effort": "high"}, RUN)
        self.noted.assert_called_once_with("/x.jsonl", 0, "effort", "high")
        self.noted.reset_mock()
        self.go({"model": "opus"}, RUN)
        self.noted.assert_called_once_with("/x.jsonl", 0, "model", "claude-opus-5-5")
        self.noted.reset_mock()
        self.t = LiveTerm(no_effect=True)
        self.go({"effort": "low"}, RUN)
        self.t = LiveTerm(transcript=False)
        self.go({"effort": "low"}, RUN)
        self.noted.assert_not_called()


class TestOlderQueue(Base):
    """之前排着的切换遇上这次直接切。"""

    def setUp(self):
        super().setUp()
        self.t = LiveTerm()

    def items(self):
        v = sw.pending.snapshot(RUN)
        return [(i["kind"], i["value"]) for i in v["items"]] if v else []

    def test_same_kind_is_dropped_so_it_cannot_switch_back(self):
        sw.pending.put(RUN, "effort", "max")
        self.assertEqual(self.go({"effort": "low"}, RUN)[0], 200)
        self.assertEqual(self.items(), [])

    def test_other_kind_is_kept(self):
        sw.pending.put(RUN, "effort", "max")
        self.assertEqual(self.go({"model": "opus"}, RUN)[0], 200)
        self.assertEqual(self.items(), [("effort", "max")])

    def test_effort_waits_behind_a_queued_model(self):
        """换模型会把档位带回那个模型的默认档，所以档位必须排在它后面。"""
        sw.pending.put(RUN, "model", "opus")
        self.assertTrue(json.loads(self.go({"effort": "low"}, RUN)[1])["queued"])
        self.assertEqual((self.items(), self.t.calls), ([("model", "opus"), ("effort", "low")], []))

    def test_queued_switch_already_picked_up_loses_to_the_new_choice(self):
        """排着的 max 已被后台领走、还在等锁，这时直接点 low：max 不能晚一步又写回去。"""
        idle, order = dict(PANE), []
        sw.pending.put(idle, "effort", "max")

        def run_one(pane, kind, value):
            order.append(self.go({"effort": "low"}, RUN)[0])
            return sw._apply(pane, kind, value)
        sw.pending.INFLIGHT.add(idle["id"])
        sw.pending.run(idle, run_one, sw.IDLE)
        self.assertEqual((order, self.t.texts(), self.items()), ([200], ["/effort low"], []))


if __name__ == "__main__":
    unittest.main()
