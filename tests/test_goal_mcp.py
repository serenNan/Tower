"""goal MCP：七个工具走真 MCP 调用（不出进程）；存储规则见 test_goal_store。"""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_plugins.task_list import goal_mcp
from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService


class GoalToolTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"TOWER_GOALS_DIR": os.path.join(self.tmp.name, "g"),
                                      "TOWER_TASKS_FILE": os.path.join(self.tmp.name, "none.json")})
        env.start()
        self.addCleanup(env.stop)
        self.key = "sessA"

    async def asyncSetUp(self):
        asyncio.get_running_loop().slow_callback_duration = 30  # 首次导入 MCP SDK 慢，别让 asyncio 调试日志刷屏

    async def call(self, name, args=None, key="sessA", assignee_resolve=None):
        out = await goal_mcp.create_server(lambda: key, assignee_resolve).call_tool(name, args or {})
        content = out[0] if isinstance(out, tuple) else out
        text = content[0].text
        return text

    async def read(self, key="sessA"):
        return json.loads(await self.call("task_read", key=key))

    async def test_full_flow_and_return_style(self):
        self.assertEqual(await self.call("task_set_main", {"text": "把番茄钟做到日常可用"}), "ok 0/0")
        self.assertEqual(await self.call("task_add", {"title": "钟表完善"}), "ok 0/1")
        self.assertEqual(await self.call("task_add", {"title": "计时设置"}), "ok 0/2")
        self.assertEqual(await self.call("task_doing", {"index": 2}), "ok 0/2")
        self.assertTrue((await self.read())["goals"][1]["doing"])
        self.assertEqual(await self.call("task_done", {"index": 1}), "ok 1/2")
        self.assertEqual(await self.call("task_undo", {"index": 1}), "ok 0/2")
        self.assertEqual(await self.call("task_remove", {"index": 2}), "ok 0/1")
        got = await self.read()
        self.assertEqual(got["main"], "把番茄钟做到日常可用")
        self.assertNotIn("status", got)
        self.assertEqual([g["title"] for g in got["goals"]], ["钟表完善"])
        self.assertIn("updated", got)

    async def test_waiting_tool(self):
        await self.call("task_add", {"title": "A"})
        await self.call("task_doing", {"index": 1})
        self.assertEqual(await self.call("task_waiting", {"index": 1, "note": "等客户"}), "ok 0/1")
        g = (await self.read())["goals"][0]
        self.assertEqual((g["waiting"], g["wait_note"], g["doing"]), (True, "等客户", False))
        await self.call("task_waiting", {"index": 1})
        self.assertEqual((await self.read())["goals"][0]["wait_note"], "")
        with self.assertRaises(Exception):
            await self.call("task_waiting", {"index": 9})

    async def test_waiting_tool_says_who(self):
        await self.call("task_add", {"title": "A"})
        await self.call("task_waiting", {"index": 1, "note": "看效果图", "who": "user"})
        self.assertEqual((await self.read())["goals"][0]["wait_who"], "user")
        with self.assertRaises(Exception) as caught:
            await self.call("task_waiting", {"index": 1, "who": "客户"})
        self.assertIn("who", str(caught.exception))
        tool = next(t for t in await goal_mcp.create_server(lambda: "sessA").list_tools() if t.name == "task_waiting")
        for text in (goal_mcp.INSTRUCTIONS, tool.description):
            for word in ("who", "user", "other", "等你操作", "等别人"):
                self.assertIn(word, text)

    async def test_errors_are_explicit(self):
        await self.call("task_add", {"title": "A"})
        for name, args, hint in (("task_done", {"index": 5}, "越界"), ("task_doing", {"index": 9}, "越界"), ("task_undo", {"index": 0}, "越界"),
                                 ("task_remove", {"index": 3}, "越界"), ("task_add", {"title": "A"}, "同名")):
            with self.subTest(name=name), self.assertRaises(Exception) as caught:
                await self.call(name, args)
            self.assertIn(hint, str(caught.exception))

    async def test_missing_key_says_so(self):
        with self.assertRaises(Exception) as caught:
            await goal_mcp.create_server(lambda: None).call_tool("task_read", {})
        self.assertIn("拿不到", str(caught.exception))

    async def test_keys_do_not_share(self):
        await self.call("task_add", {"title": "A"}, key="k1")
        self.assertEqual((await self.read("k2"))["goals"], [])

    def assignee_fixture(self):
        parent = {"pane": "w1:p1", "name": "parent", "runtime": "codex", "session_id": "sessA",
                  "terminal_id": "t1", "workspace_id": "w", "tab_id": "t"}
        child = {"pane": "w1:p2", "name": "te-card-pi", "runtime": "codex", "session_id": "s2",
                 "terminal_id": "t2", "workspace_id": "w", "tab_id": "t"}
        anchor = json.dumps({"pane": "w1:p2", "terminal_id": "t2", "runtime": "codex",
                             "workspace_id": "w", "tab_id": "t", "session_id": "s2"})
        parent_anchor = json.dumps({"pane": "w1:p1", "terminal_id": "t1", "runtime": "codex",
                                    "workspace_id": "w", "tab_id": "t", "session_id": "sessA"})
        rows = [{"child_pane": "w1:p2", "parent_session": "sessA", "invalid_reason": "",
                 "child_anchor": anchor, "parent_anchor": parent_anchor}]

        class FakeStore:
            def pane_parents(self):
                return rows

        class FakeTransport:
            def __init__(self):
                self.rows = [parent, child]

            def snapshot(self):
                return self.rows

        transport = FakeTransport()
        return rows, transport, goal_mcp._assignee_resolver(FakeStore(), transport, "sessA")

    async def test_task_add_and_assignee_link_update_clear_with_snapshot(self):
        rows, transport, resolver = self.assignee_fixture()
        self.assertEqual(await self.call("task_add", {"title": "A"}, assignee_resolve=resolver), "ok 0/1")
        self.assertIsNone((await self.read())["goals"][0]["assignee"])
        self.assertEqual(await self.call("task_add", {"title": "B", "assignee": "w1:p2"},
                                         assignee_resolve=resolver), "ok 0/2")
        self.assertEqual((await self.read())["goals"][1]["assignee"],
                         {"pane": "w1:p2", "name": "te-card-pi", "kind": "codex"})
        self.assertEqual(await self.call("task_assignee", {"index": 1, "assignee": " w1:p2 "},
                                         assignee_resolve=resolver), "ok 0/2")
        self.assertEqual((await self.read())["goals"][0]["assignee"]["name"], "te-card-pi")
        # 改派
        parent = transport.rows[0]
        child3 = {"pane": "w1:p3", "name": "te-claude", "runtime": "claude", "session_id": "s3",
                  "terminal_id": "t3", "workspace_id": "w", "tab_id": "t"}
        rows.append({"child_pane": "w1:p3", "parent_session": "sessA", "invalid_reason": "",
                     "child_anchor": json.dumps({"pane": "w1:p3", "terminal_id": "t3", "runtime": "claude",
                                                 "workspace_id": "w", "tab_id": "t", "session_id": "s3"}),
                     "parent_anchor": json.dumps({"pane": "w1:p1", "terminal_id": "t1", "runtime": "codex",
                                                  "workspace_id": "w", "tab_id": "t", "session_id": "sessA"})})
        transport.rows.append(child3)
        await self.call("task_assignee", {"index": 1, "assignee": "w1:p3"}, assignee_resolve=resolver)
        self.assertEqual((await self.read())["goals"][0]["assignee"],
                         {"pane": "w1:p3", "name": "te-claude", "kind": "claude"})
        # 子会话关闭后快照保留
        transport.rows = []
        self.assertEqual((await self.read())["goals"][0]["assignee"]["name"], "te-claude")
        # 清空
        await self.call("task_assignee", {"index": 1, "assignee": ""}, assignee_resolve=resolver)
        self.assertIsNone((await self.read())["goals"][0]["assignee"])
        self.assertEqual((await self.read())["goals"][0]["title"], "A")

    async def test_assignee_rejects_unrelated_or_gone_pane(self):
        rows, transport, resolver = self.assignee_fixture()
        await self.call("task_add", {"title": "A"}, assignee_resolve=resolver)
        for pane in ("w1:p9", "w1:p1", "sessA", "other"):
            with self.subTest(pane=pane):
                with self.assertRaises(Exception) as caught:
                    await self.call("task_assignee", {"index": 1, "assignee": pane}, assignee_resolve=resolver)
                self.assertIn("子会话", str(caught.exception))
        rows[0]["invalid_reason"] = "登记的一端已退出"
        with self.assertRaises(Exception):
            await self.call("task_assignee", {"index": 1, "assignee": "w1:p2"}, assignee_resolve=resolver)
        rows[0]["invalid_reason"] = ""
        # 官方 invalid_reason 核双端：子锚点变化、父锚点变化、父端退出都拒
        transport.rows[1]["terminal_id"] = "other"
        with self.assertRaises(Exception):
            await self.call("task_assignee", {"index": 1, "assignee": "w1:p2"}, assignee_resolve=resolver)
        transport.rows[1]["terminal_id"] = "t2"
        transport.rows[0]["terminal_id"] = "old"
        with self.assertRaises(Exception):
            await self.call("task_assignee", {"index": 1, "assignee": "w1:p2"}, assignee_resolve=resolver)
        transport.rows[0]["terminal_id"] = "t1"
        transport.rows = transport.rows[1:]
        with self.assertRaises(Exception):
            await self.call("task_assignee", {"index": 1, "assignee": "w1:p2"}, assignee_resolve=resolver)
        transport.rows = []
        with self.assertRaises(Exception):
            await self.call("task_assignee", {"index": 1, "assignee": "w1:p2"}, assignee_resolve=resolver)
        self.assertIsNone((await self.read())["goals"][0]["assignee"])
        with self.assertRaises(Exception) as caught:
            await self.call("task_add", {"title": "B", "assignee": "w1:p9"}, assignee_resolve=resolver)
        self.assertIn("子会话", str(caught.exception))
        self.assertEqual(len((await self.read())["goals"]), 1)

    async def test_assignee_rejects_ambiguous_pane_and_parent_sid(self):
        rows, transport, resolver = self.assignee_fixture()
        await self.call("task_add", {"title": "A"}, assignee_resolve=resolver)
        child = transport.rows[1]
        for bad_rows in ([transport.rows[0], child, dict(child, session_id="s-dup")],
                         [dict(transport.rows[0], session_id="other"), transport.rows[0], child]):
            with self.subTest(bad_rows=len(bad_rows)):
                transport.rows = bad_rows
                with self.assertRaises(Exception):
                    await self.call("task_assignee", {"index": 1, "assignee": "w1:p2"}, assignee_resolve=resolver)
        self.assertIsNone((await self.read())["goals"][0]["assignee"])

    async def test_task_assignee_out_of_range_and_bad_live_runtime(self):
        rows, transport, resolver = self.assignee_fixture()
        await self.call("task_add", {"title": "A"}, assignee_resolve=resolver)
        with self.assertRaises(Exception) as caught:
            await self.call("task_assignee", {"index": 2, "assignee": "w1:p2"}, assignee_resolve=resolver)
        self.assertIn("越界", str(caught.exception))
        transport.rows[1]["runtime"] = "shell"
        with self.assertRaises(Exception):
            await self.call("task_assignee", {"index": 1, "assignee": "w1:p2"}, assignee_resolve=resolver)
        self.assertIsNone((await self.read())["goals"][0]["assignee"])

    async def test_empty_assignee_never_probes_host_or_resolver(self):
        calls = []

        def resolver(key, value):
            calls.append(value)
            raise AssertionError("未分配/清除不应解析")

        env = patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HERDR_PANE_ID", None)
        with patch.object(goal_mcp, "host_pane_id", side_effect=AssertionError("不应探测宿主")):
            server = goal_mcp.create_server(lambda: self.key, resolver)
            out = await server.call_tool("task_add", {"title": "A"})
            self.assertEqual(out[0].text, "ok 0/1")
            out = await server.call_tool("task_assignee", {"index": 1, "assignee": ""})
            self.assertEqual(out[0].text, "ok 0/1")
        self.assertEqual(calls, [])

    def test_instructions_and_always_load(self):
        for word in ("task_set_main", "task_add", "task_doing", "task_done", "task_waiting", "todo_write"):
            self.assertIn(word, goal_mcp.INSTRUCTIONS)
        tools = {t.name: t for t in asyncio.run(goal_mcp.create_server(lambda: "k").list_tools())}
        self.assertEqual(set(tools), {"task_read", "task_add", "task_done", "task_undo", "task_remove", "task_doing",
                                      "task_set_main", "task_waiting", "task_assignee"})
        self.assertIn("assignee", tools["task_add"].inputSchema["properties"])
        self.assertNotIn("assignee", tools["task_add"].inputSchema.get("required", []))
        self.assertEqual(set(tools["task_assignee"].inputSchema["required"]), {"index", "assignee"})
        self.assertTrue(all((t.meta or {}).get("anthropic/alwaysLoad") for t in tools.values()))


