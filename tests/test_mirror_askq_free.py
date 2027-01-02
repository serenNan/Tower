"""提问框里「自己写」：选最后一项直接写自己的内容。FakeTerm 按 claude 2.1.358 实测的按键规律模拟提问框（样本在 fixtures/claude_ask_*_v358.txt），herdr 全 mock。"""
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_remote as R
import tower_app.features.web.chat.mirror_askq as askq
import tower_app.features.web.chat.mirror_askq_drive as drive
import tower_app.features.web.chat.mirror_askq_send as snd
import tower_app.features.web.chat.mirror_send as send
import tower_app.features.web.core.fail_log as fail_log
import tower_app.features.web.core.mirror_approve as ap

FIX = Path(__file__).parent / "fixtures"
LINE = "─" * 60
PANE = {"id": "w1:p1", "name": "甲", "status": "等确认", "color": "#e5484d", "agent": "claude"}


def shot(name):
    return (FIX / f"claude_ask_{name}_v358.txt").read_text(encoding="utf-8")


def ask(q, head, multi, *opts):
    return {"question": q, "header": head, "multiSelect": multi, "options": [{"label": o, "description": "说明" + o} for o in opts]}


WHO = ask("这条用谁做？", "用谁做", False, "Codex（建议）", "pi + DeepSeek", "这条仍用 Claude")
WHICH = ask("要处理哪几家？", "范围", True, "丑方", "戊方", "乙方")
WHEN = ask("什么时候做？", "时间", False, "现在", "晚上")


class FakeTerm:
    """一个假的 Claude 提问框：吃 herdr 的按键命令，吐屏幕。"""

    def __init__(self, *qs, draft="", swallow=(), old=False):  # old=2.1.302：单道多选也要过确认页
        self.qs, self.i, self.cur, self.done, self.review = list(qs), 0, 1, False, False
        self.on, self.text, self.pick = [set() for _ in qs], ["" for _ in qs], [None for _ in qs]
        self.draft, self.stash, self.log, self.swallow, self.old = draft, "", [], set(swallow), old
        self.line = 0

    own = property(lambda s: len(s.qs[s.i]["options"]) + 1)
    multi = property(lambda s: s.qs[s.i]["multiSelect"])

    def screen(self):
        if self.done:
            return "⏺ Answered Claude's questions:\n" + LINE + "\n❯ \n" + LINE + "\n  状态栏\n"
        tabs = "  Ask  " + "   ".join(q["header"] for q in self.qs) + "   Submit" if len(self.qs) > 1 else "  Ask · " + self.qs[0]["header"]
        out = ["⏺ 旧输出里也有清单：", "  1. 甲", "  2. 乙", LINE, tabs, ""]
        mark = lambda n: "❯" if self.cur == n and not self.draft else " "
        if self.review:
            return "\n".join(out + [f"  {mark(1)} 1. Submit answers", f"  {mark(2)} 2. Cancel", "", "  ↑/↓ to navigate · enter to select · esc to cancel", LINE])
        q = self.qs[self.i]
        out.append("  " + q["question"])
        for n, o in enumerate(q["options"], 1):
            box = f"[{'✔' if n in self.on[self.i] else ' '}] " if self.multi else ""
            out += [f"  {mark(n)} {n}. {box}{o['label']}", "       " + " " * len(box) + o["description"]]
        words = self.text[self.i].split("\n") if self.text[self.i] else ["Type something else"]
        box = f"[{'✔' if self.own in self.on[self.i] or self.text[self.i] else ' '}] " if self.multi else ""
        out += [f"  {mark(self.own)} {self.own}. {box}{words[0]}"] + ["       " + " " * len(box) + w for w in words[1:]]
        if self.multi:
            out.append(f"  {mark('go')}    " + ("Submit" if len(self.qs) == 1 else "Next"))
        foot = "Send or clear your message to answer · ctrl+s to stash" if self.draft else \
            "↑/↓ to navigate · enter to confirm · esc to cancel" if self.cur == "go" else \
            f"↑/↓ to navigate · enter to {'confirm' if self.multi else 'submit'} · ctrl+g to edit in VS Code · esc to cancel" if self.cur == self.own else \
            "↑/↓ to navigate · " + ("space to toggle" if self.multi else "enter to select") + " · esc to cancel"
        return "\n".join(out + ["", "  " + foot, LINE] + (["❯ " + self.draft, LINE, "  状态栏"] if self.draft else [])) + "\n"

    def next(self):
        self.cur = 1
        if len(self.qs) == 1 and not self.old:
            self.done = True
        elif self.i + 1 == len(self.qs):
            self.review = True
        else:
            self.i += 1

    def key(self, k):
        if self.draft:
            if k == "ctrl+s":
                self.stash, self.draft = self.draft, ""
            elif len(k) == 1:
                self.draft += k
            return
        if self.review:
            self.done = k == "1"
            return
        stops = list(range(1, self.own + 1)) + (["go"] if self.multi else [])
        at = stops.index(self.cur)
        if self.cur == self.own and k == "Up" and self.line:  # 写了好几行时，上键先在行里走
            self.line -= 1
        elif k in ("Up", "Down"):
            self.line = self.text[self.i].count("\n")
            self.cur = stops[max(0, min(len(stops) - 1, at + (1 if k == "Down" else -1)))]
        elif self.cur == self.own and k == "ctrl+u":
            head, _, last = self.text[self.i].rpartition("\n")
            self.text[self.i] = head + "\n" if last and head else head
        elif self.cur == self.own and len(k) == 1:
            self.text[self.i] += k
        elif k.isdigit() and int(k) <= self.own:
            if self.multi:
                self.on[self.i] ^= {int(k)}
            elif int(k) == self.own:
                self.cur = self.own
            else:
                self.pick[self.i] = int(k)
                self.next()
        elif k == "Right" and self.cur != "go" and self.multi:
            if len(self.qs) == 1 and not self.old:
                self.cur = "go"
            else:
                self.next()
        elif k == "Enter":
            if self.cur == "go" or (self.cur == self.own and not self.multi and self.text[self.i]):
                self.next()
            elif self.cur == self.own and self.multi:
                self.cur = "go"

    def run(self, cmd, **_):
        verb, args = cmd[2], cmd[4:]
        self.log.append((verb, *args))
        if len(self.log) not in self.swallow:
            if verb == "send-text":
                body = re.fullmatch("\x1b\\[200~(.*)\x1b\\[201~", args[0], re.S)[1]
                if self.draft or self.cur != self.own:
                    self.draft += body
                else:
                    self.text[self.i] += body
            else:
                for k in args:
                    self.key(k)
        return mock.Mock(returncode=0)


