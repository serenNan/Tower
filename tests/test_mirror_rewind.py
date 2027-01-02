"""mirror_rewind 单测：rewind 菜单解析（夹具 tests/fixtures/claude_rewind_*.txt 是 claude 2.1.x 在临时 pane 实测的屏幕，Haiku 5.5）、
唤出 / 选条 / 选动作 / 取消的复核与发键。Restore code 类不开放。读屏和 herdr 一律 mock。"""
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_remote as R
import tower_plugins.ai_claude.rewind as rw

FX = Path(__file__).parent / "fixtures"
LIST = (FX / "claude_rewind_menu.txt").read_text()
ACT = (FX / "claude_rewind_action.txt").read_text()
RESTORED = "─" * 40 + "\n" + (FX / "claude_esc_restored_input.txt").read_text()
NEW_LIST = (FX / "claude_rewind_menu_v357.txt").read_text()  # 2.1.357 起页脚改小写、换了顺序，第二层标题也短了
NEW_ACT = (FX / "claude_rewind_action_v357.txt").read_text()
T1 = "请用 Bash 工具运行 sleep 40，然后说完成。"
T2 = "请不用工具，直接写一篇一万字的长篇小说，一口气写完。"
PANE = {"id": "w1:p1", "agent": "claude", "status": "空闲", "name": "x"}


def with_sel(screen, i):
    """夹具里选中项在 (current)（第 3 项）；改成选中第 i 项。"""
    lines = [ln.replace("❯ ", "  ", 1) if ln.lstrip().startswith("❯ (current)") or ln.lstrip().startswith("❯ ") else ln for ln in screen.splitlines()]
    texts = [n for n, ln in enumerate(lines) if ln.strip() in (T1, T2, "(current)")]
    n = texts[i]
    lines[n] = "   ❯ " + lines[n].strip()
    return "\n".join(lines)


def sent(run):
    return [c[0][0][4:] for c in run.call_args_list]


class TestParse(unittest.TestCase):
    def test_list(self):
        m = rw.parse_menu(LIST)
        self.assertEqual(m["level"], "list")
        self.assertEqual([(x["text"], x["sel"], x["cur"]) for x in m["items"]], [(T1, False, False), (T2, False, False), ("(current)", True, True)])
        self.assertEqual(m["items"][0]["code"], "No code changes")
        self.assertTrue(m["up"])
        self.assertFalse(m["down"])

    def test_list_with_blank_lines_and_scrolled_down(self):
        s = LIST.replace("\n", "\n\n").replace("↑ 1 more", "↓ 2 more")
        m = rw.parse_menu(s)
        self.assertEqual(len(m["items"]), 3)
        self.assertEqual((m["up"], m["down"]), (False, True))

    def test_action(self):
        m = rw.parse_menu(ACT)
        self.assertEqual(m["level"], "action")
        self.assertEqual(m["text"], T2)
        self.assertEqual([(o["n"], o["t"], o["ok"]) for o in m["opts"]],
                         [(1, "Restore conversation", True), (2, "Summarize from here", True), (3, "Summarize up to here", True), (4, "Never mind", True)])
        self.assertEqual(m["sel"], 1)

    def test_new_wording(self):
        m = rw.parse_menu(NEW_LIST)
        self.assertEqual([(x["text"], x["code"], x["sel"]) for x in m["items"]],
                         [("只回答二", "No code changes", False), ("只回答三", "No code changes", False), ("只回答四", "No code changes", True)])
        self.assertEqual((m["up"], m["down"]), (True, True))
        a = rw.parse_menu(NEW_ACT)
        self.assertEqual((a["level"], a["text"], a["sel"]), ("action", "只回答庚\n第二行内容\n…", 1))
        self.assertEqual([o["t"] for o in a["opts"]], ["Restore conversation", "Summarize from here", "Summarize up to here", "Never mind"])

    def test_message_quoting_the_footer_is_not_the_footer(self):
        for screen, old in ((NEW_LIST, "只回答二"), (NEW_LIST, "只回答三"), (LIST, T1)):
            quoted = "为什么卡在 Press Enter to continue · Esc to cancel"
            m = rw.parse_menu(screen.replace(old, quoted))
            self.assertEqual(len(m["items"]), len(rw.parse_menu(screen)["items"]))
            self.assertIn(quoted, [x["text"] for x in m["items"]])

    def test_code_options_not_ok(self):
        s = ACT.replace("1. Restore conversation", "1. Restore code and conversation").replace("2. Summarize from here", "2. Restore code")
        m = rw.parse_menu(s)
        self.assertEqual([o["ok"] for o in m["opts"]], [False, False, True, True])

    def test_not_a_menu(self):
        for s in (None, "", "❯ 你好\n普通屏幕", RESTORED, "Rewind 这个词出现在聊天里"):
            self.assertIsNone(rw.parse_menu(s), s)


