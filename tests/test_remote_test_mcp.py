"""公共 MCP 显式 repo、短调用契约。"""
import importlib.util
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

SDK = importlib.util.find_spec('mcp') is not None


class EntryTests(unittest.TestCase):
    def test_optional_sdk_is_lazy(self):
        result = subprocess.run([sys.executable, '-c',
            "import sys;import tower_app.remote_test.mcp;assert 'mcp' not in sys.modules"],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_server_runs_without_sdk_on_stdlib_engine(self):
        code = ("import sys;from unittest.mock import patch;sys.modules['mcp']=None\n"
                "with patch('tower_app.remote_test.orchestrator.Manager.recover_all'):\n"
                " from tower_app.remote_test.mcp import create_server;s=create_server()\n"
                "from tower_app.mcp_stdio import StdioMCP;assert isinstance(s,StdioMCP)\n"
                "assert not any(m=='pydantic' or m.startswith('mcp.') for m in sys.modules)")
        result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_bundle_seals_stdio_engine(self):
        import tempfile
        from pathlib import Path
        from tower_app.remote_test.install_bundle import _payload
        with tempfile.TemporaryDirectory() as temp:
            inventory = _payload(Path(temp), Path(temp) / 'install', sys.executable)
        self.assertIn('tower_app/mcp_stdio.py', inventory)

    def test_register_functions_stay_within_50_lines(self):
        import ast
        from pathlib import Path
        source = (Path(__file__).resolve().parents[1] / 'tower_plugins/remote_test/remote_test/mcp.py').read_text('utf-8')
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.FunctionDef) and node.name.startswith(('_register', 'create_server')):
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 50, node.name)


class ToolsTests(unittest.IsolatedAsyncioTestCase):
    async def test_tools_and_required_repo(self):
        from tower_app.remote_test.mcp import create_server
        with patch('tower_app.remote_test.orchestrator.Manager.recover_all'):
            server = create_server()
        tools = {tool.name: tool for tool in await server.list_tools()}
        self.assertEqual(set(tools), {'status', 'preflight', 'test', 'result', 'stop_current_task', 'actions', 'enable', 'disable'})
        self.assertIn('repo', tools['test'].inputSchema['required'])
        self.assertNotIn('repo', tools['status'].inputSchema.get('properties', {}))
        for tool in tools.values():
            self.assertFalse({'shell', 'command', 'argv', 'cpu_percent', 'memory_mb', 'enable', 'grant'} &
                             set(tool.inputSchema.get('properties', {})))

    async def test_unconfirmed_stop_is_not_ok(self):
        from tower_app.remote_test.mcp import create_server
        with patch('tower_app.remote_test.orchestrator.Manager.recover_all'):
            server = create_server()
        with patch('tower_app.remote_test.client.stop', return_value={'stopped': False, 'code': 'stop_requested'}):
            response = await server.call_tool('stop_current_task', {'reason': '用户停止'})
        content = getattr(response, 'content', response)
        value = json.loads(content[0].text)
        self.assertFalse(value['ok'])
        self.assertEqual(value['code'], 'stop_requested')

    async def test_enable_without_grant_is_refused_and_never_touches_ssh(self):
        import os
        import tempfile
        from tower_app.remote_test.mcp import create_server
        from tower_app.remote_test import client
        with tempfile.TemporaryDirectory() as temp, \
             patch.dict(os.environ, {'TOWER_REMOTE_TEST_GRANTS': temp}), \
             patch('tower_app.remote_test.orchestrator.Manager.recover_all'), \
             patch.object(client, 'remote') as remote:
            server = create_server()
            response = await server.call_tool('enable', {})
        value = json.loads(getattr(response, 'content', response)[0].text)
        self.assertEqual((value['ok'], value['code']), (False, 'not_authorized'))
        remote.assert_not_called()

    async def test_disable_tool_needs_no_grant(self):
        from tower_app.remote_test.mcp import create_server
        with patch('tower_app.remote_test.orchestrator.Manager.recover_all'):
            server = create_server()
        with patch('tower_app.remote_test.chat_enable.disable', return_value={'ok': True, 'code': 'stopped'}) as disable:
            response = await server.call_tool('disable', {'reason': '用户说关闭分担'})
        self.assertTrue(json.loads(getattr(response, 'content', response)[0].text)['ok'])
        disable.assert_called_once_with('用户说关闭分担')

    @unittest.skipUnless(SDK, '可选 MCP SDK 未安装')
    async def test_stdio_initialize_and_tools_handshake(self):
        import os
        import tempfile
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        with tempfile.TemporaryDirectory() as temp:
            params = StdioServerParameters(command=sys.executable,
                args=['-m', 'tower_app.remote_test.mcp'],
                env={**os.environ, 'TOWER_REMOTE_TEST_STATE': temp})
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    initialized = await session.initialize()
                    self.assertTrue(initialized.serverInfo.name)
                    tools = await session.list_tools()
                    self.assertEqual(len(tools.tools), 8)
