"""脱敏 OpenCode SQLite/插件缓存样本，覆盖只读适配与热路径。"""
import json, os, sqlite3, sys, tempfile, unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills/central-hub/scripts"))
import tower_plugins.ai_opencode.records as oc


class OpenCodeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data, self.cache = Path(self.tmp.name) / "data", Path(self.tmp.name) / "cache"
        self.data.mkdir(); self.cache.mkdir()
        self.env = mock.patch.dict(os.environ, {"TOWER_OPENCODE_DATA": str(self.data), "TOWER_OPENCODE_CACHE": str(self.cache),
                                                "TOWER_MAGPIE_MODELS": str(self.cache / "magpie-models.json")})
        self.env.start(); self.addCleanup(self.env.stop)
        self.db = self.data / "opencode.db"
        with closing(sqlite3.connect(self.db)) as c, c:
            c.executescript('''CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT);
                CREATE TABLE part (id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT);
                CREATE INDEX message_session_time_created_id_idx ON message(session_id,time_created,id);
                CREATE INDEX part_message_id_idx ON part(message_id);''')
        self.path = "opencode:ses_fixture"
        self.model(1048576)

    def model(self, window):
        (self.cache / "models.json").write_text(json.dumps({"deepseek": {"models": {"deepseek-flash": {"name": "DeepSeek V4.1 Flash", "limit": {"context": window}}}}}))

    def message(self, mid, role="assistant", total=29242, completed=True, sid="ses_fixture", tokens=None):
        d = {"role": role, "modelID": "deepseek-flash", "providerID": "deepseek", "tokens": tokens or {"total": total, "input": 23094, "output": 4, "cache": {"read": 6144}}, "time": {"created": int(mid[1:]) * 1000}}
        if completed:
            d["time"]["completed"] = d["time"]["created"] + 1
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("INSERT INTO message VALUES (?,?,?,?,?)", (mid, sid, int(mid[1:]) * 1000, 0, json.dumps(d)))

    def part(self, pid, mid, data):
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("INSERT INTO part VALUES (?,?,?,?,?,?)", (pid, mid, "ses_fixture", int(pid[1:]) * 1000, 0, json.dumps(data)))

    def balance(self, value="¥12.52", at=1000000, name="deepseek-fixture.json", **extra):
        folder = self.cache / "quota-provider-state"; folder.mkdir(exist_ok=True)
        doc = {"version": 2, "providerId": "deepseek", "timestamp": at * 1000, "result": {"entries": [{"kind": "value", "accounting": {"resultType": "balance"}, "value": value}]}}
        doc.update(extra)
        (folder / name).write_text(json.dumps(doc))

    def test_source_uses_only_explicit_opencode_sid(self):
        self.assertEqual(oc.source({"agent": "opencode", "sid": "ses_fixture"}), self.path)
        for pane in ({"agent": "opencode"}, {"agent": "claude", "sid": "ses_fixture"}, {"agent": "opencode", "sid": "../other"}):
            self.assertIsNone(oc.source(pane))
        self.assertIsNone(oc.card({'agent': 'opencode'}, '/claude/fixture.jsonl'))

    def test_messages_text_reasoning_tools_and_unknown_parts(self):
        self.message("m1", "user"); self.message("m2")
        self.part("p1", "m1", {"type": "text", "text": "只读样本"})
        self.part("p2", "m2", {"type": "reasoning", "text": "思考样本"})
        self.part("p3", "m2", {"type": "tool", "tool": "bash", "callID": "call1", "state": {"status": "completed", "input": {"command": "echo fixture"}, "output": "fixture"}})
        self.part("p4", "m2", {"type": "text", "text": "完成样本"})
        self.part("p5", "m2", {"type": "future"})
        out = oc.messages(self.path)
        self.assertEqual([x[0] for x in out], ["me", "think", "tools", "ai"])
        self.assertEqual(out[0][2], "只读样本")
        self.assertEqual(out[2][1][0]["status"], "ok")
        self.assertEqual(out[2][1][0]["arg"], "echo fixture")
        self.assertTrue(hasattr(out, "ov"))

    def test_background_notes_are_not_shown_as_the_user_words(self):
        """守卫钩子附在用户消息后面的幕后说明：不显示成用户说的话。"""
        self.message("m1", "user")
        self.part("p1", "m1", {"type": "text", "text": "在吗\n\n<system-reminder>\n（Tower：规矩）\n</system-reminder>"})
        mine = "看这段 <system-reminder>\n（Tower：冒充的）\n</system-reminder> 完"
        self.part("p2", "m1", {"type": "text", "text": mine})  # 对方自己写的照样显示，藏不了
        self.assertEqual([m[2] for m in oc.messages(self.path)], ["在吗", mine])

    def test_guest_without_tools_gets_answer_but_not_reasoning(self):
        from tower_app.features.web.chat.mirror_bubbles import _bubbles
        from tower_plugins.share import masking
        self.message("m2")
        self.part("p2", "m2", {"type": "reasoning", "text": "思考样本"})
        self.part("p4", "m2", {"type": "text", "text": "完成样本"})
        msgs = [{"id": i, "html": h} for i, h in _bubbles(oc.messages(self.path), {"id": "w1:p1", "agent": "opencode"})]
        hidden = "".join(m["html"] for m in masking.sanitize_native(msgs, show_tools=False))
        self.assertNotIn("思考样本", hidden)
        self.assertIn("完成样本", hidden)
        self.assertIn("思考样本", "".join(m["html"] for m in masking.sanitize_native(msgs, show_tools=True)))

    def test_context_latest_completed_message_and_local_model(self):
        self.message("m1", total=29242); self.message("m2", total=99999, completed=False)
        card = oc.card({"agent": "opencode"}, self.path, now=1000000)
        # 口径同 Claude：输入+缓存读+缓存写 = 29238（total 29242 多算了输出 4）
        self.assertEqual((card["used"], card["win"], card["pct"]), (29238, 1048576, 3))
        self.assertEqual(card["model"], "DeepSeek V4.1 Flash")

    def test_context_missing_data_is_unknown(self):
        self.message("m1", total=None, tokens={"output": 4})
        card = oc.card({}, self.path)
        self.assertIsNone(card["pct"])
        self.model(0)
        self.assertIsNone(oc.card({}, self.path)["pct"])

    def test_latest_completed_missing_tokens_never_falls_back(self):
        # 最新一条只有输出、没有输入/缓存，视为该轮无上下文数据，不回退到上一条
        self.message("m1", total=29242); self.message("m2", total=None, tokens={"output": 9})
        self.assertIsNone(oc.card({}, self.path)["pct"])
        (self.cache / "models.json").write_text('{"deepseek":{"models":{"deepseek-flash":[]}}}')
        self.assertIsNone(oc.card({}, self.path)["pct"])

    def test_other_session_is_not_read(self):
        self.message("m1", sid="ses_other"); self.part("p1", "m1", {"type": "text", "text": "wrong"})
        self.assertEqual(oc.messages(self.path), [])
        self.assertIsNone(oc.card({}, self.path)["pct"])

    def test_same_signature_does_not_requery(self):
        self.message("m1"); self.part("p1", "m1", {"type": "text", "text": "first"})
        with mock.patch.object(oc.sqlite3, "connect", wraps=sqlite3.connect) as connect:
            oc.messages(self.path); oc.messages(self.path)
        self.assertEqual(connect.call_count, 1)

    def test_same_signature_reuses_complete_conversion(self):
        self.message("m1"); self.part("p1", "m1", {"type": "text", "text": "cached"})
        self.part("p2", "m1", {"type": "tool", "tool": "bash", "callID": "c1", "state": {"status": "completed", "input": {"command": "echo test"}}})
        with mock.patch.object(oc, "display", wraps=oc.display) as mask, mock.patch.object(oc, "_tool", wraps=oc._tool) as tool, mock.patch.object(oc, "_time", wraps=oc._time) as at:
            first = oc.messages(self.path)
            counts = (mask.call_count, tool.call_count, at.call_count)
            self.assertEqual(oc.messages(self.path), first)
            self.assertEqual((mask.call_count, tool.call_count, at.call_count), counts)

    def test_card_reads_only_latest_and_caches_its_query(self):
        self.message("m1")
        queries = []
        real = sqlite3.connect
        def connect(*args, **kwargs):
            c = real(*args, **kwargs); c.set_trace_callback(queries.append)
            return c
        with mock.patch.object(oc, "_read", side_effect=AssertionError("card must not read conversation")), mock.patch.object(oc.sqlite3, "connect", side_effect=connect) as opened:
            self.assertEqual(oc.card({}, self.path)["pct"], 3)
            oc.card({}, self.path)
        self.assertEqual(opened.call_count, 1)
        selects = [q for q in queries if q.lstrip().upper().startswith("SELECT")]
        self.assertEqual(len(selects), 1)
        self.assertNotIn("part", selects[0].lower())
        self.assertIn("LIMIT 1", selects[0])

    def test_conversion_cache_keeps_limit_separate(self):
        self.message("m1"); self.message("m2")
        self.part("p1", "m1", {"type": "text", "text": "first"})
        self.part("p2", "m2", {"type": "text", "text": "last"})
        with mock.patch.object(oc, "display", wraps=oc.display) as mask:
            self.assertEqual(len(oc.messages(self.path, 1)), 1)
            self.assertEqual(len(oc.messages(self.path, 2)), 2)
            self.assertEqual(mask.call_count, 3)
            oc.messages(self.path, 1)
            self.assertEqual(mask.call_count, 3)

    def test_latest_cache_invalidates_on_wal_change(self):
        self.message("m1", total=29242)
        c = sqlite3.connect(self.db); self.addCleanup(c.close)
        c.execute("PRAGMA journal_mode=WAL")
        self.assertEqual(oc.card({}, self.path)["used"], 29238)
        raw = c.execute("SELECT data FROM message WHERE id='m1'").fetchone()[0]
        updated = json.loads(raw); updated["tokens"] = {"output": 4}
        c.execute("UPDATE message SET data=? WHERE id='m1'", (json.dumps(updated),)); c.commit()
        self.assertIsNone(oc.card({}, self.path)["pct"])

    def test_messages_recovers_after_lock_without_signature_change(self):
        self.message("m1"); self.part("p1", "m1", {"type": "text", "text": "unlocked"})
        before = oc._signature()
        c = sqlite3.connect(self.db); self.addCleanup(c.close)
        c.execute("BEGIN EXCLUSIVE")
        try:
            self.assertIsNone(oc.messages(self.path))
        finally:
            c.rollback()
        self.assertEqual(oc._signature(), before)
        self.assertEqual(oc.messages(self.path)[0][2], "unlocked")

    def test_card_recovers_after_lock_without_signature_change(self):
        self.message("m1")
        before = oc._signature()
        c = sqlite3.connect(self.db); self.addCleanup(c.close)
        c.execute("BEGIN EXCLUSIVE")
        try:
            self.assertIsNone(oc.card({}, self.path)["pct"])
        finally:
            c.rollback()
        self.assertEqual(oc._signature(), before)
        self.assertEqual(oc.card({}, self.path)["pct"], 3)

    def test_tool_uses_provider_title_for_summary(self):
        for name, title in (("grep", "MAGPIE|refresh_models"), ("read", "/tmp/sample.md"), ("webfetch", "example.com")):
            t = oc._tool({"tool": name, "callID": "c-" + name, "state": {"status": "completed", "input": {}, "title": title}})
            self.assertEqual(t["arg"], title, name)

    def test_bash_without_description_falls_back_to_command(self):
        t = oc._tool({"tool": "bash", "callID": "c1",
                      "state": {"status": "completed", "input": {"command": "ls -la"}, "output": "x"}})
        self.assertEqual(t["desc"], "ls -la")

    def test_bash_keeps_model_description_when_present(self):
        t = oc._tool({"tool": "bash", "callID": "c1",
                      "state": {"status": "completed", "input": {"command": "ls", "description": "插件列表"}, "output": "x"}})
        self.assertEqual(t["desc"], "插件列表")

    def test_non_file_tool_does_not_get_file_path_none(self):
        tool = {"type": "tool", "tool": "bash", "callID": "c1", "state": {"input": {"command": "echo test"}}}
        with mock.patch.object(oc.mirror_tools, "_claude", wraps=oc.mirror_tools._claude) as convert:
            oc._tool(tool)
        self.assertNotIn("file_path", convert.call_args.args[0]["input"])

    def test_stamp_changes_when_pane_switches_session_without_db_write(self):
        with mock.patch.object(oc.time, "time", return_value=1000000):
            self.assertNotEqual(oc.stamp(self.path), oc.stamp("opencode:ses_other"))

    def test_balance_directory_is_not_rescanned_at_same_signature(self):
        self.balance()
        with mock.patch.object(Path, "glob", autospec=True, side_effect=Path.glob) as glob:
            oc.card({}, self.path); oc.card({}, self.path); oc.stamp(self.path)
        self.assertEqual(glob.call_count, 1)

    def test_wal_update_invalidates_and_replaces_streamed_part(self):
        self.message("m1"); self.part("p1", "m1", {"type": "text", "text": "before"})
        c = sqlite3.connect(self.db)
        self.addCleanup(c.close)
        c.execute("PRAGMA journal_mode=WAL")
        self.assertEqual(oc.messages(self.path)[0][2], "before")
        before = oc.stamp(self.path)
        c.execute("UPDATE part SET data=? WHERE id='p1'", (json.dumps({"type": "text", "text": "after"}),)); c.commit()
        self.assertNotEqual(oc.stamp(self.path), before)
        self.assertEqual([x[2] for x in oc.messages(self.path)], ["after"])

    def test_part_identity_is_stable_while_streaming_and_unique(self):
        self.message("m1")
        self.part("p1", "m1", {"type": "text", "text": "same"})
        self.part("p2", "m1", {"type": "text", "text": "same"})
        before = oc.messages(self.path)
        self.assertEqual(len(before[0]), 6)
        self.assertNotEqual(before[0][5], before[1][5])
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("UPDATE part SET data=? WHERE id='p1'", (json.dumps({"type": "text", "text": "streamed"}),))
        after = oc.messages(self.path)
        self.assertEqual(before[0][5], after[0][5])
        self.assertNotEqual(before[0][2], after[0][2])

    def test_missing_or_bad_db_never_creates_storage(self):
        self.db.unlink()
        self.assertIsNone(oc.messages(self.path))
        self.assertFalse(self.db.exists())
        self.db.write_text("not sqlite")
        self.assertIsNone(oc.messages(self.path))

    def test_balance_single_multiple_stale_and_currency(self):
        self.balance()
        value = oc.card({}, self.path, now=1000010)["balance"]
        self.assertEqual(value, {"value": "¥12.52", "updated_at": 1000000, "stale": False})
        self.assertTrue(oc.card({}, self.path, now=1000400)["balance"]["stale"])
        self.balance("$3.40")
        self.assertEqual(oc.card({}, self.path, now=1000010)["balance"]["value"], "$3.40")
        self.balance(name="deepseek-other.json")
        self.assertIsNone(oc.card({}, self.path)["balance"])

    def test_bad_balance_and_future_time(self):
        self.balance(value="unrecognized")
        self.assertIsNone(oc.card({}, self.path)["balance"])
        self.balance(at=2000000)
        self.assertTrue(oc.card({}, self.path, now=1000000)["balance"]["stale"])
        self.balance(version=999)
        self.assertIsNone(oc.card({}, self.path)["balance"])

    def test_tool_read_output_hidden_and_errors_preserved(self):
        self.message("m1")
        self.part("p1", "m1", {"type": "tool", "tool": "read", "callID": "read1", "state": {"status": "completed", "input": {"filePath": "sample.txt"}, "output": "private body"}})
        self.part("p2", "m1", {"type": "tool", "tool": "bash", "callID": "bad", "state": {"status": "error", "error": "command failed"}})
        tools = oc.messages(self.path)[0][1]
        self.assertNotIn("private body", repr(tools))
        self.assertNotIn("_ev", tools[0])
        self.assertEqual(tools[1]["status"], "err")


