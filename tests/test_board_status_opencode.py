"""OpenCode idle 入口：复用状态解析，SQLite 回退只读临时样本。"""
import io
import json
import os
import sqlite3
import sys
from contextlib import closing
from unittest import mock

from tests.test_board_status import Base, SD, bs


class TestOpenCode(Base):
    def setUp(self):
        super().setUp()
        self.data = self.root / "opencode"
        self.data.mkdir()
        patch = mock.patch.dict(os.environ, {"TOWER_OPENCODE_DATA": str(self.data)})
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(sys, "path", [str(SD), *sys.path])
        patch.start()
        self.addCleanup(patch.stop)
        import tower_plugins.ai_opencode.board as board_status_opencode
        self.bso = board_status_opencode
        self.sid = "ses_fixture"

    def run_idle(self, **payload):
        payload = {"session_id": self.sid, **payload}
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(payload))):
            self.assertEqual(bs.main(["--from-opencode"]), 0)
        self.popen.assert_not_called()
        path = self.sd / f"{self.sid}.json"
        return json.loads(path.read_text()) if path.exists() else None

    def sample(self):
        with closing(sqlite3.connect(self.data / "opencode.db")) as conn, conn:
            conn.executescript("""CREATE TABLE message (id TEXT, session_id TEXT, time_created INTEGER, data TEXT);
                CREATE TABLE part (id TEXT, message_id TEXT, time_created INTEGER, data TEXT);
                CREATE TABLE session (id TEXT, cost REAL);""")
            conn.execute("INSERT INTO session VALUES (?,?)", (self.sid, 7.5))
            for index, (role, cost, parts) in enumerate([
                ("assistant", 1.25, [{"type": "text", "text": "旧回复"}]),
                ("assistant", 2.5, [{"type": "text", "text": "结果"},
                                    {"type": "text", "text": "AWAITING: 批方案"},
                                    {"type": "text", "text": "忽略", "ignored": True},
                                    {"type": "text", "text": "合成", "synthetic": True}]),
                ("assistant", 0.25, [{"type": "reasoning", "text": "思考"}]),
                ("user", 99, [{"type": "text", "text": "不是助手"}]),
            ]):
                info = dict(role=role, cost=cost, modelID="test-model", path={"cwd": "/fixture"})
                conn.execute("INSERT INTO message VALUES (?,?,?,?)", (f"m{index}", self.sid, index, json.dumps(info)))
                for pindex, part in enumerate(parts):
                    conn.execute("INSERT INTO part VALUES (?,?,?,?)", (f"p{index}_{pindex}", f"m{index}", pindex, json.dumps(part)))

    def test_multi_awaiting_and_backend(self):
        with mock.patch.object(bs, "update", side_effect=AssertionError("不能读 jsonl")):
            st = self.run_idle(cwd="/project", pane_id="p1", text="已完成\nAWAITING:\n1. 批方案\n2. 给资料",
                               cost_usd=1.5, model="test-model")
        self.assertEqual(st["awaiting_items"], ["批方案", "给资料"])
        self.assertEqual((st["last_line"], st["awaiting"], st["state"]), ("已完成", "批方案；给资料", "等用户"))
        self.assertEqual((st["session_id"], st["cwd"], st["transcript"], st["backend"]),
                         (self.sid, "/project", "", "opencode"))
        self.assertEqual((st["cost_usd"], st["by_model"]), (1.5, {"test-model": 1.5}))
        for field in ("updated", "awaiting_at", "state_at"):
            self.assertTrue(st[field])

    def test_states_and_merge(self):
        for text, state in [("AWAITING: 请批", "等用户"), ("DONE task\nAWAITING: 无", "完成"),
                            ("BLOCKED task\nAWAITING: 缺资料", "卡住"),
                            ("AWAITING: 待合 oc-board-plugin abc1234", "待合")]:
            with self.subTest(text=text):
                st = self.run_idle(text=text)
                self.assertEqual(st["state"], state)
                self.assertEqual((st["merge_branch"], st["merge_sha"]),
                                 ("oc-board-plugin", "abc1234") if state == "待合" else ("", ""))

    def test_second_call_keeps_cost_offsets_and_cwd(self):
        self.run_idle(cwd="/project", text="AWAITING: 批方案", cost_usd=2, model="test-model")
        old = json.loads((self.sd / f"{self.sid}.json").read_text())
        old.update(offsets={"old": 10}, last_ids={"old": ["m1", 2]})
        bs.save(self.sd, self.sid, old)
        st = self.run_idle(text="AWAITING: 给资料")
        self.assertEqual((st["cost_usd"], st["awaiting"], st["cwd"]), (2, "给资料", "/project"))
        self.assertEqual((st["offsets"], st["last_ids"]), ({"old": 10}, {"old": ["m1", 2]}))
        self.assertEqual(st["by_model"], {"test-model": 2})

    def test_explicit_zero_cost_overrides_sqlite(self):
        self.sample()
        st = self.run_idle(text="DONE task", cost_usd=0, model="provided-model")
        self.assertEqual((st["cost_usd"], st["by_model"]), (0, {"provided-model": 0}))

    def test_sqlite_fallback_text_cwd_and_session_cost(self):
        self.sample()
        st = self.run_idle()
        self.assertEqual((st["last_line"], st["awaiting"], st["cwd"]), ("结果", "批方案", "/fixture"))
        self.assertEqual(st["cost_usd"], 7.5)

    def test_sqlite_cost_without_replacing_supplied_text(self):
        self.sample()
        with mock.patch.object(self.bso, "opencode_snapshot", side_effect=AssertionError("累计费用不应遍历消息")):
            st = self.run_idle(text="AWAITING: 新方案", cwd="/explicit", model="test-model")
        self.assertEqual((st["awaiting"], st["cwd"], st["cost_usd"]), ("新方案", "/explicit", 7.5))
        self.assertEqual(st["by_model"], {"test-model": 7.5})

    def test_message_cost_fallback_without_session_table(self):
        self.sample()
        with closing(sqlite3.connect(self.data / "opencode.db")) as conn, conn:
            conn.execute("DROP TABLE session")
        self.assertEqual(self.run_idle(text="DONE task")["cost_usd"], 4.0)

    def test_session_cost_zero_is_not_replaced_by_message_sum(self):
        self.sample()
        with closing(sqlite3.connect(self.data / "opencode.db")) as conn, conn:
            conn.execute("UPDATE session SET cost=0")
        self.assertEqual(self.run_idle(text="DONE task")["cost_usd"], 0)

    def test_non_numeric_payload_cost_uses_session_total(self):
        self.sample()
        for value in ("0.25", False, None):
            with self.subTest(cost=value):
                self.assertEqual(self.run_idle(text="DONE task", cost_usd=value)["cost_usd"], 7.5)

    def test_session_cost_missing_database_does_not_create_it(self):
        self.assertIsNone(self.bso.opencode_session_cost(self.sid))
        self.assertFalse((self.data / "opencode.db").exists())

    def test_null_or_missing_session_cost_falls_back(self):
        self.sample()
        for sql in ("UPDATE session SET cost=NULL", "DELETE FROM session"):
            with self.subTest(sql=sql):
                with closing(sqlite3.connect(self.data / "opencode.db")) as conn, conn:
                    conn.execute(sql)
                self.assertIsNone(self.bso.opencode_session_cost(self.sid))
                self.assertEqual(self.run_idle(text="DONE task")["cost_usd"], 4.0)

    def test_plugin_payload_omits_message_cost(self):
        plugin = SD.parent / "opencode-plugin/tower-board.js"
        self.assertNotIn("cost_usd", plugin.read_text())

    def test_missing_or_blank_text_is_silent_and_does_not_write(self):
        for text in (None, "", "  \n"):
            with self.subTest(text=text), mock.patch.object(sys, "stderr", io.StringIO()) as err:
                self.assertIsNone(self.run_idle(text=text))
                self.assertEqual(err.getvalue(), "")
        self.run_idle(text="AWAITING: 保留")
        before = (self.sd / f"{self.sid}.json").read_bytes()
        self.run_idle(text="")
        self.assertEqual((self.sd / f"{self.sid}.json").read_bytes(), before)

    def test_malformed_stdin_returns_zero(self):
        with mock.patch.object(sys, "stdin", io.StringIO("not json")), \
                mock.patch.object(sys, "stderr", io.StringIO()) as err:
            self.assertEqual(bs.main(["--from-opencode"]), 0)
        self.assertLessEqual(len(err.getvalue().splitlines()), 1)
        self.assertFalse(self.sd.exists())
