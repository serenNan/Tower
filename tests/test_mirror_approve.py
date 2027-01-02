"""mirror_approve 单测：确认框解析（Claude Code / Codex 两种屏幕夹具）、点选项的重读校验、/choose 的 POST 校验。herdr 一律 mock。"""
import json
import unittest
from pathlib import Path
from unittest import mock

from tests import test_mirror_remote as R
import tower_app.features.web.core.mirror_approve as ap
import tower_app.features.web.home.mirror_list as mirror_list

CLAUDE = """ ● Bash(rm -rf build)
  ⎿  running…

────────────────────────────────────────
 Bash command

   rm -rf build && npm run build
   Remove build dir and rebuild

 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and don't ask again for rm commands in /Users/x/proj
   3. No, and tell Claude what to do differently (esc)

"""
CODEX = """  Would you like to run the following command?

  Reason: need network access

  $ curl -s https://example.com

› 1. Yes, proceed (y)
  2. Yes, and don't ask again for this command (a)
  3. No, and tell Codex what to do differently (esc)

  Press enter to confirm or esc to cancel
"""
BOXED = "│ Edit file │\n│ Do you want to make this edit? │\n│ ❯ 1. Yes │\n│   2. No, keep it │\n"
ASK = """ ☐ 改法

是否按「删掉 CMA 特例 + 通用规则补」来改？

❯ 1. 只删这句
     本单修好，2 张邮箱单可能丢
  2. 删掉同时补通用规则
     更稳，但要多测
  3. Type something.
────────────────────────────────────────
  4. Chat about this

Enter to select · ↑/↓ to navigate · Esc to cancel
"""
QS = [{"question": "是否按「删掉 CMA 特例 + 通用规则补」来改？", "header": "改法", "multiSelect": False,
       "options": [{"label": "只删这句", "description": "本单修好，2 张邮箱单可能丢"}, {"label": "删掉同时补通用规则", "description": "更稳，但要多测"}]},
      {"question": "要不要加测试？", "header": "测试", "multiSelect": True, "options": [{"label": "加", "description": ""}]}]
PANE = {"id": "w1:p1", "name": "甲", "agent": "claude", "status": "等确认", "color": "#e5484d"}


class TestParse(unittest.TestCase):
    def test_claude(self):
        c = ap.parse_prompt(CLAUDE)
        self.assertEqual([o["n"] for o in c["opts"]], [1, 2, 3])
        self.assertEqual([o["no"] for o in c["opts"]], [False, False, True])
        self.assertTrue(c["opts"][2]["t"].startswith("No, and tell Claude"))
        self.assertIn("rm -rf build && npm run build", c["q"])
        self.assertIn("Do you want to proceed?", c["q"])
        self.assertNotIn("running", c["q"])  # 停在对话框上沿的横线

    def test_codex(self):
        c = ap.parse_prompt(CODEX)
        self.assertEqual([o["n"] for o in c["opts"]], [1, 2, 3])
        self.assertEqual(c["opts"][0]["t"], "Yes, proceed (y)")
        self.assertTrue(c["opts"][2]["no"])
        self.assertIn("curl -s https://example.com", c["q"])

    def test_boxed(self):
        c = ap.parse_prompt(BOXED)
        self.assertEqual([o["t"] for o in c["opts"]], ["Yes", "No, keep it"])

    def test_not_a_prompt(self):
        for s in ("", None, "普通输出\n1. 只有一项\n", "3. 从三起\n4. 不连续\n", "1. a\n3. c\n"):
            self.assertIsNone(ap.parse_prompt(s), s)

    def test_last_run_wins(self):
        c = ap.parse_prompt("1. 旧\n2. 旧二\n\n问新的?\n1. 是\n2. 否\n")
        self.assertEqual([o["t"] for o in c["opts"]], ["是", "否"])