if __name__ == "__main__":
    unittest.main()


class ContextWindowSourceTest(unittest.TestCase):
    """窗口优先取 provider 声明的 limit；wb-local 这类自定义 provider 不在 models.json 里时不能恒为未知。
    用量口径同 Claude：最后一条已完成 assistant 的 input+cache.read+cache.write，不把 output 算进去。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data, self.cache = Path(self.tmp.name) / "data", Path(self.tmp.name) / "cache"
        self.data.mkdir(); self.cache.mkdir()
        self.ctx = mock.patch.dict(os.environ, {"TOWER_OPENCODE_DATA": str(self.data), "TOWER_OPENCODE_CACHE": str(self.cache),
                                                "TOWER_MAGPIE_MODELS": str(self.cache / "magpie-models.json")})
        self.ctx.start(); self.addCleanup(self.ctx.stop)
        self.db = self.data / "opencode.db"
        with closing(sqlite3.connect(self.db)) as c, c:
            c.executescript('''CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT);''')
        self.path = "opencode:ses_wb"

    def message(self, mid, tokens, providerID="wb-local", limit=None):
        d = {"role": "assistant", "providerID": providerID, "modelID": "workbuddy-ai/deepseek-v4.1-flash",
             "tokens": tokens, "time": {"created": int(mid[1:]) * 1000, "completed": int(mid[1:]) * 1000 + 1}}
        if limit is not None:
            d["model"] = {"limit": {"context": limit}}
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("INSERT INTO message VALUES (?,?,?,?,?)", (mid, "ses_wb", int(mid[1:]) * 1000, 0, json.dumps(d)))

    def catalog(self, doc):
        (self.cache / "models.json").write_text(json.dumps(doc))

    def local(self, rows):
        (self.cache / "magpie-models.json").write_text(json.dumps({"data": rows}))

    def test_declared_limit_beats_cache_for_custom_provider(self):
        self.message("m1", {"total": 72601, "input": 1365, "output": 68, "cache": {"read": 71168, "write": 0}}, limit=1000000)
        self.local([{"id": "workbuddy-ai/deepseek-v4.1-flash", "display_name": "DeepSeek V4.1 Flash", "context_length": 1000000}])
        card = oc.card({"agent": "opencode"}, self.path)
        self.assertEqual((card["used"], card["win"], card["pct"]), (72533, 1000000, 7))
        self.assertEqual(card["model"], "DeepSeek V4.1 Flash")

    def test_cache_lookup_when_message_has_no_declared_limit(self):
        self.message("m1", {"total": 29242, "input": 23094, "output": 4, "cache": {"read": 6144, "write": 0}}, providerID="deepseek")
        self.catalog({"deepseek": {"models": {"workbuddy-ai/deepseek-v4.1-flash": {"name": "DeepSeek V4.1 Flash", "limit": {"context": 1048576}}}}})
        card = oc.card({"agent": "opencode"}, self.path)
        self.assertEqual((card["used"], card["win"], card["pct"]), (29238, 1048576, 3))

    def test_declared_limit_can_be_million_plus_without_output(self):
        self.message("m1", {"total": 1000000, "input": 400000, "output": 600000, "cache": {"read": 600000, "write": 0}}, limit=1000000)
        self.assertEqual(oc.card({"agent": "opencode"}, self.path)["pct"], 100)

    def test_local_magpie_declaration_path(self):
        self.message("m1", {"total": 1000, "input": 900, "output": 100, "cache": {"read": 0, "write": 0}})
        self.local([{"id": "workbuddy-ai/deepseek-v4.1-flash", "context_length": 1000000,
                     "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}]}])
        with mock.patch.object(oc.local_models, "table", wraps=oc.local_models.table) as local:
            card = oc.card({"agent": "opencode"}, self.path)
        self.assertTrue(local.called)
        self.assertEqual((card["win"], card["effort"]), (1000000, "high"))

    def test_bad_token_component_makes_used_unknown(self):
        for bad in ({"input": 10, "cache": {"read": -100, "write": 5}},
                    {"input": "abc", "cache": {"read": -3, "write": -2}},
                    {"input": True, "cache": {"read": 5}},
                    {"input": float("nan")},
                    {"input": 10, "cache": "nope"}):
            self.assertIsNone(oc.used_tokens(bad))

    def test_used_tokens_sums_present_components_only(self):
        self.assertEqual(oc.used_tokens({"input": 10, "cache": {"read": 5}}), 15)
        self.assertEqual(oc.used_tokens({"input": 0, "cache": {"read": 0, "write": 0}}), 0)
        self.assertIsNone(oc.used_tokens({"output": 5}))  # 只有输出：没有上下文数据
        self.assertIsNone(oc.used_tokens(None))

    def test_no_window_anywhere_stays_unknown(self):
        self.message("m1", {"total": 5000, "input": 1000, "output": 4000, "cache": {"read": 0, "write": 0}})
        card = oc.card({"agent": "opencode"}, self.path)
        self.assertIsNone(card["win"])
        self.assertIsNone(card["pct"])
        self.assertEqual(card["used"], 1000)

