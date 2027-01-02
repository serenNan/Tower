"""setup_mcp：JSON 宿主与 Codex TOML 的 MCP 条目装/卸/状态。配置文件全在 TEMP，不碰真实 ~/.claude 等。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.sessions.setup import setup_mcp as mcp

ITEM = {"marker": "tower_app.todo_mcp",
        "server": {"name": "tower-todo", "command": "{python}", "args": ["-m", "tower_app.todo_mcp", "{repo}"],
                   "env": {"ROOT": "{repo}"}, "description": "todo"}}
VALUES = {"repo": "/r", "python": "/usr/bin/py", "script": ""}


class EntryOfTest(unittest.TestCase):
    def test_formats_per_host(self):
        claude = mcp.entry_of("claude", ITEM["server"], VALUES)
        self.assertEqual(claude, {"command": "/usr/bin/py", "args": ["-m", "tower_app.todo_mcp", "/r"],
                                  "env": {"ROOT": "/r"}, "description": "todo", "type": "stdio"})
        pi = mcp.entry_of("pi", ITEM["server"], VALUES)
        self.assertEqual(pi["description"], "todo")
        self.assertNotIn("type", pi)
        codex = mcp.entry_of("codex", ITEM["server"], VALUES)
        self.assertNotIn("description", codex)
        oc = mcp.entry_of("opencode", ITEM["server"], VALUES)
        self.assertEqual(oc, {"type": "local", "enabled": True, "environment": {"ROOT": "/r"},
                              "command": ["/usr/bin/py", "-m", "tower_app.todo_mcp", "/r"]})

    def test_no_env_omits_key(self):
        server = {"name": "x", "command": "c"}
        self.assertEqual(mcp.entry_of("claude", server, VALUES), {"command": "c", "args": [], "type": "stdio"})

    def test_target_of(self):
        self.assertEqual(mcp.target_of("codex", ITEM, {"table": "mcp_servers"}), "mcp_servers.tower-todo")
        self.assertEqual(mcp.target_of("claude", ITEM, {"path": ["a", "b"]}), "a/b/tower-todo")


class FileCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"TMPDIR": str(self.dir / "bk")})
        env.start()
        self.addCleanup(env.stop)


class JsonHostTest(FileCase):
    def setUp(self):
        super().setUp()
        self.file = self.dir / "claude.json"
        self.conf = {"type": "mcp-json", "file": str(self.file), "path": ["mcpServers"]}

    def test_apply_creates_nested_path_preserving_other_keys(self):
        self.file.write_text(json.dumps({"theme": "dark", "mcpServers": {"other": {"command": "o"}}}, indent=2))
        done, warn = mcp.apply("claude", ITEM, self.conf, VALUES, False)
        self.assertEqual((done, warn), (["claude: mcpServers/tower-todo"], []))
        data = json.loads(self.file.read_text())
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["mcpServers"]["other"], {"command": "o"})
        self.assertEqual(data["mcpServers"]["tower-todo"]["command"], "/usr/bin/py")

    def test_apply_is_idempotent_and_dry_run_writes_nothing(self):
        self.assertEqual(mcp.apply("claude", ITEM, self.conf, VALUES, True)[0], ["claude: mcpServers/tower-todo"])
        self.assertFalse(self.file.exists())
        mcp.apply("claude", ITEM, self.conf, VALUES, False)
        before = self.file.read_text()
        self.assertEqual(mcp.apply("claude", ITEM, self.conf, VALUES, False), ([], []))
        self.assertEqual(self.file.read_text(), before)

    def test_apply_backs_up_existing_file(self):
        self.file.write_text("{}")
        mcp.apply("claude", ITEM, self.conf, VALUES, False)
        self.assertEqual(len(list((self.dir / "bk" / "tower-setup-backup").rglob("claude.json"))), 1)

    def test_apply_refuses_corrupt_config(self):
        self.file.write_text("{not json")
        with self.assertRaises(Exception) as cm:
            mcp.apply("claude", ITEM, self.conf, VALUES, False)
        self.assertIn("不是合法 JSON", str(cm.exception))
        self.assertEqual(self.file.read_text(), "{not json")

    def test_remove_only_our_entry(self):
        mcp.apply("claude", ITEM, self.conf, VALUES, False)
        data = json.loads(self.file.read_text())
        data["mcpServers"]["tower-todo"] = {"command": "someone-elses"}  # 没有 marker：不是我们的
        self.file.write_text(json.dumps(data))
        self.assertEqual(mcp.remove("claude", ITEM, self.conf, False), ([], []))
        self.assertIn("tower-todo", json.loads(self.file.read_text())["mcpServers"])

    def test_remove_then_state(self):
        mcp.apply("claude", ITEM, self.conf, VALUES, False)
        ok, target = mcp.state("claude", ITEM, self.conf)
        self.assertTrue(ok)
        self.assertTrue(target.startswith("/usr/bin/py -m tower_app.todo_mcp"))
        self.assertEqual(mcp.remove("claude", ITEM, self.conf, False)[0], ["claude: mcpServers/tower-todo"])
        self.assertEqual(mcp.state("claude", ITEM, self.conf), (False, ""))
        self.assertEqual(json.loads(self.file.read_text())["mcpServers"], {})

    def test_opencode_state_joins_command_list(self):
        conf = {"type": "mcp-json", "file": str(self.dir / "oc.json"), "path": ["mcp"]}
        mcp.apply("opencode", ITEM, conf, VALUES, False)
        self.assertEqual(mcp.state("opencode", ITEM, conf), (True, "/usr/bin/py -m tower_app.todo_mcp /r"))


class CodexTomlTest(FileCase):
    def setUp(self):
        super().setUp()
        self.file = self.dir / "config.toml"
        self.conf = {"type": "mcp-cli", "file": str(self.file), "table": "mcp_servers",
                     "toml_keys": {"startup_timeout_sec": "120"}}
        self.table = "mcp_servers.tower-todo"

    def test_apply_appends_section_without_touching_user_text(self):
        user = '# my notes\nmodel = "x"\n\n[projects."/a"]\ntrust = "trusted"\n'
        self.file.write_text(user)
        done, _ = mcp.apply("codex", ITEM, self.conf, VALUES, False)
        self.assertEqual(done, [f"codex: {self.table}"])
        text = self.file.read_text()
        self.assertTrue(text.startswith(user.rstrip("\n")))
        self.assertIn(f"[{self.table}]", text)
        self.assertIn("startup_timeout_sec = 120", text)
        self.assertIn('command = "/usr/bin/py"', text)
        import tomllib
        self.assertEqual(tomllib.loads(text)["mcp_servers"]["tower-todo"]["args"][0], "-m")

    def test_apply_idempotent_and_updates_changed_value_keeping_user_keys(self):
        mcp.apply("codex", ITEM, self.conf, VALUES, False)
        self.assertEqual(mcp.apply("codex", ITEM, self.conf, VALUES, False), ([], []))
        text = self.file.read_text().replace('"/usr/bin/py"', '"/old/py"') + "tool_timeout_sec = 5\n"
        self.file.write_text(text)
        self.assertEqual(mcp.apply("codex", ITEM, self.conf, VALUES, False)[0], [f"codex: {self.table}"])
        new = self.file.read_text()
        self.assertIn('command = "/usr/bin/py"', new)
        self.assertIn("tool_timeout_sec = 5", new)

    def test_state_and_remove_leave_neighbours(self):
        self.file.write_text('[a]\nx = 1\n\n[b]\ny = 2\n')
        mcp.apply("codex", ITEM, self.conf, VALUES, False)
        ok, target = mcp.state("codex", ITEM, self.conf)
        self.assertTrue(ok)
        self.assertIn("/usr/bin/py", target)
        self.assertEqual(mcp.remove("codex", ITEM, self.conf, False)[0], [f"codex: {self.table}"])
        import tomllib
        self.assertEqual(tomllib.loads(self.file.read_text()), {"a": {"x": 1}, "b": {"y": 2}})
        self.assertEqual(mcp.state("codex", ITEM, self.conf), (False, ""))

    def test_remove_refuses_section_without_marker(self):
        self.file.write_text(f'[{self.table}]\ncommand = "other"\nargs = []\n')
        done, warn = mcp.remove("codex", ITEM, self.conf, False)
        self.assertEqual(done, [])
        self.assertIn("不是我们装的", warn[0])
        self.assertIn(f"[{self.table}]", self.file.read_text())

    def test_dry_run_does_not_write(self):
        self.file.write_text("a = 1\n")
        self.assertTrue(mcp.apply("codex", ITEM, self.conf, VALUES, True)[0])
        self.assertEqual(self.file.read_text(), "a = 1\n")

    def test_missing_file_state_is_not_installed(self):
        self.assertEqual(mcp.state("codex", ITEM, self.conf), (False, ""))
        self.assertEqual(mcp.remove("codex", ITEM, self.conf, False), ([], []))


if __name__ == "__main__":
    unittest.main()