class TestAskScreen(unittest.TestCase):
    def test_screen_only(self):
        c = ap.parse_prompt(ASK)
        self.assertEqual([(o["n"], o["t"], o.get("d"), o.get("type")) for o in c["opts"]],
                         [(1, "只删这句", "本单修好，2 张邮箱单可能丢", None), (2, "删掉同时补通用规则", "更稳，但要多测", None),
                          (3, "Type something.", None, True), (4, "Chat about this", None, None)])
        self.assertIn("是否按「删掉 CMA 特例 + 通用规则补」来改？", c["q"])

    def test_choose_screen_only(self):
        run = mock.Mock(return_value=mock.Mock(returncode=0))
        with mock.patch.object(ap, "read_screen", return_value=ASK), mock.patch.object(ap.subprocess, "run", run):
            self.assertEqual(ap.choose(PANE, 2), (202, "已选择"))
            self.assertEqual(run.call_args[0][0], ["herdr", "pane", "send-keys", "w1:p1", "2"])
            self.assertEqual(ap.choose(PANE, 3)[0], 409)  # 要打字的选项不发键
            self.assertEqual(run.call_count, 1)


class TestAskTranscript(unittest.TestCase):
    def setUp(self):
        import tempfile, os, pathlib
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        (pathlib.Path(d.name) / "proj").mkdir()
        self.f = pathlib.Path(d.name) / "proj" / "sid1.jsonl"
        p = mock.patch.dict(os.environ, {"TOWER_CLAUDE_PROJECTS": d.name})
        p.start()
        self.addCleanup(p.stop)
        self.pane = {**PANE, "sid": "sid1", "agent": "claude"}

    def write(self, *blocks):
        self.f.write_text("\n".join(json.dumps({"type": "assistant" if b["type"] == "tool_use" else "user", "message": {"content": [b]}}) for b in blocks), encoding="utf-8")

    def use(self, i, qs=QS):
        return {"type": "tool_use", "id": i, "name": "AskUserQuestion", "input": {"questions": qs}}

    def test_card_from_transcript(self):
        self.write(self.use("t1"))
        with mock.patch.object(ap, "read_screen", return_value=ASK):
            c = ap.card(self.pane)
        self.assertEqual(c["q"], QS[0]["question"])
        self.assertEqual([(o["n"], o["t"], o.get("d")) for o in c["opts"]],
                         [(1, "只删这句", "本单修好，2 张邮箱单可能丢"), (2, "删掉同时补通用规则", "更稳，但要多测"),
                          (3, "Type something.", None), (4, "Chat about this", None)])
        self.assertTrue(c["opts"][2]["type"])

    def test_pending_keeps_default_interface_and_can_include_round_id(self):
        self.write(self.use("t1"))
        self.assertEqual(ap.askq.pending(self.pane), QS)
        self.assertEqual(ap.askq.pending(self.pane, with_id=True), ("t1", QS))
        self.write(self.use("t1"), {"type": "tool_result", "tool_use_id": "t1"})
        self.assertIsNone(ap.askq.pending(self.pane, with_id=True))

    def test_identical_questions_have_distinct_round_ids(self):
        self.write(self.use("t1"))
        with mock.patch.object(ap, "read_screen", return_value=ASK):
            first = ap.card(self.pane)
            self.write(self.use("t1"), {"type": "tool_result", "tool_use_id": "t1"}, self.use("t2"))
            second = ap.card(self.pane)
        self.assertEqual((first["q"], first["opts"]), (second["q"], second["opts"]))
        self.assertEqual((first.get("id"), second.get("id")), ("t1", "t2"))

    def test_answered_ignored_and_last_unanswered_wins(self):
        self.write(self.use("t1"), {"type": "tool_result", "tool_use_id": "t1"})
        with mock.patch.object(ap, "read_screen", return_value="没有选项"):
            self.assertEqual(ap.card(self.pane), {"q": "", "opts": []})

    def test_second_question_picked_by_screen_and_multiselect(self):
        self.write(self.use("t1"))
        screen = " ☐ 测试\n\n要不要加测试？\n\n  1. 加\n  2. Type something.\n"
        with mock.patch.object(ap, "read_screen", return_value=screen):
            c = ap.card(self.pane)
        self.assertEqual((c["q"], [o["t"] for o in c["opts"]], c["multi"]), ("要不要加测试？", ["加"], True))

    def test_choose_verifies_screen(self):
        self.write(self.use("t1"))
        run = mock.Mock(return_value=mock.Mock(returncode=0))
        with mock.patch.object(ap.subprocess, "run", run):
            with mock.patch.object(ap, "read_screen", return_value=ASK):
                self.assertEqual(ap.choose(self.pane, 1), (202, "已选择"))
                self.assertEqual(ap.choose(self.pane, 3)[0], 409)
            with mock.patch.object(ap, "read_screen", return_value="屏幕换成别的了\n"):
                self.assertEqual(ap.choose(self.pane, 1)[0], 409)
        self.assertEqual(run.call_count, 1)

    def test_stale_ask_does_not_cover_permission_box(self):
        self.write(self.use("t1"))
        with mock.patch.object(ap, "read_screen", return_value=CLAUDE):
            self.assertIn("rm -rf build", ap.card(self.pane)["q"])