class Base(unittest.TestCase):
    def go(self, fn, screens, *a, pane=PANE, rc=0):
        run = mock.Mock(return_value=mock.Mock(returncode=rc))
        rs = mock.Mock(side_effect=screens) if isinstance(screens, list) else mock.Mock(return_value=screens)
        with mock.patch.object(rw.subprocess, "run", run), mock.patch.object(rw, "read_screen", rs), mock.patch.object(rw.time, "sleep"):
            return fn(pane, *a), run


class TestOpen(Base):
    def test_open_sends_esc_esc_and_returns_list(self):
        (code, body), run = self.go(rw.open_menu, [LIST])
        self.assertEqual(code, 200)
        self.assertEqual([x["text"] for x in json.loads(body)["items"]], [T1, T2, "(current)"])
        self.assertEqual(sent(run), [["esc", "esc"]])

    def test_guards(self):
        for pane, want in ((None, 404), ({**PANE, "agent": "codex"}, 403), ({**PANE, "status": "在跑"}, 409), ({**PANE, "status": "等确认"}, 409)):
            (code, _), run = self.go(rw.open_menu, [LIST], pane=pane)
            self.assertEqual(code, want)
            run.assert_not_called()

    def test_unrecognized_menu_esc_only_if_screen_confirms(self):
        odd = "Rewind\n  新版本菜单格式\nEnter to continue · Esc to cancel\n"
        (code, _), run = self.go(rw.open_menu, odd)
        self.assertEqual(code, 409)
        self.assertEqual(sent(run), [["esc", "esc"], ["esc"]])
        (code, _), run = self.go(rw.open_menu, odd.replace("Enter to continue · Esc", "↑/↓ to navigate · enter to continue · esc"))
        self.assertEqual((code, sent(run)), (409, [["esc", "esc"], ["esc"]]))  # 认不出也要把菜单关掉，别把终端晾在里面
        (code, _), run = self.go(rw.open_menu, "❯ 普通屏幕\n")
        self.assertEqual(code, 409)
        self.assertEqual(sent(run), [["esc", "esc"]])  # 屏幕上没有菜单，不再追加按键


class TestPick(Base):
    def test_moves_up_verifies_then_enter(self):
        (code, body), run = self.go(rw.pick, [LIST, with_sel(LIST, 0), ACT], T1)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["level"], "action")
        self.assertEqual(sent(run), [["up", "up"], ["enter"]])

    def test_new_wording_reaches_the_action_menu(self):
        (code, body), run = self.go(rw.pick, [NEW_LIST, NEW_LIST, NEW_ACT], "只回答四")
        self.assertEqual((code, json.loads(body)["level"], sent(run)), (200, "action", [["enter"]]))

    def test_target_already_selected(self):
        (code, _), run = self.go(rw.pick, [with_sel(LIST, 1), with_sel(LIST, 1), ACT], T2)
        self.assertEqual(code, 200)
        self.assertEqual(sent(run), [["enter"]])

    def test_text_not_on_screen_or_current_409(self):
        for text in ("屏幕上没有的话", "(current)", 5, None):
            (code, _), run = self.go(rw.pick, [LIST], text)
            self.assertIn(code, (400, 409), text)
            run.assert_not_called()

    def test_menu_gone_409(self):
        (code, _), run = self.go(rw.pick, ["❯ 普通屏幕"], T1)
        self.assertEqual(code, 409)
        run.assert_not_called()

    def test_cursor_did_not_land_409_no_enter(self):
        (code, _), run = self.go(rw.pick, [LIST, LIST], T1)  # 按完 up 光标还在 (current)
        self.assertEqual(code, 409)
        self.assertEqual(sent(run), [["up", "up"]])


