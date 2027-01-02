"""三合一 tower MCP：一个进程给出消息、待办、任务三组工具；工具名、参数、结果与旧三个服务一致，身份按组各自解析。"""
import asyncio
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_app import agent_message_mcp, tower_mcp
from tower_plugins.live_progress import todo_mcp
from tower_plugins.task_list import goal_mcp
from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService
from tests.agent_message_fakes import FakeTransport


def names(server):
    return [t.name for t in asyncio.run(server.list_tools())]


class TowerMCPTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"TOWER_TODOS_DIR": str(tmp / "t"), "TOWER_GOALS_DIR": str(tmp / "g"),
                                                  "TOWER_TASKS_FILE": str(tmp / "none.json")}))
        self.service = MessageService("s-msg", Store(tmp / "m.sqlite3"), FakeTransport())
        self.server = tower_mcp.create_server(self.service, lambda: "s-todo", lambda: "k-goal")

    def call(self, name, args=None):
        out = asyncio.run(self.server.call_tool(name, args or {}))
        return (out[0] if isinstance(out, tuple) else out)[0].text

    def test_tool_list_is_union_of_old_servers(self):
        old = (names(agent_message_mcp.create_server(self.service)) + names(todo_mcp.create_server(lambda: "x"))
               + names(goal_mcp.create_server(lambda: "x")))
        got = names(self.server)
        self.assertEqual(sorted(got), sorted(old))
        self.assertEqual(len(got), len(set(got)))
        self.assertEqual(self.server.name, "tower")

    def test_each_group_uses_its_own_identity(self):
        self.assertEqual(self.call("todo_write", {"todos": [{"content": "a", "status": "pending"}]}), "ok 0/1")
        self.assertEqual(json.loads(self.call("todo_read"))["session"], "s-todo")
        self.assertEqual(self.call("task_add", {"title": "大事"}), "ok 0/1")
        self.assertTrue((Path(os.environ["TOWER_GOALS_DIR"]) / "k-goal.json").exists())

    def test_instructions_cover_three_groups(self):
        text = self.server.instructions
        for word in ("SendMessage", "todo_write", "task_set_main"):
            self.assertIn(word, text)

    def test_goal_assignee_reuses_service_identity_store_and_transport(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        rows = [
            {"pane": "w1:p1", "name": "parent", "runtime": "codex", "session_id": "parent-sid",
             "terminal_id": "t1", "workspace_id": "w", "tab_id": "t", "status": "idle"},
            {"pane": "w1:p2", "name": "te-card-pi", "runtime": "codex", "session_id": "s2",
             "terminal_id": "t2", "workspace_id": "w", "tab_id": "t", "status": "idle"},
        ]
        from tests.test_agent_messages_parent import FakeTransport as Panes
        transport = Panes(rows)
        store = Store(tmp / "service.sqlite3")
        service = MessageService("parent-sid", store, transport)
        service.set_pane_parent("w1:p2")
        # 默认库指向另一份空库；若合并入口另建 Store 就会拒绝关联
        env = patch.dict(os.environ, {"TOWER_AGENT_MESSAGES_DB": str(tmp / "wrong-empty.sqlite3")})
        env.start()
        self.addCleanup(env.stop)
        server = tower_mcp.create_server(service, lambda: "s-todo", lambda: "parent-sid")
        out = asyncio.run(server.call_tool("task_add", {"title": "A"}))
        self.assertEqual((out[0] if isinstance(out, tuple) else out)[0].text, "ok 0/1")
        out = asyncio.run(server.call_tool("task_add", {"title": "B", "assignee": "w1:p2"}))
        self.assertEqual((out[0] if isinstance(out, tuple) else out)[0].text, "ok 0/2")
        out = asyncio.run(server.call_tool("task_read", {}))
        goals = json.loads((out[0] if isinstance(out, tuple) else out)[0].text)["goals"]
        self.assertEqual(goals[1]["assignee"], {"pane": "w1:p2", "name": "te-card-pi", "kind": "codex"})
        out = asyncio.run(server.call_tool("task_assignee", {"index": 1, "assignee": ""}))
        out = asyncio.run(server.call_tool("task_read", {}))
        goals = json.loads((out[0] if isinstance(out, tuple) else out)[0].text)["goals"]
        self.assertIsNone(goals[0]["assignee"])

    def test_main_keeps_session_and_db_for_assignee(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        db = tmp / "given.sqlite3"
        rows = [
            {"pane": "w1:p1", "name": "parent", "runtime": "codex", "session_id": "s-given",
             "terminal_id": "t1", "workspace_id": "w", "tab_id": "t", "status": "idle"},
            {"pane": "w1:p2", "name": "te-card-pi", "runtime": "codex", "session_id": "s2",
             "terminal_id": "t2", "workspace_id": "w", "tab_id": "t", "status": "idle"},
        ]
        from tests.test_agent_messages_parent import FakeTransport as Panes
        store = Store(db)
        MessageService("s-given", store, Panes(rows)).set_pane_parent("w1:p2")
        captured = {}

        def fake_run(self, *args, **kwargs):
            captured["server"] = self

        env = patch.dict(os.environ, {"TOWER_TODOS_DIR": str(tmp / "t"), "TOWER_GOALS_DIR": str(tmp / "g"),
                                      "TOWER_TASKS_FILE": str(tmp / "none.json"),
                                      "TOWER_AGENT_MESSAGES_DB": str(tmp / "wrong-empty.sqlite3")})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("TOWER_AGENT_SESSION", None)
        os.environ.pop("HERDR_PANE_ID", None)
        with patch("tower_app.mcp_stdio.StdioMCP.run", fake_run), \
                patch("tower_plugins.messages.transport.Transport", lambda: Panes(rows)):
            rc = tower_mcp.main(["--session", "s-given", "--db", str(db)])
        self.assertEqual(rc, 0)
        server = captured["server"]
        out = asyncio.run(server.call_tool("task_add", {"title": "B", "assignee": "w1:p2"}))
        self.assertEqual((out[0] if isinstance(out, tuple) else out)[0].text, "ok 0/1")
        out = asyncio.run(server.call_tool("task_read", {}))
        goals = json.loads((out[0] if isinstance(out, tuple) else out)[0].text)["goals"]
        self.assertEqual(goals[0]["assignee"], {"pane": "w1:p2", "name": "te-card-pi", "kind": "codex"})

    def test_identity_failure_does_not_stop_start(self):
        def boom():
            raise ValueError("拿不到会话 id")
        server = tower_mcp.create_server(self.service, boom, boom)
        self.assertIn("todo_write", names(server))

    def test_disabling_messages_plugin_blocks_its_tools_and_keeps_core(self):
        from tower_app.features.web.core import mirror_features as features
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        feat = tmp / "features.json"
        self.enterContext(patch.dict(os.environ, {"TOWER_FEATURES_FILE": str(feat)}))
        feat.write_text(json.dumps({"messages": False}), encoding="utf-8")
        features.reset()
        self.addCleanup(features.reset)
        with self.assertRaisesRegex(Exception, "没打开"):
            self.call("list_agents", {})
        with self.assertRaisesRegex(Exception, "没打开"):
            self.call("send_message", {"to": "x", "text": "hi", "idempotency_key": "k1"})
        # 核心的 todo / task 照常工作
        self.assertEqual(self.call("todo_write", {"todos": [{"content": "a", "status": "pending"}]}), "ok 0/1")
        self.assertEqual(self.call("task_add", {"title": "大事"}), "ok 0/1")
        # 重新打开后立刻恢复
        feat.write_text("{}", encoding="utf-8")
        features.reset()
        resp = self.server.handle_message({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                                           "params": {"name": "get_parent", "arguments": {}}})
        self.assertNotIn("没打开", resp["result"]["content"][0]["text"])


class StdioEntryTest(unittest.TestCase):
    def test_module_lists_all_tools_over_stdio(self):
        reqs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "TOWER_AGENT_MESSAGES_DB": str(Path(tmp) / "m.sqlite3")}
            env.pop("HERDR_PANE_ID", None)
            r = subprocess.run([sys.executable, "-m", "tower_app.tower_mcp"], input="\n".join(map(json.dumps, reqs)) + "\n",
                               capture_output=True, text=True, timeout=20, env=env, cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(r.returncode, 0, r.stderr)
        resps = [json.loads(line) for line in io.StringIO(r.stdout) if line.strip()]
        self.assertEqual(resps[0]["result"]["serverInfo"]["name"], "tower")
        tools = {t["name"] for t in resps[1]["result"]["tools"]}
        self.assertTrue({"send_message", "todo_write", "task_add", "set_pane_parent"} <= tools)

    def test_no_heavy_sdk_imported(self):
        code = ("import sys; from tower_app import tower_mcp; tower_mcp.create_server(object(), lambda: 's', lambda: 'k'); "
                "bad = [m for m in ('mcp', 'pydantic', 'starlette', 'uvicorn', 'httpx') if m in sys.modules]; assert not bad, bad")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=15,
                           cwd=Path(__file__).resolve().parents[1])
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
