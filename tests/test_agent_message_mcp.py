"""MCP 工具与两个 stdio 子进程往返；Herdr 适配器隔离，不代表真实宿主唤醒。"""
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path


SDK = importlib.util.find_spec("mcp") is not None
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(SDK, "可选 MCP SDK 未安装")
class TestMessageMCP(unittest.IsolatedAsyncioTestCase):
    async def test_tools_do_not_accept_sender_or_runtime(self):
        from tower_app.agent_message_mcp import create_server
        from tower_plugins.messages.service import MessageService
        from tower_plugins.messages.store import Store
        from tests.agent_message_fakes import FakeTransport
        with tempfile.TemporaryDirectory() as tmp:
            service = MessageService("s-opencode", Store(Path(tmp) / "messages.sqlite3"), FakeTransport())
            server = create_server(service)
            tools = {t.name: t for t in await server.list_tools()}
            self.assertEqual(set(tools), {"list_agents", "register_agent", "send_message", "reply_message",
                                          "get_inbox", "acknowledge_message", "get_message_status", "resolve_delivery",
                                          "set_parent", "clear_parent", "get_parent", "list_panes",
                                          "set_pane_parent", "get_pane_parent", "clear_pane_parent", "browser_control"})
            for tool in tools.values():
                self.assertNotIn("sender", tool.inputSchema.get("properties", {}))
                self.assertNotIn("runtime", tool.inputSchema.get("properties", {}))
            from mcp.server.fastmcp.exceptions import ToolError
            with self.assertRaises(ToolError):
                await server.call_tool("send_message", {"to": "missing", "text": "hi", "idempotency_key": "bad"})

    async def test_common_tools_declare_always_load(self):
        """4 个常用工具带 anthropic/alwaysLoad 常驻加载，其余工具不带（仍走按需加载）。"""
        from tower_app.agent_message_mcp import create_server
        from tower_plugins.messages.service import MessageService
        from tower_plugins.messages.store import Store
        from tests.agent_message_fakes import FakeTransport
        always = {"send_message", "set_pane_parent", "acknowledge_message", "list_agents"}
        with tempfile.TemporaryDirectory() as tmp:
            service = MessageService("s-opencode", Store(Path(tmp) / "messages.sqlite3"), FakeTransport())
            server = create_server(service)
            tools = {t.name: t for t in await server.list_tools()}
            for name, tool in tools.items():
                meta = tool.model_dump(by_alias=True, exclude_none=True).get("_meta")
                with self.subTest(tool=name):
                    if name in always:
                        self.assertEqual(meta, {"anthropic/alwaysLoad": True})
                    else:
                        self.assertNotIn("anthropic/alwaysLoad", meta or {})

    async def test_list_agents_include_offline_flag(self):
        """MCP 工具透传 include_offline：默认只列在线，传 true 连离线登记一起列。"""
        from tower_app.agent_message_mcp import create_server
        from tower_plugins.messages.service import MessageService
        from tower_plugins.messages.store import Store
        from tests.agent_message_fakes import FakeTransport
        with tempfile.TemporaryDirectory() as tmp:
            transport = FakeTransport()
            service = MessageService("s-opencode", Store(Path(tmp) / "messages.sqlite3"), transport)
            server = create_server(service)
            await server.call_tool("list_agents", {})
            transport.snapshot = lambda: [r for r in FakeTransport().snapshot()
                                          if r["session_id"] == "s-opencode"]
            tools = {t.name: t for t in await server.list_tools()}
            self.assertIn("include_offline", tools["list_agents"].inputSchema.get("properties", {}))
            await server.call_tool("list_agents", {"include_offline": True})
            self.assertEqual([a["session_id"] for a in service.list_agents()], ["s-opencode"])
            self.assertEqual(len(service.list_agents(include_offline=True)), 4)

    async def _peer(self, stack, sid, env):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        params = StdioServerParameters(command=sys.executable,
            args=["-m", "tests.agent_message_fakes", "--session", sid], cwd=str(ROOT), env=env)
        read, write = await stack.enter_async_context(stdio_client(params))
        session = await stack.enter_async_context(ClientSession(read, write))
        await asyncio.wait_for(session.initialize(), 15)
        return session

    async def _call(self, session, name, arguments):
        result = await asyncio.wait_for(session.call_tool(name, arguments), 15)
        self.assertFalse(result.isError, str(result.content))
        if result.structuredContent is not None:
            data = result.structuredContent
            return data.get("result", data)
        return json.loads(result.content[0].text)

    async def _roundtrip(self, oc, codex):
        await self._call(oc, "register_agent", {"name": "oc-test"})
        await self._call(codex, "register_agent", {"name": "codex-test"})
        first = await self._call(oc, "send_message", {
            "to": "codex-test", "text": "OC nonce-1", "idempotency_key": "oc-1"})
        inbox = await self._call(codex, "get_inbox", {"include_delivered": True})
        self.assertEqual((inbox[0]["id"], inbox[0]["text"]), (first["id"], "OC nonce-1"))
        status = await self._call(oc, "get_message_status", {"message_id": first["id"]})
        self.assertTrue(status["read_at"])
        self.assertFalse(status["ack_at"])
        await self._call(codex, "acknowledge_message", {"message_id": first["id"]})
        reply = await self._call(codex, "reply_message", {
            "message_id": first["id"], "text": "ACK nonce-1", "idempotency_key": "reply-1"})
        self.assertEqual(reply["thread_id"], first["thread_id"])
        received = await self._call(oc, "get_inbox", {"include_delivered": True})
        self.assertEqual(received[0]["text"], "ACK nonce-1")
        reverse = await self._call(codex, "send_message", {
            "to": "oc-test", "text": "Codex nonce-2", "idempotency_key": "cx-2"})
        await self._call(oc, "reply_message", {
            "message_id": reverse["id"], "text": "ACK nonce-2", "idempotency_key": "reply-2"})
        duplicate = await self._call(codex, "send_message", {
            "to": "oc-test", "text": "Codex nonce-2", "idempotency_key": "cx-2"})
        self.assertEqual(duplicate["id"], reverse["id"])
        return first["id"]

    async def test_two_stdio_processes_opencode_codex_roundtrip(self):
        # MCP 默认也直发；这里验旧状态机字段，按 TOWER_MSG_LEGACY=1 走旧路径
        os.environ["TOWER_MSG_LEGACY"] = "1"
        self.addCleanup(os.environ.pop, "TOWER_MSG_LEGACY", None)
        from contextlib import AsyncExitStack
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "TOWER_AGENT_MESSAGES_DB": str(Path(tmp) / "messages.sqlite3"),
                   "PYTHONPATH": str(ROOT)}
            async with AsyncExitStack() as stack:
                oc = await self._peer(stack, "s-opencode", env)
                codex = await self._peer(stack, "s-codex", env)
                claude = await self._peer(stack, "s-claude", env)
                await self._peer(stack, "s-claude-two", env)
                message_id = await self._roundtrip(oc, codex)
                blocked = await claude.call_tool("send_message", {
                    "to": "Claude two", "text": "use native", "idempotency_key": "claude-native"})
                self.assertTrue(blocked.isError)
            # Restart a fresh server process: aliases, identity and receipts survive.
            async with AsyncExitStack() as stack:
                restarted = await self._peer(stack, "s-codex", env)
                status = await self._call(restarted, "get_message_status", {"message_id": message_id})
                self.assertTrue(status["ack_at"])
                self.assertTrue(status["read_at"])
                history = await self._call(restarted, "get_inbox", {"unread_only": False})
                self.assertTrue(any(row["id"] == message_id for row in history))