class Base(unittest.TestCase):
    def term(self, *qs, **kw):
        t = FakeTerm(*qs, **kw)
        for p in (mock.patch.object(ap.subprocess, "run", side_effect=t.run), mock.patch.object(drive.time, "sleep"),
                  mock.patch.object(ap, "read_screen", side_effect=lambda *a, **k: t.screen()),
                  mock.patch.object(ap.askq, "pending", side_effect=lambda p, with_id=False: None if t.done else (("t1", list(qs)) if with_id else list(qs)))):
            p.start()
            self.addCleanup(p.stop)
        return t


class TestScreen(unittest.TestCase):
    def test_cursor_and_words_on_real_screens(self):
        for name, cur, own in (("typed", 4, "agy吧，gemini"), ("multi_typed", 4, "宇方 3 票"), ("multi_go", "go", "宇方 3 票"),
                               ("multi_one", 1, "Type something else"), ("typed_narrow", 4, "明天早上九点以后再开始做，先把手上的事情都收尾，第2条的回复也看一下")):
            with self.subTest(name):
                v = drive.view(shot(name))
                self.assertEqual((v["cur"], askq.solid(v["rows"][4])), (cur, askq.solid(own)))
        self.assertEqual(drive.view(shot("multi_go"))["on"], {2, 4})
        slim = shot("multi_slim")  # 三十来列宽的窗口，页脚只剩 esc to cancel
        self.assertEqual((drive.view(slim)["cur"], sorted(drive.view(slim)["rows"]), drive.shown(slim)), (1, [1, 2, 3], True))
        self.assertIsNone(drive.foot(slim.replace("  Ask  时间", "  Bash 命令").splitlines()))  # 别的确认框也写 esc to cancel，不能当提问
        self.assertEqual(drive.view(shot("parked")), {"parked": True})

    def test_a_numbered_list_typed_by_the_user_is_not_taken_for_options(self):
        for name, old in (("typed", "agy吧，gemini"), ("multi_go", "宇方 3 票")):
            pad = " " * (7 if name == "typed" else 11)
            v = drive.view(shot(name).replace(old, f"先做\n{pad}1. 甲\n{pad}2. 乙"))
            self.assertEqual((len(v["rows"]), v["rows"][4]), (4, "先做\n1. 甲\n2. 乙"))

    def test_other_screens_are_not_question_forms(self):
        for s in ("", None, "⏺ 1. 甲\n  2. 乙\n", shot("typed") + "\n❯ 后来又输入的字\n", " Do you want to proceed?\n ❯ 1. Yes\n   2. No\n\n Esc to cancel · Tab to amend\n"):
            self.assertIsNone(drive.view(s))
            self.assertFalse(drive.shown(s))

    def test_still_waiting_when_the_cursor_sits_on_the_last_option(self):
        """光标停在「自己写」、Submit 行，或输入框里有草稿时页脚换了说法，之前网页就当没在提问、卡片整个不见。"""
        for name, q in (("typed", WHO), ("typed_narrow", WHO), ("multi_typed", WHICH), ("multi_go", WHICH), ("parked", ask("这条用谁做？", "用谁做", False, "Codex", "pi"))):
            with self.subTest(name), mock.patch.object(ap, "read_screen", return_value=shot(name)), mock.patch.object(ap.askq, "pending", return_value=[q]):
                self.assertTrue(ap.waiting_ask(PANE))
                self.assertTrue(send._prompting(shot(name)))  # 这时发普通消息会被打进提问框
            with mock.patch.object(ap, "read_screen", return_value=shot(name)), mock.patch.object(ap.askq, "pending", return_value=None):
                self.assertFalse(ap.waiting_ask(PANE))


