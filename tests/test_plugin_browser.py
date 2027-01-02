"""browser 插件：开关两态、MCP/CLI 关闭返回「没打开」、删目录启动。"""
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "skills/central-hub/scripts"))

import tower_app.features.web.core.mirror_features as features
from tower_app import agent_message_cli, agent_message_mcp
from tower_app.features.web.chat import mirror_sessions_ui


class BrowserPluginSwitch(unittest.TestCase):
    def test_off_strips_browser_assets_and_keeps_float_reading(self):
        with mock.patch.object(features, "disabled", return_value=frozenset({"browser"})):
            css = mirror_sessions_ui.page_css()
            js = mirror_sessions_ui.page_js()
            self.assertNotIn(".browserbtn", css)
            self.assertNotIn("window.tnBrowser=", js)
            self.assertIn(".mac-session-float", css)
            self.assertIn("tower-float-reading:", js)

    def test_on_includes_browser_assets(self):
        with mock.patch.object(features, "disabled", return_value=frozenset()):
            css = mirror_sessions_ui.page_css()
            js = mirror_sessions_ui.page_js()
            self.assertIn(".browserbtn", css)
            self.assertIn("window.tnBrowser=", js)

    def test_mcp_tool_returns_disabled_message_without_raising(self):
        service = mock.Mock()
        server = agent_message_mcp.create_server(service)
        with mock.patch.object(features, "disabled", return_value=frozenset({"browser"})):
            reply = asyncio.run(server.call_tool("browser_control", {"action": "snapshot"}))
        payload = json.loads(reply[0].text)
        self.assertFalse(payload["ok"])
        self.assertIn("没打开", payload["error"])

    def test_cli_returns_disabled_message_when_off(self):
        service = mock.Mock()
        parser = agent_message_cli.build_parser()
        args = parser.parse_args(["browser", "snapshot"])
        with mock.patch.object(features, "disabled", return_value=frozenset({"browser"})):
            out = agent_message_cli.COMMANDS["browser"](service, args)
        self.assertFalse(out["ok"])
        self.assertIn("没打开", out["error"])


class BrowserPluginRemoved(unittest.TestCase):
    def test_server_and_mcp_work_without_browser_folder(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "repo"
        skip = shutil.ignore_patterns("__pycache__", "browser", "node_modules")
        for name in ("tower_app", "skills", "tower_plugins"):
            shutil.copytree(REPO / name, root / name, ignore=skip)
        code = textwrap.dedent("""
            import asyncio, sys
            from unittest import mock
            sys.path[:0] = [".", "skills/central-hub/scripts"]
            from tower_app.features.web.core import mirror_plugins as plugins
            from tower_app.features.web.chat import mirror_sessions_ui
            from tower_app import agent_message_mcp
            assert "browser" not in {p.id for p in plugins.ALL}
            css = mirror_sessions_ui.page_css()
            js = mirror_sessions_ui.page_js()
            assert ".browserbtn" not in css and "window.tnBrowser=" not in js
            assert "tower-float-reading:" in js
            server = agent_message_mcp.create_server(mock.Mock())
            names = {t.name for t in asyncio.run(server.list_tools())}
            assert "browser_control" not in names and "send_message" in names
            print("ok")
        """)
        done = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