class StandaloneEntryTest(unittest.IsolatedAsyncioTestCase):
    async def test_main_actual_tools_use_explicit_session_and_snapshot(self):
        from tests.test_agent_messages_parent import FakeTransport
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "m.sqlite3"
        rows = [
            {"pane": "w1:p1", "name": "parent", "runtime": "codex", "session_id": "sessA",
             "terminal_id": "t1", "workspace_id": "w", "tab_id": "t", "status": "idle"},
            {"pane": "w1:p2", "name": "te-card-pi", "runtime": "codex", "session_id": "s2",
             "terminal_id": "t2", "workspace_id": "w", "tab_id": "t", "status": "idle"},
        ]
        transport = FakeTransport(rows)
        service = MessageService("sessA", Store(db), transport)
        service.set_pane_parent("w1:p2")
        env = patch.dict(os.environ, {"TOWER_GOALS_DIR": str(Path(tmp.name) / "g"),
                                      "TOWER_TASKS_FILE": str(Path(tmp.name) / "none.json"),
                                      "TOWER_AGENT_MESSAGES_DB": str(db), "HERDR_PANE_ID": "w1:p1"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TOWER_AGENT_SESSION", None)
        captured = {}

        def fake_run(self, *args, **kwargs):
            captured["server"] = self

        with patch("tower_app.mcp_stdio.StdioMCP.run", fake_run):
            with patch("tower_plugins.messages.transport.Transport", lambda: transport):
                self.assertEqual(goal_mcp.main(["--session", "sessA"]), 0)
        server = captured["server"]
        out = await server.call_tool("task_add", {"title": "A"})
        self.assertEqual(out[0].text, "ok 0/1")
        out = await server.call_tool("task_add", {"title": "B", "assignee": "w1:p2"})
        self.assertEqual(out[0].text, "ok 0/2")
        out = await server.call_tool("task_read", {})
        goals = json.loads(out[0].text)["goals"]
        self.assertEqual(goals[1]["assignee"], {"pane": "w1:p2", "name": "te-card-pi", "kind": "codex"})
        out = await server.call_tool("task_assignee", {"index": 1, "assignee": ""})
        self.assertEqual(out[0].text, "ok 0/2")
        out = await server.call_tool("task_read", {})
        self.assertIsNone(json.loads(out[0].text)["goals"][0]["assignee"])