class TestCard(unittest.TestCase):
    def build(self, name, q, agent="claude"):
        with mock.patch.object(ap.askq, "pending", return_value=("t1", q)):
            return ap._build({**PANE, "agent": agent}, shot(name))

    def test_last_option_stays_an_input_after_typing_in_the_terminal(self):
        for name in ("typed", "typed_narrow"):
            c = self.build(name, [WHO])
            self.assertEqual(([o["t"] for o in c["opts"]], c["opts"][3]["type"], c["free"]), (["Codex（建议）", "pi + DeepSeek", "这条仍用 Claude", askq.OWN], True, True))

    def test_other_prompts_never_get_an_input(self):
        """权限确认框、Codex 的框里也可能有「Other」一项，那里的按键没实测过。"""
        box = LINE + "\n  Pick a mode\n  ❯ 1. Yes\n    2. Other\n\n  Esc to cancel · Tab to amend\n"
        for pane, screen in ((PANE, box), ({**PANE, "agent": "codex"}, shot("typed"))):
            with self.subTest(pane["agent"]), mock.patch.object(ap.askq, "pending", return_value=None):
                c = ap._build(pane, screen)
                self.assertTrue(c["opts"])
                self.assertNotIn("free", c)

    def test_multi_and_wizard_can_be_answered_in_own_words(self):
        self.assertTrue(self.build("multi_one", [WHICH])["free"])
        self.assertEqual([x.get("free") for x in askq.card([WHICH, WHEN], shot("multi_one"), None)["qs"]], [True, True])

    def test_no_input_where_it_is_not_supported(self):
        plain = {**WHO, "options": [{**o, "preview": "图"} for o in WHO["options"]]}
        self.assertNotIn("free", askq.card([plain], shot("typed"), None))
        self.assertNotIn("free", self.build("multi_one", [WHICH], agent="agy"))

    def test_parked_form_ignores_the_input_box_below(self):
        c = self.build("parked", [ask("这条用谁做？", "用谁做", False, "Codex", "pi")])
        self.assertEqual([o["t"] for o in c["opts"]], ["Codex", "pi", askq.OWN])


