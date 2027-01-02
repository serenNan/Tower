"""OpenCode question 提问的只读取数：只认 running、结构转成与 Claude 同形、坏数据一律未知。"""
import json, os, sqlite3, sys, tempfile, unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills/central-hub/scripts"))
import tower_plugins.ai_opencode.question as oq


def question(call="call_1", status="running", multi=False, questions=None):
    return {"type": "tool", "tool": "question", "callID": call,
            "state": {"status": status, "input": {"questions": questions if questions is not None else [
                {"header": "本线提交", "question": "要现在提交吗？", "options": [
                    {"label": "现在提交（推荐）", "description": "只在 worktree 分支上提交"},
                    {"label": "先不提交", "description": "改动留在工作区"}]}]}}}


def two_questions():
    return [{"header": "第一题", "question": "选哪个方案？", "options": [
                {"label": "A 方案", "description": "改动小"},
                {"label": "B 方案", "description": "改动大"}]},
            {"header": "第二题", "question": "要不要一起改？", "multiSelect": True, "options": [
                {"label": "改前端"}, {"label": "改后端"}]}]


class QuestionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / "data"
        self.data.mkdir()
        self.env = mock.patch.dict(os.environ, {"TOWER_OPENCODE_DATA": str(self.data)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.db = self.data / "opencode.db"
        with closing(sqlite3.connect(self.db)) as c, c:
            c.executescript("""CREATE TABLE part (id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT,
                               time_created INTEGER, time_updated INTEGER, data TEXT);""")

    def add(self, pid, data, sid="ses_q", at=1000):
        raw = data if isinstance(data, str) else json.dumps(data)
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("INSERT INTO part VALUES (?,?,?,?,?,?)", (pid, "msg_1", sid, at, at, raw))

    def test_returns_running_question_in_claude_shape(self):
        self.add("prt_1", question())
        q = oq.pending("ses_q")
        self.assertEqual(q["id"], "prt_1")
        self.assertEqual(q["q"], "要现在提交吗？")
        self.assertEqual(q["header"], "本线提交")
        self.assertEqual([(o["n"], o["t"]) for o in q["opts"]],
                         [(1, "现在提交（推荐）"), (2, "先不提交")])
        self.assertEqual(q["opts"][0]["d"], "只在 worktree 分支上提交")
        self.assertFalse(q.get("multi"))

    def test_completed_question_is_not_pending(self):
        self.add("prt_1", question(status="completed"))
        self.assertIsNone(oq.pending("ses_q"))

    def test_error_status_is_not_pending(self):
        self.add("prt_1", question(status="error"))
        self.assertIsNone(oq.pending("ses_q"))

    def test_latest_question_wins(self):
        self.add("prt_1", question(call="c1", status="completed"), at=1000)
        self.add("prt_2", question(call="c2", status="running"), at=2000)
        self.assertEqual(oq.pending("ses_q")["id"], "prt_2")

    def test_never_falls_back_to_older_question(self):
        # 最新一次已答完就是没有待答；不许翻出更早的旧题当成当前题
        self.add("prt_1", question(call="c1", status="running"), at=1000)
        self.add("prt_2", question(call="c2", status="completed"), at=2000)
        self.assertIsNone(oq.pending("ses_q"))

    def test_answered_reports_status(self):
        self.add("prt_1", question(call="c1", status="running"))
        self.assertIs(oq.answered("prt_1"), False)
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE part SET data=? WHERE id='prt_1'", (json.dumps(question(call="c1", status="completed")),))
        self.assertIs(oq.answered("prt_1"), True)

    def test_answered_unknown_when_missing_or_bad(self):
        self.assertIsNone(oq.answered("prt_missing"))
        self.assertIsNone(oq.answered(""))
        self.assertIsNone(oq.answered(None))
        self.add("prt_bad", "not json")
        self.assertIsNone(oq.answered("prt_bad"))

    def test_other_session_is_ignored(self):
        self.add("prt_1", question(), sid="ses_other")
        self.assertIsNone(oq.pending("ses_q"))

    def test_multi_select_flag(self):
        self.add("prt_1", question(multi=True, questions=[
            {"header": "多选", "question": "要改哪些？", "multiSelect": True,
             "options": [{"label": "前端"}, {"label": "后端"}]}]))
        self.assertTrue(oq.pending("ses_q")["multi"])

    def test_multiple_questions_keep_all(self):
        self.add("prt_1", question(questions=two_questions()))
        q = oq.pending("ses_q")
        self.assertEqual(len(q["qs"]), 2)
        self.assertEqual(q["q"], "选哪个方案？")
        self.assertTrue(q["qs"][1]["multi"])

    def test_bad_payload_is_unknown(self):
        for bad in ("not json", json.dumps({"tool": "question"}), json.dumps({"tool": "question", "state": {}}),
                    json.dumps({"tool": "question", "state": {"status": "running", "input": {}}}),
                    json.dumps({"tool": "question", "state": {"status": "running", "input": {"questions": []}}}),
                    json.dumps({"tool": "question", "state": {"status": "running",
                                                              "input": {"questions": [{"options": []}]}}})):
            self.assertIsNone(oq.pending("ses_q"), bad)

    def test_missing_or_broken_db_returns_none_without_creating(self):
        self.db.unlink()
        self.assertIsNone(oq.pending("ses_q"))
        self.assertFalse(self.db.exists())
        self.db.write_text("not sqlite")
        self.assertIsNone(oq.pending("ses_q"))

    def test_read_only_never_writes(self):
        self.add("prt_1", question())
        before = self.db.stat().st_size
        oq.pending("ses_q")
        self.assertEqual(self.db.stat().st_size, before)

    def test_bad_sid_is_rejected(self):
        for bad in (None, "", "../x", "ses_", 123):
            self.assertIsNone(oq.pending(bad))


if __name__ == "__main__":
    unittest.main()
