"""真实 MCP stdio/SDK 契约，发现与数据库均 TEMP；不登记任何生产父子关系。"""
import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from contextlib import AsyncExitStack
from pathlib import Path

SDK = importlib.util.find_spec("mcp") is not None

SID = '01a1ae7a-8ab9-7073-a0d0-bba0b9203701'
ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(SDK, "可选MCP SDK未安装")
class PaneMCPTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_tools_pending_parent_contract_and_permissions(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        with tempfile.TemporaryDirectory(prefix='pane-mcp-') as tmp:
            params = StdioServerParameters(command=sys.executable,
                args=['-m','tests.agent_pane_mcp_fixture','--session',SID,'--db',tmp+'/messages.sqlite3'],
                cwd=str(ROOT),env={**os.environ,'TOWER_AGENT_MESSAGES_DB':tmp+'/messages.sqlite3'})
            async with AsyncExitStack() as stack:
                read,write = await stack.enter_async_context(stdio_client(params))
                client = await stack.enter_async_context(ClientSession(read,write))
                await asyncio.wait_for(client.initialize(),15)
                tools = {t.name:t for t in (await client.list_tools()).tools}
                for name in ('list_panes','set_pane_parent','get_pane_parent','clear_pane_parent'):
                    self.assertIn(name,tools)
                    self.assertNotIn('sender',tools[name].inputSchema.get('properties',{}))
                panes = await client.call_tool('list_panes',{})
                self.assertFalse(panes.isError)
                self.assertIn('fixture-pending',str(panes.content))
                bad = await client.call_tool('set_pane_parent',{'child_pane':'fixture-pending','parent':'fixture-other'})
                self.assertTrue(bad.isError)
                missing = await client.call_tool('set_pane_parent',{'child_pane':'unknown'})
                self.assertTrue(missing.isError)
                ok = await client.call_tool('set_pane_parent',{'child_pane':'fixture-pending'})
                self.assertFalse(ok.isError,str(ok.content))
                self.assertIn(SID,str(ok.content))
                got = await client.call_tool('get_pane_parent',{'child_pane':'fixture-pending'})
                self.assertFalse(got.isError)
                cleared = await client.call_tool('clear_pane_parent',{'child_pane':'fixture-pending'})
                self.assertFalse(cleared.isError)
