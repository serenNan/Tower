"""纯标准库 MCP v1 stdio 引擎（tower_app/mcp_stdio.py）单测：JSON-RPC 往返、错误路径与零第三方 SDK 依赖。"""
import io
import json
import subprocess
import sys
import unittest

from tower_app.mcp_stdio import StdioMCP, ToolError


class StdioMCPTest(unittest.TestCase):
    def _make(self):
        srv = StdioMCP("demo", instructions="demo instructions")

        @srv.tool(meta={"anthropic/alwaysLoad": True})
        def add(a: int, b: int = 1) -> dict:
            """两数相加。"""
            return {"sum": a + b}

        @srv.tool()
        def boom(msg: str) -> str:
            """抛异常。"""
            raise RuntimeError(msg)

        return srv

    def test_stdio_jsonrpc_roundtrip(self):
        srv = self._make()
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "ping"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "add", "arguments": {"a": 2}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "boom", "arguments": {"msg": "坏了"}}},
            {"jsonrpc": "2.0", "id": 6, "method": "unknown/method"},
        ]
        stdin = io.StringIO("\n".join(json.dumps(r) for r in reqs) + "\n{bad json\n")
        stdout = io.StringIO()
        srv.run(transport="stdio", stdin=stdin, stdout=stdout)
        resps = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(resps), 7)  # notification 无回包
        self.assertEqual(resps[0]["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(resps[0]["result"]["instructions"], "demo instructions")
        self.assertEqual(resps[1]["result"], {})
        tools = {t["name"]: t for t in resps[2]["result"]["tools"]}
        self.assertEqual(tools["add"]["_meta"], {"anthropic/alwaysLoad": True})
        self.assertEqual(tools["add"]["inputSchema"]["required"], ["a"])
        self.assertNotIn("_meta", tools["boom"])
        self.assertFalse(resps[3]["result"]["isError"])
        self.assertEqual(json.loads(resps[3]["result"]["content"][0]["text"]), {"sum": 3})
        self.assertTrue(resps[4]["result"]["isError"])
        self.assertIn("坏了", resps[4]["result"]["content"][0]["text"])
        self.assertEqual(resps[5]["error"]["code"], -32601)
        self.assertEqual(resps[6]["error"]["code"], -32700)

    def test_zero_fastmcp_or_pydantic_imported(self):
        """三个 MCP 入口在独立子进程中创建 server 时，不导入 mcp / pydantic / starlette / uvicorn。"""
        code = (
            "import sys; "
            "from tower_app import agent_message_mcp; "
            "from tower_plugins.live_progress import todo_mcp; "
            "from tower_plugins.task_list import goal_mcp; "
            "agent_message_mcp.create_server(object()); "
            "todo_mcp.create_server(lambda: 's1'); "
            "goal_mcp.create_server(lambda: 's1'); "
            "bad = [m for m in ('mcp', 'pydantic', 'starlette', 'uvicorn', 'httpx') if m in sys.modules]; "
            "assert not bad, bad"
        )
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_unknown_arg_and_type_coercion(self):
        import asyncio
        srv = StdioMCP("t")

        @srv.tool()
        def check(n: int, flag: bool = True, opt: str | None = None) -> dict | None:
            return None if opt == "none" else {"n": n, "flag": flag, "opt": opt}

        with self.assertRaises(ToolError):
            asyncio.run(srv.call_tool("check", {"n": 1, "extra": 2}))
        with self.assertRaises(ToolError):
            asyncio.run(srv.call_tool("check", {"n": "abc"}))
        with self.assertRaises(ToolError):
            asyncio.run(srv.call_tool("check", {"n": True}))
        with self.assertRaises(ToolError):
            asyncio.run(srv.call_tool("check", {"n": 1, "flag": "maybe"}))
        # 字符串 "2" / "false" 正确强转，不把 "false" 当 truthy
        out = asyncio.run(srv.call_tool("check", {"n": "2", "flag": "false"}))
        self.assertEqual(json.loads(out[0].text), {"n": 2, "flag": False, "opt": None})
        # None 返回序列化为 "null"
        out_none = asyncio.run(srv.call_tool("check", {"n": 1, "opt": "none"}))
        self.assertIsNone(json.loads(out_none[0].text))

    def test_refresh_stays_off_by_default_and_with_explicit_streams(self):
        srv = self._make()
        hello = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}) + "\n"
        stdout = io.StringIO()
        srv.run(stdin=io.StringIO(hello), stdout=stdout, refresh=object())  # 传了流就完全不碰换新对象
        self.assertEqual(json.loads(stdout.getvalue())["result"]["capabilities"], {"tools": {}})
        self.assertEqual(len(stdout.getvalue().splitlines()), 1)

    def test_zero_id_and_broken_pipe_exits_cleanly(self):
        srv = self._make()
        resp = srv.handle_message({"jsonrpc": "2.0", "id": 0, "method": "ping"})
        self.assertEqual(resp, {"jsonrpc": "2.0", "id": 0, "result": {}})

        class BrokenOut:
            def write(self, _): raise BrokenPipeError()
            def flush(self): pass

        stdin = io.StringIO(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n")
        srv.run(transport="stdio", stdin=stdin, stdout=BrokenOut())


if __name__ == "__main__":
    unittest.main()