class TestCard(unittest.TestCase):
    def test_opencode_no_longer_uses_claude_screen_parsing(self):
        # 改前：OpenCode 一律 403「请在终端操作」。改后走它自己的 SQLite 数据源，
        # 但绝不把 Claude 的读屏结果当 OpenCode 的题目（那条路会让卡片画错题）。
        pane = dict(PANE, agent="opencode", sid=None)
        with mock.patch.object(ap, "read_screen", return_value=CLAUDE) as read, \
                mock.patch.object(ap.subprocess, "run") as run:
            self.assertEqual(ap.card(pane), {"q": "", "opts": []})
            self.assertNotEqual(ap.choose(pane, 1)[0], 202)
        run.assert_not_called()

    def test_not_blocked(self):
        with mock.patch.object(ap, "read_screen") as r:
            self.assertIsNone(ap.card({**PANE, "status": "在跑"}))
        r.assert_not_called()

    def test_unparsed_fallback(self):
        with mock.patch.object(ap, "read_screen", return_value="没有选项"):
            self.assertEqual(ap.card(PANE), {"q": "", "opts": []})

    def test_choose(self):
        run = mock.Mock(return_value=mock.Mock(returncode=0))
        with mock.patch.object(ap, "read_screen", return_value=CLAUDE), mock.patch.object(ap.subprocess, "run", run):
            self.assertEqual(ap.choose(PANE, 2), (202, "已选择"))
            run.assert_called_once()
            self.assertEqual(run.call_args[0][0], ["herdr", "pane", "send-keys", "w1:p1", "2"])
            for bad in (0, 4, 10, "1", True, None, 1.0):
                self.assertIn(ap.choose(PANE, bad)[0], (400, 409), bad)
            self.assertEqual(ap.choose(PANE, 4)[0], 409)  # 选项不存在
            self.assertEqual(ap.choose(None, 1)[0], 409)
            self.assertEqual(run.call_count, 1)

    def test_choose_screen_changed(self):
        with mock.patch.object(ap, "read_screen", return_value="屏幕变了"), mock.patch.object(ap.subprocess, "run") as run:
            self.assertEqual(ap.choose(PANE, 1)[0], 409)
            self.assertEqual(ap.choose({**PANE, "status": "在跑"}, 1)[0], 409)
        run.assert_not_called()


class TestList(unittest.TestCase):
    def test_order_like_herdr_priority(self):
        mk = lambda i, s, mt=0: {"id": i, "name": i, "status": s, "color": "#000", "mt": mt}
        g = [("甲", [mk("a", "空闲", 9), mk("b", "在跑", 1), mk("c", "等确认"), mk("e", "做完")]), ("乙", [mk("d", "等确认", 5), mk("f", "在跑", 7)])]
        out = mirror_list.arrange(g)
        self.assertEqual([(s, [p["id"] for p in ps]) for s, ps in out], [("", ["d", "c", "f", "b", "e", "a"])])  # 跨 space 平铺，同档最近动静在前
        self.assertIn("<span class=\"nm\">c</span>", mirror_list.side(g, None))
        self.assertNotIn("<h3", mirror_list.side(g, None))
        self.assertEqual(mirror_list.arrange([]), [])


