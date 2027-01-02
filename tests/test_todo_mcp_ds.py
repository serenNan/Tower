"""todo MCP 的 ds 互斥：ds 模式 todo_write 不落盘且不报错；新字段读写兼容；instructions 随模式切换。"""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_plugins.live_progress import todo_mcp  # noqa: E402

ITEM = [{"content": "做 A", "status": "pending"}]


class TestDsMode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        env = {"TOWER_TODOS_DIR": self.tmp, "TOWER_LOCAL_ENV": os.path.join(self.tmp, "tower.env")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for k in ("TOWER_TODO_WRITER", "TOWER_TODO_DS_SESSIONS"):
            os.environ.pop(k, None)

    def call(self, resolve, name, args):
        return asyncio.run(todo_mcp.create_server(resolve).call_tool(name, args))

    def text(self, res):
        out = res[0] if isinstance(res, tuple) else res
        return out[0].text if isinstance(out, list) else str(out)

    def test_ds_mode_write_is_noop_and_ok(self):
        with mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": "ds"}):
            msg = self.text(self.call(lambda: "sid1", "todo_write", {"todos": ITEM}))
        self.assertTrue(msg.startswith("ok"))
        self.assertIn("后台", msg)
        self.assertFalse(Path(self.tmp, "sid1.json").exists())

    def test_ds_mode_bad_payload_still_does_not_error(self):
        with mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": "ds"}):
            msg = self.text(self.call(lambda: "sid1", "todo_write", {"todos": [{"content": "", "status": "x"}]}))
        self.assertTrue(msg.startswith("ok"))

    def test_self_mode_writes_as_before_and_marks_writer(self):
        msg = self.text(self.call(lambda: "sid1", "todo_write", {"todos": ITEM}))
        self.assertEqual(msg, "ok 0/1")
        data = json.loads(Path(self.tmp, "sid1.json").read_text(encoding="utf-8"))
        self.assertEqual(data["writer"], "self")

    def test_self_write_drops_stale_ds_fields(self):
        todo_mcp.save("sid1", [], extra={"status": "旧现状", "next": "旧", "writer": "ds", "cursor": "t9", "keep": 1})
        todo_mcp.save("sid1", [], extra=None)
        data = json.loads(Path(self.tmp, "sid1.json").read_text(encoding="utf-8"))
        self.assertEqual(data["writer"], "self")
        for k in ("status", "next", "cursor"):
            self.assertNotIn(k, data)

    def test_extra_fields_round_trip_and_old_file_reads(self):
        todo_mcp.save("sid1", [{"content": "A", "status": "pending", "activeForm": None, "owner": None}],
                      extra={"status": "现状", "next": "下一步", "writer": "ds", "cursor": "t1"})
        got = todo_mcp.load("sid1")
        self.assertEqual((got["status"], got["next"], got["writer"], got["cursor"]), ("现状", "下一步", "ds", "t1"))
        Path(self.tmp, "old.json").write_text(json.dumps({"session": "old", "updated": 1, "todos": []}), encoding="utf-8")
        self.assertEqual(todo_mcp.load("old")["todos"], [])
        res = self.text(self.call(lambda: "old", "todo_read", {}))
        self.assertIn('"todos"', res)

    def test_instructions_follow_mode(self):
        self.assertIn("todo_write 列清单", todo_mcp.instructions_for("sid1"))
        with mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": "ds"}):
            text = todo_mcp.instructions_for("sid1")
        self.assertIn("后台维护", text)
        self.assertNotIn("列清单", text)
        self.assertEqual(todo_mcp.instructions_for(None), todo_mcp.INSTRUCTIONS)


if __name__ == "__main__":
    unittest.main()
