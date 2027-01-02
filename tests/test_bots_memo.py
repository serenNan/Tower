"""机器人的规矩和笔记：谁能改、记多少、什么时候送到、坏了不冲掉。"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_sessions  # noqa: F401 先把核心加载起来
from tower_app.plugin_api import Request
from tower_plugins.bots import launch, memo, memo_cli, mention, snapshot, store, web

SID = "11112222-3333-4444-5555-666677778888"
HOOK = ROOT / "tower_app/features/web/share/guard/hook.py"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        fake = self.tmp / "bin/herdr"  # 假的窗口查询：窗口号 -> 名字、里面登记的会话
        fake.parent.mkdir()
        fake.write_text('#!/bin/sh\ncat "$(dirname "$0")/../pane-$3.json" 2>/dev/null\n')
        fake.chmod(0o755)
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_BOTS_FILE": str(self.tmp / "bots.json"), "TOWER_BOTS_LOG": str(self.tmp / "bots.log"), 
            "TOWER_SHARE_GUARD_DIR": str(self.tmp / "guard"), "TOWER_HUB_ANSWER_LOG": str(self.tmp / "ha.log"),
            "HERDR_PANE_ID": "w1:p1", "PATH": f"{fake.parent}:{os.environ['PATH']}"}))
        os.environ.pop("TOWER_SHARE_GUARD_STICKY", None)
        self.bot = store.save_profile({"name": "巡检助手", "role": "看构建结果"})["id"]
        self.pane("w1:p1", "巡检助手")
        self.pane("w1:p2", "#3 修登录")

    def pane(self, pane, label, sid=""):
        session = {"agent_session": {"kind": "id", "value": sid}} if sid else {}
        (self.tmp / f"pane-{pane}.json").write_text(json.dumps({"result": {"pane": {"label": label, **session}}}, ensure_ascii=False))

    def texts(self, kind):
        return [r["text"] for r in memo.read(self.bot)[kind]]

    def rule(self, text="先说结论"):
        memo.change(self.bot, "rule_add", text=text)


class KeepTest(Base):
    def test_only_the_user_makes_a_rule(self):
        memo.ask(self.bot, "以后先说结论")
        self.assertEqual((self.texts("rules"), self.texts("asks")), ([], ["以后先说结论"]))
        with self.assertRaisesRegex(ValueError, "等着"):
            memo.ask(self.bot, " 以后先说结论 ")
        memo.change(self.bot, "ask_yes", 1, "以后先说结论，再说原因")
        self.assertEqual((self.texts("rules"), self.texts("asks")), (["以后先说结论，再说原因"], []))
        with self.assertRaisesRegex(ValueError, "已经是规矩"):
            memo.ask(self.bot, "以后先说结论，再说原因")
        memo.ask(self.bot, "别发表情")
        memo.change(self.bot, "ask_no", memo.read(self.bot)["asks"][0]["n"])
        self.assertEqual((len(self.texts("rules")), self.texts("asks")), (1, []))

    def test_notes_need_a_reason_and_have_a_limit(self):
        with self.assertRaisesRegex(ValueError, "缘由"):
            memo.note(self.bot, "随手记一条", "")
        for i in range(memo.NOTES):
            memo.note(self.bot, f"第{i}条", "纠正")
        with self.assertRaisesRegex(ValueError, "记满"):
            memo.note(self.bot, "再来一条", "再犯")
        ids = [r["n"] for r in memo.read(self.bot)["notes"]][:3]
        memo.note(self.bot, "前三条合成一条", "再犯", ids)
        self.assertEqual((len(self.texts("notes")), self.texts("notes")[-1]), (memo.NOTES - 2, "前三条合成一条"))
        with self.assertRaisesRegex(ValueError, "没有这条"):
            memo.note(self.bot, "合并错了", "再犯", [999])
        self.assertEqual(len(self.texts("notes")), memo.NOTES - 2)

    def test_user_edits_and_promotes(self):
        self.rule()
        memo.note(self.bot, "周一数据晚到", "再犯")
        rule, note = memo.read(self.bot)["rules"][0]["n"], memo.read(self.bot)["notes"][0]["n"]
        memo.change(self.bot, "rule_set", rule, "先说结论，再说原因")
        memo.change(self.bot, "note_up", note)
        self.assertEqual((self.texts("rules"), self.texts("notes")), (["先说结论，再说原因", "周一数据晚到"], []))
        memo.change(self.bot, "rule_del", rule)
        self.assertEqual(self.texts("rules"), ["周一数据晚到"])
        for bad in ("", "长" * (memo.LONG + 1)):
            with self.assertRaises(ValueError):
                memo.change(self.bot, "rule_add", text=bad)
        with self.assertRaisesRegex(ValueError, "不认识"):
            memo.change(self.bot, "boom")

    def test_broken_file_is_left_alone(self):
        self.rule()
        path = self.tmp / "bot-memo" / f"{self.bot}.json"
        for bad in ("{", '{"rules": "x"}', '{"rules": [{"text": "没编号"}]}'):
            path.write_text(bad)
            for run in (lambda: memo.read(self.bot), self.rule, lambda: memo.note(self.bot, "x", "纠正")):
                with self.assertRaisesRegex(ValueError, "读不出来"):
                    run()
            self.assertEqual(path.read_text(), bad)
        with self.assertRaises(ValueError):
            memo.read("../bots")


class ToldTest(Base):
    def take(self, pane="w1:p1", sid=SID):
        return memo.take(sid, pane)

    def test_once_then_again_when_the_user_changes_something(self):
        self.rule()
        first = self.take()
        for part in ("巡检助手", "看构建结果", "先说结论", "bot_memo.py"):
            self.assertIn(part, first)
        self.assertEqual(self.take(), "")
        memo.note(self.bot, "周一数据晚到", "再犯")
        self.assertEqual(self.take(), "")  # 它自己刚记的，不用再念给它听
        self.rule("别发表情")
        self.assertIn("周一数据晚到", self.take())
        memo.change(self.bot, "note_del", memo.read(self.bot)["notes"][0]["n"])
        self.assertNotIn("周一数据晚到", self.take() or "周一数据晚到")
        store.save_profile({"id": self.bot, "name": "巡检助手", "role": "只看测试"})
        self.assertIn("只看测试", self.take())
        self.assertIn("别发表情", self.take(sid="new-session"))

    def test_others_get_nothing(self):
        self.rule()
        self.assertEqual((self.take("w1:p2"), self.take("w1:p9"), self.take(""), self.take(sid="../x")), ("",) * 4)
        self.pane("w1:p1", "巡检助手", "another-session")  # 机器人自己在窗口里又起了一个子进程
        self.assertEqual(self.take(), "")
        self.pane("w1:p1", "巡检助手", SID)
        self.assertTrue(self.take())
        self.assertEqual(memo.SKIP, set(snapshot.SELF_RUN))
        voice = store.save_profile({"name": "语音前台"})["id"]
        memo.change(voice, "rule_add", text="x")
        self.pane("w1:p3", "语音前台")
        self.assertEqual(self.take("w1:p3", "voice-session"), "")

    def test_broken_parts_never_stop_the_message(self):
        self.rule()
        (self.tmp / "bot-memo" / f"{self.bot}.json").write_text("{")
        self.assertEqual(self.take(), "")
        (self.tmp / "bots.json").write_text("{")
        self.assertEqual(self.take(), "")

    def hook(self, event, **data):
        r = subprocess.run([sys.executable, str(HOOK), event], input=json.dumps({"session_id": SID, "cwd": str(self.tmp), **data}), capture_output=True, text=True, timeout=30)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""

    def test_through_the_real_hook(self):
        self.rule()
        self.assertNotIn("先说结论", self.hook("prompt", prompt="[外部访客] 你好"))
        self.assertIn("先说结论", self.hook("prompt", prompt="在吗"))
        self.assertEqual(self.hook("prompt", prompt="在吗"), "")
        self.assertEqual(self.hook("start", source="resume"), "")
        self.assertIn("先说结论", self.hook("start", source="compact"))  # 压缩会把它压掉
        self.assertEqual(self.hook("prompt", prompt="在吗"), "")

    def test_guests_never_see_it(self):
        from tower_plugins.share.guard import state
        self.rule()
        self.assertNotIn("先说结论", self.hook("prompt", prompt=state.SANDBOX_PREFIX + "看看"))
        self.assertNotIn("先说结论", self.hook("start", source="compact"))  # 访客那一轮里压缩的
        self.hook("stop")
        got = self.hook("prompt", prompt="我回来了")
        self.assertIn("权限恢复正常", got)
        self.assertIn("先说结论", got)
        with mock.patch.dict(os.environ, {"TOWER_SHARE_GUARD_STICKY": "s1"}):
            self.rule("别发表情")
            self.assertNotIn("别发表情", self.hook("prompt", prompt="在吗") + self.hook("start", source="compact"))

    def test_told_again_after_a_day(self):
        self.rule()
        self.assertTrue(self.take())
        with mock.patch.object(memo.time, "time", return_value=memo.time.time() + memo.AGAIN + 1):
            self.assertTrue(self.take())
            self.assertEqual(self.take(), "")

    def test_hub_answers_still_come_along(self):
        from tower_plugins.hub_answer import told
        self.rule()
        told.note(SID, "#3 列表页", ["选 A"])
        got = self.hook("prompt", prompt="在吗")
        self.assertIn("先说结论", got)
        self.assertIn("#3 列表页：选 A", got)

    def test_first_words_at_launch(self):
        self.rule()
        self.assertIn("先说结论", launch._prompt(store.find(self.bot)))
        (self.tmp / "bot-memo" / f"{self.bot}.json").write_text("{")
        self.assertIn("巡检助手", launch._prompt(store.find(self.bot)))


class CommandTest(Base):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = memo_cli.main(list(argv))
        return code, out.getvalue() + err.getvalue()

    def test_what_a_bot_can_do(self):
        self.rule()
        code, text = self.run_cli("ask", "以后别发表情")
        self.assertEqual((code, self.texts("asks")), (0, ["以后别发表情"]))
        self.assertIn("还不算", text)
        self.assertEqual(self.run_cli("note", "--why", "再犯", "周一数据晚到")[0], 0)
        n = memo.read(self.bot)["notes"][0]["n"]
        self.assertEqual(self.run_cli("note", "--why", "纠正", "周一、周二数据晚到", "--merge", str(n))[0], 0)
        self.assertEqual(self.texts("notes"), ["周一、周二数据晚到"])
        self.assertIn("周一、周二数据晚到", self.run_cli("show")[1])
        code, text = self.run_cli("drop", str(memo.read(self.bot)["rules"][0]["n"]))  # 规矩它删不掉
        self.assertEqual((code, self.texts("rules")), (1, ["先说结论"]))
        self.assertEqual(self.run_cli("drop", str(memo.read(self.bot)["notes"][0]["n"]))[0], 0)
        self.assertEqual(self.texts("notes"), [])
        log = (self.tmp / "bots.log").read_text()
        self.assertIn("memo-note", log)
        self.assertNotIn("数据晚到", log)

    def test_not_a_bot(self):
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": "w1:p2"}):
            code, text = self.run_cli("ask", "x")
        self.assertEqual(code, 1)
        self.assertIn("不是机器人", text)


class WebTest(Base):
    def post(self, **data):
        got = web.memo_change(Request(path="/", data=data))
        return got.status, json.loads(got.body)

    def test_read_and_change(self):
        self.assertEqual(self.post(id=self.bot, op="rule_add", text="先说结论")[0], 200)
        code, got = self.post(id=self.bot, op="rule_add", text="先说结论")
        self.assertEqual(code, 400)
        self.assertIn("已经是规矩", got["error"])
        got = json.loads(web.memo_list(Request(path="/", query={"id": [self.bot]})).body)
        self.assertEqual(([r["text"] for r in got["rules"]], got["max"]), (["先说结论"], memo.NOTES))
        self.assertEqual(self.post(id="nobody", op="rule_add", text="x")[0], 404)
        self.assertEqual(web.memo_change(Request(path="/", data=None)).status, 400)
        self.assertNotIn("先说结论", (self.tmp / "bots.log").read_text())

    def test_a_guessed_bot_gets_its_own_profile_first(self):
        one = store.guess("部署台")
        self.assertEqual(self.post(id=one["id"], name="部署台", op="rule_add", text="先问再发")[0], 200)
        self.pane("w1:p4", "部署台")
        self.assertIn("先问再发", memo.take(SID, "w1:p4"))

    def test_deleted_bot_takes_its_rules_away(self):
        self.rule()
        self.assertEqual(web.delete(Request(path="/", data={"id": self.bot})).status, 200)
        self.assertEqual(store.save_profile({"name": "巡检助手"})["id"], self.bot)
        self.assertEqual(self.texts("rules"), [])
        self.assertEqual(len(list((self.tmp / "bot-memo/old").iterdir())), 1)

    def test_deleting_works_even_if_keeping_a_copy_fails(self):
        self.rule()
        with mock.patch.object(memo, "retire", side_effect=OSError("满了")):
            self.assertEqual(web.delete(Request(path="/", data={"id": self.bot})).status, 200)

    def test_waiting_rules_come_with_the_chat(self):
        memo.ask(self.bot, "以后先说结论")
        card = {"id": self.bot, "pane": "w1:p1", "hub": "work", "name": "巡检助手", "boss": False}
        with mock.patch.object(mention.snapshot, "snapshot", return_value={"bots": [card], "tasks": [], "live": {}}):
            got = mention.mentions_for("w1:p1")
            self.assertEqual((got["id"], [a["text"] for a in got["asks"]]), (self.bot, ["以后先说结论"]))
            (self.tmp / "bot-memo" / f"{self.bot}.json").write_text("{")
            self.assertEqual(mention.mentions_for("w1:p1")["asks"], [])


if __name__ == "__main__":
    unittest.main()