class TestChoosePost(R.TestPost):
    def test_opencode_choose_reaches_its_own_source(self):
        # 改前：路由层一律 403。改后 OpenCode 走自己的数据源；没题就 409，绝不读 Claude 屏幕、不发键。
        pane = dict(PANE, agent="opencode", sid=None)
        with mock.patch.object(R.srv.sess, "sessions", return_value=[("OpenCode", [pane])]):
            for body in ('{"n": 1}', '{"multi": [1]}', '{"answers": []}'):
                self.assertEqual(self.post("/s/w1%3Ap1/choose", body)[0], 409)
        self.run.assert_not_called()

    def setUp(self):
        super().setUp()
        p = mock.patch.object(R.srv.sess, "sessions", return_value=[("一号", [PANE])])
        p.start()
        self.addCleanup(p.stop)
        self.run = mock.Mock(return_value=mock.Mock(returncode=0))
        for q in (mock.patch.object(ap, "read_screen", return_value=CLAUDE), mock.patch.object(ap.subprocess, "run", self.run)):
            q.start()
            self.addCleanup(q.stop)

    def test_choose_ok(self):
        self.assertEqual(self.post("/s/w1%3Ap1/choose", '{"n": 1}'), (202, "已选择"))
        self.assertEqual(self.run.call_args[0][0], ["herdr", "pane", "send-keys", "w1:p1", "1"])

    def test_choose_rejections(self):
        c = "/s/w1%3Ap1/choose"
        self.assertEqual(self.post(c, '{"n": 1}', token=None)[0], 403)
        self.assertEqual(self.post(c, '{"n": 1}', origin="http://evil.com")[0], 403)
        self.assertEqual(self.post(c, '{"n": 1}', token="bad")[0], 403)
        for body in ('{"n": 1, "text": "rm"}', '{"text": "1"}', '[1]', '{"n"', json.dumps({"n": 1, "pad": "x" * 100})):
            self.assertEqual(self.post(c, body)[0], 400, body)
        self.assertEqual(self.post(c, '{"n": "1"}')[0], 400)
        self.assertEqual(self.post(c, '{"n": 7}')[0], 409)
        self.assertEqual(self.post("/s/w9%3Ap9/choose", '{"n": 1}')[0], 404)
        self.assertEqual(self.post("/s/..%2f/choose", '{"n": 1}')[0], 404)
        self.run.assert_not_called()


class TestSplitQ(unittest.TestCase):
    def test_bash_box_cmd_extracted_raw(self):
        q = ap.parse_prompt(CLAUDE)["q"]
        x = ap.split_q(q)
        self.assertEqual((x["tool"], x["ask"]), ("Bash", "Do you want to proceed?"))
        self.assertTrue(x["cmd"].startswith("rm -rf build && npm run build"))
        with mock.patch.object(ap, "read_screen", return_value=CLAUDE.replace("rm -rf build &&", "curl -H 'Authorization: Bearer abcdefghijk' &&")):
            c = ap.card(PANE)
        self.assertIn("abcdefghijk", str(c))  # 本地审批卡按原文
        self.assertEqual([o["n"] for o in c["opts"]], [1, 2, 3])  # 选项照旧，仍只发数字

    def test_unknown_format_falls_back_to_question_only(self):
        for scr in (CODEX, BOXED):
            self.assertEqual(ap.split_q(ap.parse_prompt(scr)["q"]), {})
        with mock.patch.object(ap, "read_screen", return_value=CODEX):
            c = ap.card(PANE)
        self.assertNotIn("cmd", c)
        self.assertTrue(c["opts"])


if __name__ == "__main__":
    unittest.main()


class TestPreview(unittest.TestCase):
    SCREEN = (Path(__file__).parent / "fixtures" / "claude_askq_preview.txt").read_text()

    def test_parse_strips_preview_box(self):
        c = ap.parse_prompt(self.SCREEN)
        self.assertEqual([o["t"] for o in c["opts"]], ["甲方案", "乙方案"])
        self.assertTrue(c["preview"])
        self.assertTrue(c["q"].endswith("测试：选哪个布局？"))
        self.assertNotIn("d", c["opts"][1])

    def test_choose_sends_enter_with_preview(self):
        run = mock.Mock(return_value=mock.Mock(returncode=0))
        with mock.patch.object(ap, "read_screen", return_value=self.SCREEN), mock.patch.object(ap.askq, "pending", return_value=None), \
                mock.patch.object(ap.subprocess, "run", run):
            self.assertEqual(ap.choose({"id": "w1:p1", "agent": "claude", "status": ap.BLOCKED}, 2)[0], 202)
        self.assertEqual(run.call_args[0][0], ["herdr", "pane", "send-keys", "w1:p1", "2", "Enter"])


NODOT_PERMISSION = """────────────────────────────────────────
Do you want to proceed?

Bash command

  pnpm exec vitest run electron/relay/client.test.ts
  Run the relay client tests

❯ 1  Yes
  2  Yes, and don't ask again for pnpm exec vitest commands in /Users/demo/proj
  3  No, and tell Claude what to do differently (esc)

"""