class TestAct(Base):
    def test_unreadable_screen_never_reports_success(self):
        (code, _), _ = self.go(rw.act, [ACT, ACT, None, None, None, None], 1)
        self.assertEqual(code, 409)

    def test_menu_with_draft_still_open_never_reports_success(self):
        with mock.patch.object(rw.mirror_draft, "draft_text", return_value="旧消息"), \
                mock.patch.object(rw.mirror_undo, "clear_box", return_value=True):
            (code, _), _ = self.go(rw.act, ACT, 1)
        self.assertEqual(code, 409)

    def test_lost_screen_during_clear_never_reports_success(self):
        (code, _), _ = self.go(rw.act, [ACT, ACT, RESTORED, None], 1)
        self.assertEqual(code, 409)

    def test_restore_conversation_moves_text_back_and_clears_terminal(self):
        empty = re.sub(r"❯.*海。", "❯", RESTORED)
        (code, body), run = self.go(rw.act, [ACT, ACT, RESTORED, RESTORED, empty], 1)
        self.assertEqual((code, json.loads(body)), (200, {"done": True, "text": "请写一篇三千字的散文，主题是海。", "label": "Restore conversation"}))
        self.assertEqual(sent(run), [["enter"], ["ctrl+e", "ctrl+u"]])

    def test_summarize_moves_down_first(self):
        empty = re.sub(r"❯.*海。", "❯", RESTORED)
        sel2 = ACT.replace("❯ 1.", "  1.").replace("  2. Summarize from here", "❯ 2. Summarize from here")
        (code, body), run = self.go(rw.act, [ACT, sel2, empty, empty, empty, empty], 2)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["text"], "")
        self.assertEqual(sent(run), [["down"], ["enter"]])

    def test_code_options_refused_without_keys(self):
        code_menu = ACT.replace("1. Restore conversation", "1. Restore code and conversation")
        (code, _), run = self.go(rw.act, [code_menu], 1)
        self.assertEqual(code, 403)
        run.assert_not_called()

    def test_bad_n_or_screen(self):
        for n in (0, 9, "1", True, None):
            (code, _), run = self.go(rw.act, [ACT], n)
            self.assertIn(code, (400, 409), n)
            run.assert_not_called()
        (code, _), run = self.go(rw.act, [LIST], 1)  # 还在第一层，不能直接选动作
        self.assertEqual(code, 409)
        run.assert_not_called()


class TestCancel(Base):
    def test_esc_per_visible_level_only(self):
        (code, _), run = self.go(rw.cancel, [ACT, LIST, "❯ 普通屏幕"])
        self.assertEqual(code, 200)
        self.assertEqual(sent(run), [["esc"], ["esc"]])

    def test_nothing_to_cancel(self):
        (code, _), run = self.go(rw.cancel, ["❯ 普通屏幕"])
        self.assertEqual(code, 200)
        run.assert_not_called()


class TestRewindPost(R.TestPost):
    def setUp(self):
        super().setUp()
        for p in (mock.patch.object(R.srv.sess, "sessions", return_value=[("一号", [PANE])]),
                  mock.patch.object(rw, "read_screen", return_value=LIST),
                  mock.patch.object(rw.time, "sleep"),
                  mock.patch.object(rw.subprocess, "run", return_value=mock.Mock(returncode=0))):
            p.start()
            self.addCleanup(p.stop)
        self.u = "/s/w1%3Ap1/rewind"

    def test_open_ok_and_guards(self):
        code, body = self.post(self.u, '{"op": "open"}')
        self.assertEqual((code, json.loads(body)["level"]), (200, "list"))
        for kw in ({"token": None}, {"token": "bad"}, {"origin": "http://evil.com"}):
            self.assertEqual(self.post(self.u, '{"op": "open"}', **kw)[0], 403)
        for body in ('{"op": "restore"}', '{"op": "open", "x": 1}', '{"op": "pick"}', '{"op": "act", "n": "1"}', '{"op": "pick", "text": 1}', "[]", '{"op"'):
            self.assertEqual(self.post(self.u, body)[0], 400, body)
        self.assertEqual(self.post("/s/w9%3Ap9/rewind", '{"op": "open"}')[0], 404)


if __name__ == "__main__":
    unittest.main()
