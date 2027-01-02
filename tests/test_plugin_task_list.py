"""task_list 插件：开关切换、会话页片段、MCP 关停返回清楚提示。"""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from feature_file import FeatureFile  # noqa: E402

from tower_app.features.web.chat import mirror_sessions_ui as ui  # noqa: E402
from tower_app.features.web.core import mirror_plugins as plugins  # noqa: E402
from tower_plugins.task_list import goal_mcp, goal_store  # noqa: E402


class TaskListPluginTest(FeatureFile):
    def test_manifest_and_chat_hooks_toggle(self):
        one = next(p for p in plugins.ALL if p.id == "task_list")
        self.assertEqual((one.name, one.category, one.icon), ("任务列表", "tasks", "list-checks"))
        self.set("{}")
        self.assertIn(".gsheet", ui.page_css())
        self.assertIn("GOALH", ui.page_js())
        self.assertIn("gbtn", str(plugins.ask_all("chat.buttons", {"id": "p1"}, "t", False)))
        self.assertIn("goalbox", "".join(h for _, h in plugins.ask_all("chat.tail", {"id": "p1"}, {"goals": "<div/>"}, "t", False)))
        self.set('{"task_list": false}')
        self.assertNotIn(".gsheet", ui.page_css())
        self.assertNotIn("var GOALH=", ui.page_js())
        self.assertNotIn("gbtn", str(plugins.ask_all("chat.buttons", {"id": "p1"}, "t", False)))
        self.assertEqual(plugins.ask("task.render", {"id": "p1"}, None, default="", safe=True), "")

    def test_mcp_returns_disabled_message_when_plugin_off(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_GOALS_DIR": str(tmp)}))
        self.set('{"task_list": false}')
        server = goal_mcp.create_server(lambda: "sess-off")
        out_add = asyncio.run(server.call_tool("task_add", {"title": "不该写入"}))
        text_add = (out_add[0] if isinstance(out_add, tuple) else out_add)[0].text
        self.assertIn("没打开", text_add)
        self.assertEqual(goal_store.read("sess-off")["goals"], [])
        out_read = asyncio.run(server.call_tool("task_read", {}))
        text_read = (out_read[0] if isinstance(out_read, tuple) else out_read)[0].text
        data = json.loads(text_read)
        self.assertTrue(data.get("disabled"))
        self.assertIn("没打开", data.get("message", ""))


if __name__ == "__main__":
    unittest.main()
