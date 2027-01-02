"""Codex 终端会话切模型/档位：命令串、输入框识别、读回（屏幕确认行）、报错、不碰 settings.json。终端用 FakeCodex 模拟。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.ai_codex.switch as cx  # noqa: E402
import tower_plugins.ai_claude.settings as ms  # noqa: E402
import tower_app.features.web.chat.mirror_model_switch as sw  # noqa: E402
from tests import claude_models_env as cenv  # noqa: E402

setUpModule = cenv.module()

PANE = {"id": "w1:p2", "agent": "codex", "status": "空闲", "name": "#8 codex", "sid": "c-1"}
SLUGS = {m["arg"]: m["label"] for m in cx.MODELS}


def box_line(text=""):
    inner = f"\x1b[0m\x1b[48;2;1;1;1m{text}\x1b[0m" if text else "\x1b[2m\x1b[48;2;1;1;1mAsk Codex to do anything\x1b[0m"
    return f"\x1b[0m\x1b[1m\x1b[48;2;1;1;1m›\x1b[0m\x1b[48;2;1;1;1m \x1b[0m{inner}\r\n"


APPROVAL = ("  Would you like to run the following command?\n  $ touch x\n\n› 1. Yes, proceed (y)\n  2. Yes, and don't ask again (p)\n"
            "  3. No, and tell Codex what to do differently (esc)\n\n  Press enter to confirm or esc to cancel\n")


class FakeCodex:
    """pops=打字那一刻刚好弹出批准框（真会话实测：逐字打进去，字母 p / y 会被当成「同意」；整段粘贴则被忽略）。"""

    def __init__(self, model="gpt-6.1-sol", effort="medium", swallow=0, no_effect=False, pops=False):
        self.model, self.effort, self.swallow, self.no_effect = model, effort, swallow, no_effect
        self.box, self.calls, self.log = "", [], []
        self.pops, self.asking, self.approved = pops, False, False

    def herdr(self, *args):
        self.calls.append(args)
        if args[:2] == ("pane", "send-text"):
            pasted = args[3].startswith("\x1b[200~") and args[3].endswith("\x1b[201~")
            if self.pops:
                self.asking, self.approved = True, not pasted
            else:
                self.box = args[3][6:-6] if pasted else args[3]
        elif args[:2] == ("pane", "send-keys") and self.asking:
            self.approved = self.approved or args[3] == "Enter"
        elif args[:2] == ("pane", "send-keys"):
            if args[3] == "Enter" and self.box:
                if self.swallow:
                    self.swallow -= 1
                else:
                    self.run(self.box)
                    self.box = ""
            elif args[3] == "ctrl+u":
                self.box = ""
        return True

    def run(self, cmd):
        if self.no_effect:
            return
        parts = cmd.split()
        slug, level = self.model, self.effort
        for part in parts[1:]:
            if part.startswith("--reasoning="):
                level = part.split("=", 1)[1]
            else:
                slug = part
        if slug not in SLUGS:
            self.log.append(f"■ Model '{slug}' is unavailable. Use /model to see available models.")
        elif level not in ("low", "medium", "high", "xhigh", "max", "ultra"):
            self.log.append(f"■ Reasoning level '{level}' is unavailable for {slug}. Available: low, medium, high.")
        else:
            if slug != self.model and "--reasoning" not in cmd:
                level = "low"  # 换模型后回到该模型的默认档
            self.model, self.effort = slug, level
            self.log.append(f"• Model changed to {slug} {level} for this session only")

    def screen(self, pid):
        return "\n".join(self.log) + f"\n› {self.box or 'Ask Codex to do anything'}\n  {SLUGS[self.model]} {self.effort} · proj · main · Context 3% used · weekly 41% left · Main\n  ← for agents · ? for shortcuts\n"

    def ansi(self, pid):
        return "\n".join(self.log) + "\n" + (APPROVAL if self.asking else box_line(self.box))


class Base(unittest.TestCase):
    def setUp(self):
        self.t = FakeCodex()
        self.snap = mock.Mock(side_effect=AssertionError("Codex 不该碰 settings.json"))
        self.rest = mock.Mock(side_effect=AssertionError("Codex 不该碰 settings.json"))
        for name, new in (("_herdr", lambda *a: self.t.herdr(*a)), ("_screen", lambda p: self.t.screen(p)), ("appr_ansi", lambda p: self.t.ansi(p)),
                          ("_sleep", lambda s: None)):
            p = mock.patch.object(sw, name, new)
            p.start()
            self.addCleanup(p.stop)
        for name, new in (("snapshot", self.snap), ("restore", self.rest)):
            p = mock.patch.object(ms, name, new)
            p.start()
            self.addCleanup(p.stop)

    def go(self, body, pane=PANE, **kw):
        return sw.switch(pane, body, **kw)

    def keys(self):
        return [c[3] for c in self.t.calls if c[1] == "send-keys"]

    def texts(self):
        return [c[3] for c in self.t.calls if c[1] == "send-text"]


class TestPure(unittest.TestCase):
    def test_commands(self):
        by = sw.by_id("codex")
        self.assertEqual(cx.command("model", "gpt-6.1-sol", by), "/model gpt-6.1-sol")
        self.assertEqual(cx.command("model", "gpt-6-luna", by), "/model gpt-6-luna")
        self.assertEqual(cx.command("effort", "xhigh", by), "/model --reasoning=xhigh")

    def test_whitelist(self):
        for m in ("gpt-6.1-sol", "gpt-6.1-terra", "gpt-6-astra", "gpt-6-sol", "gpt-6-luna"):
            self.assertEqual(sw.parse({"model": m}, "codex"), ("model", m))
        for e in cx.EFFORTS:
            self.assertEqual(sw.parse({"effort": e}, "codex"), ("effort", e))
        for bad in ({"model": "opus"}, {"model": "gpt-6.1-sol --reasoning=max"}, {"model": "gpt-6.1-sol\n/exit"}, {"effort": "ultra"}, {"effort": "minimal"},
                    {"effort": "low --speed=fast"}, {"model": "../x"}):
            self.assertIsNone(sw.parse(bad, "codex"), bad)
        self.assertIsNone(sw.parse({"model": "gpt-6.1-sol"}, "claude"))  # 两个运行时的白名单互不通用
        self.assertIsNone(sw.parse({"model": "opus"}, "codex"))
        self.assertIsNone(sw.parse({"model": "opus"}, "pi"))

    def test_input_text_placeholder_is_empty_and_draft_is_text(self):
        self.assertEqual(cx.input_text(box_line("")), "")
        self.assertEqual(cx.input_text(box_line("我写了一半")), "我写了一半")
        self.assertEqual(cx.input_text("没有输入框的屏幕\n"), None)
        self.assertEqual(cx.input_text("› \n"), "")

    def test_rule_under_the_composer_is_not_a_draft(self):
        """终端没报底色时，Codex 用两条横线框住输入框：下面那条不是用户打的字。"""
        rule, foot = "\x1b[2m" + "─" * 60 + "\x1b[0m", "  GPT-6-Luna low · Context 0% used\n  ← for agents · ? for shortcuts\n"
        for shown in (rule, "─" * 60):
            self.assertEqual(cx.input_text(f"{shown}\n› \x1b[2mAsk Codex to do anything\x1b[0m\n{shown}\n{foot}"), "")
            self.assertEqual(cx.input_text(f"{shown}\n› /model gpt-6-luna\n{shown}\n{foot}"), "/model gpt-6-luna")
            self.assertEqual(cx.input_text(f"{shown}\n› 第一行\n  第二行\n{shown}\n{foot}"), "第一行\n第二行")

    def test_applied_needs_new_confirmation_line(self):
        line = "• Model changed to gpt-6-luna medium for this session only"
        self.assertTrue(cx.applied("model", "gpt-6-luna", sw.by_id("codex"), line, ""))
        self.assertFalse(cx.applied("model", "gpt-6-luna", sw.by_id("codex"), line, line))  # 旧的那行不算
        self.assertFalse(cx.applied("model", "gpt-6-sol", sw.by_id("codex"), line, ""))
        self.assertTrue(cx.applied("effort", "medium", sw.by_id("codex"), line, ""))
        self.assertFalse(cx.applied("effort", "high", sw.by_id("codex"), line, ""))

    def test_applied_when_a_narrow_window_wraps_the_line(self):
        line = "• Model changed to gpt-6-luna medium for this\n  session only"
        self.assertTrue(cx.applied("model", "gpt-6-luna", sw.by_id("codex"), line, ""))

    def test_fresh_handles_scrolled_off_head(self):
        self.assertEqual(cx.fresh([], ["a"]), ["a"])
        self.assertEqual(cx.fresh(["a", "b"], ["a", "b"]), [])
        self.assertEqual(cx.fresh(["a", "b"], ["b", "c"]), ["c"])
        self.assertEqual(cx.fresh(["a", "b", "b"], ["b", "b", "b"]), ["b"])  # 同样的确认行连着两次，头部滚出去一条
        self.assertEqual(cx.fresh(["a", "b"], ["x", "y"]), ["x", "y"])

    def test_rejected_needs_new_error_line(self):
        err = "■ Reasoning level 'x' is unavailable for gpt-6.1-sol."
        self.assertIn("Reasoning level", cx.rejected(err, ""))
        self.assertEqual(cx.rejected(err, err), "")


class TestFlow(Base):
    def test_model_switch(self):
        code, body = self.go({"model": "gpt-6-luna"})
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["model"], "GPT-6-Luna")
        self.assertEqual(self.texts(), ["/model gpt-6-luna"])
        self.assertEqual(self.keys(), ["Enter"])
        self.assertEqual(self.t.model, "gpt-6-luna")

    def test_effort_switch_keeps_model(self):
        code, body = self.go({"effort": "high"})
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["effort"], "high")
        self.assertEqual(self.texts(), ["/model --reasoning=high"])
        self.assertEqual((self.t.model, self.t.effort), ("gpt-6.1-sol", "high"))

    def test_every_whitelisted_value_runs(self):
        for m in cx.MODELS:
            self.t = FakeCodex(model="gpt-5.6-luna" if False else "gpt-6.1-sol")
            if m["id"] == "gpt-6.1-sol":
                continue  # 已经是它 -> same
            self.assertEqual(self.go({"model": m["id"]})[0], 200, m["id"])
        for e in cx.EFFORTS:
            self.t = FakeCodex(effort="medium" if e != "medium" else "low")
            self.assertEqual(self.go({"effort": e})[0], 200, e)

    def test_same_model_is_noop(self):
        code, body = self.go({"model": "gpt-6.1-sol"})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["same"])
        self.assertEqual(self.t.calls, [])

    def test_confirmation_found_when_screen_is_full_and_old_lines_scroll_off(self):
        """实测踩过：屏幕满了，新确认行进来旧的同时滚出，数量不变；只比数量会误判失败。"""
        self.t.log = ["• Model changed to gpt-6-luna low for this session only", "• Model changed to gpt-6.1-sol medium for this session only"]
        full = self.t.screen

        def clipped(pid):
            body = full(pid).split("\n")
            return "\n".join(body[-5:])  # 只留最后 5 行：2 条确认行 + 输入框 + 两行底栏，新增一条就会顶掉最老的
        with mock.patch.object(sw, "_screen", clipped):
            code, body = self.go({"effort": "high"})
        self.assertEqual(code, 200, body)

    def test_swallowed_enter_retried_once(self):
        self.t = FakeCodex(swallow=1)
        self.assertEqual(self.go({"model": "gpt-6-luna"})[0], 200)
        self.assertEqual(self.keys(), ["Enter", "Enter"])
        self.assertEqual(self.texts(), ["/model gpt-6-luna"])

    def test_no_effect_fails_and_is_not_optimistic(self):
        self.t = FakeCodex(no_effect=True)
        code, msg = self.go({"model": "gpt-6-luna"})
        self.assertEqual(code, 502)
        self.assertIn("没生效", msg)

    def test_codex_error_shown(self):
        orig = self.t.run

        def reject(cmd):
            self.t.log.append("■ Reasoning level 'max' is unavailable for gpt-6-luna. Available: low, medium, high.")
        self.t.run = reject
        code, msg = self.go({"effort": "max"})
        self.assertEqual(code, 502)
        self.assertIn("Codex 没接受", msg)
        self.assertIn("unavailable", msg)
        del orig

    def test_draft_in_box_refuses(self):
        self.t.box = "写到一半的话"
        code, msg = self.go({"model": "gpt-6-luna"})
        self.assertEqual(code, 409)
        self.assertEqual(self.t.calls, [])

    def test_unrecognised_box_refuses(self):
        with mock.patch.object(sw, "appr_ansi", return_value="一个菜单\n选项 1\n"):
            code, msg = self.go({"model": "gpt-6-luna"})
        self.assertEqual(code, 409)
        self.assertIn("菜单", msg)
        self.assertEqual(self.t.calls, [])

    def test_confirm_desktop_and_readonly_refused(self):
        self.assertEqual(self.go({"model": "gpt-6-luna"}, dict(PANE, status="等确认"))[0], 409)
        self.assertEqual(self.go({"model": "gpt-6-luna"}, dict(PANE, source="desktop", status="在跑"))[0], 403)
        self.assertEqual(self.go({"model": "gpt-6-luna"}, dict(PANE, readonly=True))[0], 403)
        self.assertEqual(self.t.calls, [])

    def test_same_text_as_before_when_idle(self):
        self.go({"model": "gpt-6-luna"})
        self.assertEqual(self.texts(), ["/model gpt-6-luna"])

    def test_claude_values_rejected_on_codex_pane(self):
        for body in ({"model": "opus"}, {"model": "gpt-6-luna; /exit"}, {"effort": "ultra"}):
            self.assertEqual(self.go(body)[0], 400, body)
        self.assertEqual(self.t.calls, [])


class TestRunning(Base):
    """在跑时直接切（真会话实测 0.174.0：半秒内出确认行，不打断这一轮，下一句起用）。"""

    def setUp(self):
        super().setUp()
        sw.pending.reset()
        self.addCleanup(sw.pending.reset)

    def run_(self, body):
        code, out = self.go(body, dict(PANE, status="在跑"))
        return code, json.loads(out) if code == 200 else out

    def test_both_kinds_switched_at_once_by_paste(self):
        for body, cmd, shown in (({"model": "gpt-6-luna"}, "/model gpt-6-luna", "GPT-6-Luna"), ({"effort": "high"}, "/model --reasoning=high", "high")):
            self.t = FakeCodex()
            code, d = self.run_(body)
            self.assertEqual((code, d[d["kind"]], d["next"], "queued" in d), (200, shown, True, False), body)
            self.assertEqual((self.texts(), self.keys()), ([f"\x1b[200~{cmd}\x1b[201~"], ["Enter"]))

    def test_approval_popping_up_is_never_answered_for_the_user(self):
        self.t = FakeCodex(pops=True)
        code, d = self.run_({"model": "gpt-6-luna"})
        self.assertEqual((code, d["queued"], self.keys(), self.t.approved), (200, True, [], False))

    def test_version_that_refuses_mid_task_is_queued(self):
        for lines in (["■ '/model' is disabled while a task is in progress."], ["■ '/model' is disabled while a task", "  is in progress."],
                      ["■ '/model' is disabled", "  while a task is in progress."]):  # 后两种是窄窗口折行
            self.t = FakeCodex()
            self.t.run = lambda cmd: self.t.log.extend(lines)
            code, d = self.run_({"model": "gpt-6-luna"})
            self.assertEqual((code, d["queued"]), (200, True), lines)

    def test_same_words_printed_by_the_task_are_not_a_receipt(self):
        """任务正好在读这份代码：它打出来的字前面是「└」或缩进，没有终端自己那个圆点。"""
        for noise in ("  └ Model changed to gpt-6-luna low for this session only", "    • Model changed to gpt-6-luna medium for this session only"):
            self.t = FakeCodex(no_effect=True)
            self.t.run = lambda cmd: self.t.log.append(noise)
            self.assertEqual(self.run_({"model": "gpt-6-luna"})[0], 502, noise)

    def test_receipt_is_found_among_other_switches(self):
        """有人同一时刻在终端也切了一次：自己那条不是最后一条也算数。"""
        real = self.t.run
        self.t.run = lambda cmd: (real(cmd), self.t.log.append("• Model changed to gpt-6-luna low for this session only"))
        self.assertEqual(self.run_({"effort": "high"})[0], 200)

    def test_errors_of_the_running_task_are_not_ours(self):
        real, polls = self.t.run, []

        def slow(pid):
            polls.append(1)
            if len(polls) == 4:
                real("/model gpt-6-luna")
            return FakeCodex.screen(self.t, pid)
        self.t.run = lambda cmd: self.t.log.append("■ stream disconnected before completion")
        self.t.screen = slow
        self.assertEqual(self.run_({"model": "gpt-6-luna"})[0], 200)

    def test_real_rejection_is_still_reported(self):
        self.t.run = lambda cmd: self.t.log.append("■ Reasoning level 'max' is unavailable for gpt-6-luna. Available: low, medium, high.")
        code, msg = self.run_({"effort": "max"})
        self.assertEqual(code, 502)
        self.assertIn("unavailable", msg)

    def test_no_effect_never_presses_esc(self):
        self.t = FakeCodex(no_effect=True)
        with mock.patch.object(sw, "_box", side_effect=["", "/model gpt-6-luna", None, None]):
            self.assertEqual(self.run_({"model": "gpt-6-luna"})[0], 502)
        self.assertEqual(self.keys(), ["Enter"])  # Esc 会把这一轮打断


if __name__ == "__main__":
    unittest.main()