class TestAnswer(Base):
    def go(self, body):
        return snd.submit(PANE, body)

    def test_single_own_words(self):
        t = self.term(WHO)
        self.assertEqual(self.go({"answers": [[]], "texts": ["agy吧，gemini 3 个都行"], "q": WHO["question"]}), (202, "已提交"))
        self.assertEqual((t.done, t.text), (True, ["agy吧，gemini 3 个都行"]))

    def test_replaces_what_was_typed_in_the_terminal(self):
        t = self.term(WHO)
        t.cur, t.text[0] = 4, "先打\n一半"
        self.assertEqual(self.go({"answers": [[]], "texts": ["新的\n两行"]})[0], 202)
        self.assertEqual((t.done, t.text), (True, ["新的\n两行"]))

    def test_multi_with_and_without_ticks(self):
        for nums in ([], [1, 3]):
            t = self.term(WHICH)
            self.assertEqual(self.go({"answers": [nums], "texts": ["宇方 3 票"]})[0], 202)
            self.assertEqual((t.done, t.on[0], t.text), (True, set(nums), ["宇方 3 票"]))

    def test_multi_without_words_is_really_submitted(self):
        """2.1.358 起单道多选没有确认页：旧按法（右、1）交不上去，还会把第 1 项取消勾选，却报已提交。"""
        for old in (False, True):
            t = self.term(WHICH, old=old)
            self.assertEqual(self.go({"multi": [1, 3]}), (202, "已提交"))
            self.assertEqual((t.done, t.on[0]), (True, {1, 3}))

    def test_ticks_already_made_in_the_terminal_are_reconciled(self):
        t = self.term(WHICH)
        t.on[0] = {1, 2}
        self.assertEqual(self.go({"multi": [1, 3]})[0], 202)
        self.assertEqual((t.done, t.on[0]), (True, {1, 3}))

    def test_several_questions_mixed(self):
        for qs, body, want in (((WHEN, WHICH), {"answers": [[], [2]], "texts": ["九点以后", "1 号客户"]}, ([None, None], [set(), {2}])),
                               ((WHICH, WHEN), {"answers": [[1, 2], [2]]}, ([None, 2], [{1, 2}, set()])),
                               ((WHICH, WHICH | {"question": "先做哪几家？"}), {"answers": [[], [3]], "texts": ["都不要", ""]}, ([None, None], [set(), {3}]))):
            t = self.term(*qs)
            self.assertEqual(self.go(body), (202, "已提交"), body)
            self.assertEqual((t.done, t.pick, t.on, t.text), (True, *want, body.get("texts", ["", ""])))

    def test_draft_in_the_terminal_box_is_stashed_first(self):
        t = self.term(WHO, draft="没发的半句")
        self.assertEqual(self.go({"answers": [[]], "texts": ["好"]})[0], 202)
        self.assertEqual((t.done, t.text, t.stash), (True, ["好"], "没发的半句"))

    def test_stops_when_keys_do_not_land(self):
        """方向键一直没生效：不打字、不回车，更不能报已提交。"""
        t = self.term(WHO, swallow=range(1, 99))
        code, msg = self.go({"answers": [[]], "texts": ["好"]})
        self.assertEqual((code, t.done), (409, False))
        self.assertIn("终端", msg)
        self.assertFalse([x for x in t.log if x[0] == "send-text" or "Enter" in x])

    def test_lost_text_is_never_submitted(self):
        t = self.term(WHO, swallow=[2])  # 1=移到最后一项，2=写字
        self.assertEqual(self.go({"answers": [[]], "texts": ["好"]})[0], 409)
        self.assertNotIn(("send-keys", "Enter"), t.log)

    def test_gone_question_without_an_answer_on_record_is_not_success(self):
        """提问框没了但记录里还在等：以前等一会儿就报已提交。"""
        self.term(WHO)
        with mock.patch.object(ap.askq, "pending", side_effect=lambda pane, with_id=False: ("id1", [WHO]) if with_id else [WHO]):
            self.assertEqual(self.go({"answers": [[]], "texts": ["好"]})[0], 504)

    def test_unreadable_screen_is_not_success(self):
        reads = iter([mock.DEFAULT])
        form = drive.Form("w1:p1", lambda: next(reads, None))
        with mock.patch.object(drive.time, "sleep"), self.assertRaises(drive.Stop) as e:
            next(reads)
            drive.finish(form, lambda: True)
        self.assertEqual(e.exception.args[0], 504)

    def test_old_words_in_terminal_do_not_ride_along(self):
        """终端里最后一项写过字、或空着被勾上，网页只勾选项：交上去的只能是网页选的。"""
        for text, on in (("旧草稿", {2}), ("旧的\n第二行", {1, 3}), ("", {4})):
            with self.subTest(text=text):
                t = self.term(WHICH)
                t.text[0], t.on[0] = text, set(on)
                self.assertEqual(self.go({"multi": [1, 3]}), (202, "已提交"))
                self.assertEqual((t.done, t.on[0], t.text[0]), (True, {1, 3}, ""))

    def test_old_words_that_look_like_the_placeholder_are_cleared(self):
        t = self.term(WHO)
        t.cur, t.text[0] = 4, "其他方案"
        self.assertEqual(self.go({"answers": [[]], "texts": ["好"]})[0], 202)
        self.assertEqual(t.text, ["好"])

    def test_next_question_is_never_answered_with_the_last_answer(self):
        """连点两次提交、排队等到时已经换了一题。"""
        t = self.term(WHO)
        form = drive.Form("w1:p1", t.screen)
        with self.assertRaises(drive.Stop) as e:
            drive.answer(form, [{"q": "另一题？", "multi": False, "opts": [1, 2, 3]}], [[1]], [""], lambda: True)
        self.assertEqual((e.exception.args[0], t.log), (409, []))

    def test_unconfirmed_submit_is_reported(self):
        t = self.term(WHO, swallow=[3])  # 回车丢了
        self.assertEqual((self.go({"answers": [[]], "texts": ["好"]})[0], t.done), (504, False))

    def test_long_words_scrolled_out_of_a_short_window(self):
        t = self.term(WHO)
        full = t.screen
        t.screen = lambda: full() if t.done or not t.text[0] else "\n".join(full().splitlines()[-9:])
        words = "\n".join(f"第 {n} 行的字" for n in range(20))
        self.assertEqual(self.go({"answers": [[]], "texts": [words]}), (202, "已提交"))
        self.assertEqual((t.done, t.text), (True, [words]))

    def test_bad_words_are_refused_without_touching_the_terminal(self):
        t = self.term(WHO)
        for body in ({"answers": [[]], "texts": ["  "]}, {"answers": [[]], "texts": ["字" * 1001]}, {"answers": [[]], "texts": "好"}, {"answers": [[]], "texts": [1]},
                     {"answers": [[1]], "texts": ["好"]}, {"answers": [[]], "texts": ["好", "好"]}, {"answers": [[]]}, {"texts": ["好"]}):
            self.assertIn(self.go(body)[0], (400, 409), body)
        self.assertEqual(self.go({"answers": [[]], "texts": ["好"], "q": "别的问题？"})[0], 409)
        self.assertEqual(t.log, [])

    def test_control_characters_never_reach_the_terminal(self):
        t = self.term(WHO)
        self.assertEqual(self.go({"answers": [[]], "texts": ["好\x1b[201~\x03了\r\n下一行"]})[0], 202)
        self.assertEqual(t.text, ["好 [201~ 了\n下一行"])

    def test_half_an_emoji_is_dropped(self):
        """页面按长度截断时可能切开一个表情，剩下的半个写不进终端，会报内部错误。"""
        t = self.term(WHO)
        self.assertEqual(self.go({"answers": [[]], "texts": ["好\ud83d"]})[0], 202)
        self.assertEqual(t.text, ["好"])

    def test_failure_log_says_which_step_stopped(self):
        self.term(WHO, swallow=[2])
        code, msg = self.go({"answers": [[]], "texts": ["好"]})
        with mock.patch.object(fail_log, "_write") as w:
            fail_log.http("POST", "/s/w1:p1/choose", code, msg)
        self.assertEqual(w.call_args[0][1], "409 字没写进去")