class TestPermissionFallbackAndFormat(unittest.TestCase):
    def wait(self, screen, *, tool={"id": "t1", "name": "Bash"}):
        pane = {**PANE, "agent": "claude", "status": "做完"}
        with mock.patch.object(ap.askq, "pending", return_value=None), \
                mock.patch.object(ap.askq, "pending_tool", return_value=tool), \
                mock.patch.object(ap, "read_screen", return_value=screen):
            return ap.waiting_ask(pane)

    def test_nodot_numbered_options_are_parsed(self):
        c = ap.parse_prompt(NODOT_PERMISSION)
        self.assertIsNotNone(c)
        self.assertEqual([o["n"] for o in c["opts"]], [1, 2, 3])
        self.assertEqual(c["opts"][0]["t"], "Yes")
        self.assertTrue(c["opts"][2]["no"])

    def test_bottom_nodot_permission_beats_earlier_dotted_list(self):
        scr = "刚才的计划：\n1. 先改配置\n2. 再跑测试\n\n" + NODOT_PERMISSION
        c = ap.parse_prompt(scr)
        self.assertEqual([o["t"] for o in c["opts"]][:1], ["Yes"])
        self.assertTrue(self.wait(scr))

    def test_choose_works_on_nodot_permission(self):
        run = mock.Mock(return_value=mock.Mock(returncode=0))
        with mock.patch.object(ap, "read_screen", return_value=NODOT_PERMISSION), \
                mock.patch.object(ap.askq, "pending", return_value=None), \
                mock.patch.object(ap.subprocess, "run", run):
            self.assertEqual(ap.choose(PANE, 1), (202, "已选择"))
        self.assertEqual(run.call_args[0][0], ["herdr", "pane", "send-keys", "w1:p1", "1"])

    def test_split_q_supports_ask_line_at_top(self):
        q = ap.parse_prompt(NODOT_PERMISSION)["q"]
        x = ap.split_q(q)
        self.assertEqual((x["tool"], x["ask"]), ("Bash", "Do you want to proceed?"))
        self.assertIn("pnpm exec vitest run", x["cmd"])

    def test_waiting_ask_catches_permission_prompts_when_herdr_misses_blocked(self):
        for scr in (CLAUDE, CODEX, NODOT_PERMISSION, BOXED):
            with self.subTest(head=scr[:24]):
                self.assertTrue(self.wait(scr))

    def test_waiting_ask_ignores_stale_or_non_permission_lists(self):
        stale = CLAUDE + "\n❯ 后来又继续聊了\n"
        stale_idle_prompt = CLAUDE + "\n❯ \n"
        normal_list = "改动计划如下：\n\n1. 修改样式\n2. 补充单测\n\n❯ \n"
        normal_yes_no = "结论如下：\n1. Yes 表示启用\n2. No 表示关闭\n已完成全部说明。\n"
        for scr in (stale, stale_idle_prompt, normal_list, normal_yes_no, ""):
            with self.subTest(scr=scr[:30]):
                self.assertFalse(self.wait(scr))

    def test_pending_tool_from_transcript_triggers_and_closes_cleanly(self):
        import tempfile, os, pathlib
        with tempfile.TemporaryDirectory() as d:
            proj = pathlib.Path(d) / "proj"
            proj.mkdir()
            f = proj / "sid-perm.jsonl"
            pane = {**PANE, "sid": "sid-perm", "agent": "claude", "status": "做完"}
            use = {"type": "tool_use", "id": "tu1", "name": "Bash", "input": {"command": "pnpm test"}}
            res = {"type": "tool_result", "tool_use_id": "tu1", "content": "ok"}
            with mock.patch.dict(os.environ, {"TOWER_CLAUDE_PROJECTS": d}), \
                    mock.patch.object(ap, "read_screen", return_value=NODOT_PERMISSION) as rd:
                f.write_text(json.dumps({"type": "assistant", "message": {"content": [use]}}) + "\n", encoding="utf-8")
                self.assertTrue(ap.waiting_ask(pane))
                self.assertEqual(rd.call_count, 1)
                f.write_text("\n".join(json.dumps({"message": {"content": [b]}}) for b in (use, res)) + "\n", encoding="utf-8")
                self.assertFalse(ap.waiting_ask(pane))
                self.assertEqual(rd.call_count, 1)  # 已闭合工具调用不再读屏