class TestChoose(Base):
    def test_digit_is_not_typed_into_the_last_option(self):
        t = self.term(WHO)
        t.cur, t.text[0] = 4, "先打一半"
        self.assertEqual(ap.choose(PANE, 1), (202, "已选择"))
        self.assertEqual((t.done, t.pick, t.text), (True, [1], ["先打一半"]))

    def test_many_lines_in_the_last_option(self):
        t = self.term(WHO)
        t.cur, t.text[0], t.line = 4, "\n".join("一二三四五六七"), 6
        self.assertEqual(ap.choose(PANE, 2), (202, "已选择"))
        self.assertEqual((t.done, t.pick), (True, [2]))

    def test_draft_is_stashed_before_the_digit(self):
        t = self.term(WHO, draft="没发的半句")
        self.assertEqual(ap.choose(PANE, 2), (202, "已选择"))
        self.assertEqual((t.pick, t.stash), ([2], "没发的半句"))

    def test_own_words_option_needs_words(self):
        t = self.term(WHO)
        self.assertEqual(ap.choose(PANE, 4)[0], 409)
        self.assertEqual(t.log, [])


class TestPost(R.TestPost):
    def test_own_words_over_http(self):
        t = FakeTerm(WHO)
        with mock.patch.object(R.srv.sess, "sessions", return_value=[("一号", [PANE])]), mock.patch.object(ap.subprocess, "run", side_effect=t.run), \
                mock.patch.object(drive.time, "sleep"), mock.patch.object(ap, "read_screen", side_effect=lambda *a, **k: t.screen()), \
                mock.patch.object(ap.askq, "pending", side_effect=lambda p, with_id=False: None if t.done else (("t1", [WHO]) if with_id else [WHO])):
            url, words = "/s/w1%3Ap1/choose", "写长一点" * 100
            for bad in ({"n": 1, "texts": ["好"]}, {"multi": [1], "texts": ["好"]}, {"texts": ["好"]}, {"answers": [[]], "texts": ["好"], "x": 1}):
                self.assertEqual(self.post(url, json.dumps(bad))[0], 400, bad)
            self.assertEqual(self.post(url, json.dumps({"answers": [[]], "texts": [words], "q": WHO["question"]})), (202, "已提交"))
        self.assertEqual(t.text, [words])


if __name__ == "__main__":
    unittest.main()
