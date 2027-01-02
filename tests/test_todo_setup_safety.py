"""审核回归用例：只删自己写的条目、不覆盖别人的同名文件、写盘保留权限、
Codex 走 TOML 最小编辑、类型容错、信任不假报、缺源文件整次不动。"""
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from tower_app.features.sessions.setup import setup_hosts

from tests.test_todo_setup import Base, REPO


class CodexTomlTest(Base):
    """5 / 1：Codex 的 MCP 不走 `codex mcp add`，改成按 TOML 文本只增删我方那一节。"""

    def codex_toml(self, text):
        p = self.path(".codex/config.toml")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def call_spy(self):
        calls = []
        real = setup_hosts.files.run_cli

        def spy(argv, timeout=20):
            calls.append(argv)
            return True, ""

        setup_hosts.files.run_cli = spy
        self.addCleanup(lambda: setattr(setup_hosts.files, "run_cli", real))
        return calls

    def test_enable_never_shells_out_to_codex_cli(self):
        calls = self.call_spy()
        p = self.codex_toml('[notice]\nhide_rate_limit_model_nudge = true\n')
        code, out, err = self.run_cli("enable", "tower", "--host", "codex")
        self.assertEqual(code, 0, err)
        self.assertEqual(calls, [])
        text = p.read_text(encoding="utf-8")
        self.assertIn("[mcp_servers.tower]", text)
        self.assertIn("[notice]\nhide_rate_limit_model_nudge = true", text)  # 别人的节和键原样
        self.assertLess(text.index("[notice]"), text.index("[mcp_servers.tower]"))  # 顺序没动

    def test_enable_keeps_foreign_keys_inside_our_section(self):
        self.codex_toml('[mcp_servers.tower]\n'
                        'command = "/old/python3"\n'
                        'args = ["-c", "import sys; sys.path.insert(0, \'/old\'); '
                        'from tower_app.tower_mcp import main; raise SystemExit(main())"]\n'
                        'startup_timeout_sec = 120\n')
        code, out, err = self.run_cli("enable", "tower", "--host", "codex")
        self.assertEqual(code, 0, err)
        text = self.path(".codex/config.toml").read_text(encoding="utf-8")
        self.assertIn("startup_timeout_sec = 120", text)  # 用户自己加的键不抹
        self.assertNotIn("/old/python3", text)
        self.assertIn('"/usr/bin/python3"', text)

    def test_already_desired_writes_nothing(self):
        self.run_cli("enable", "tower", "--host", "codex")
        p = self.path(".codex/config.toml")
        before = (p.read_bytes(), p.stat().st_mtime_ns)
        code, out, _ = self.run_cli("enable", "tower", "--host", "codex")
        self.assertEqual(code, 0)
        self.assertIn("已经是装好的状态", out)
        self.assertEqual((p.read_bytes(), p.stat().st_mtime_ns), before)

    def test_disable_keeps_foreign_entry_with_same_name(self):
        p = self.codex_toml('[mcp_servers.tower]\ncommand = "someone-else"\n')
        before = p.read_bytes()
        code, out, err = self.run_cli("disable", "tower", "--host", "codex")
        self.assertEqual(code, 0, err)
        self.assertEqual(p.read_bytes(), before)
        self.assertIn("不是我们装的", out)

    def test_disable_removes_only_our_section(self):
        self.codex_toml('[mcp_servers.tower-messages]\ncommand = "/p" --\n')
        self.run_cli("enable", "tower", "--host", "codex")
        code, out, _ = self.run_cli("disable", "tower", "--host", "codex")
        self.assertEqual(code, 0)
        text = self.path(".codex/config.toml").read_text(encoding="utf-8")
        self.assertNotIn("[mcp_servers.tower]", text)
        self.assertIn("[mcp_servers.tower-messages]", text)

    def test_manifest_forwards_pane_id_and_approves(self):
        self.run_cli("enable", "tower", "--host", "codex")
        text = self.path(".codex/config.toml").read_text(encoding="utf-8")
        self.assertIn('env_vars = ["HERDR_PANE_ID"]', text)
        self.assertIn('default_tools_approval_mode = "approve"', text)
        self.write(".claude.json", {"mcpServers": {}})
        self.run_cli("enable", "tower", "--host", "claude")
        entry = self.read(".claude.json")["mcpServers"]["tower"]
        self.assertIn("HERDR_PANE_ID", entry.get("env") or {})


class ExtensionSafetyTest(Base):
    """2 / 3：同名别人的文件不覆盖，别人的软链不删。"""

    def ext_dir(self):
        d = self.path(".pi/agent/extensions")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def test_existing_real_file_is_a_conflict_not_an_overwrite(self):
        d = self.ext_dir()
        own = d / "todo-nudge.ts"
        own.write_text("// 我自己写的\n", encoding="utf-8")
        code, out, err = self.run_cli("enable", "todo-nudge", "--host", "pi")
        self.assertEqual(code, 1)
        self.assertIn("冲突", out + err)
        self.assertEqual(own.read_text(encoding="utf-8"), "// 我自己写的\n")
        self.assertFalse(own.is_symlink())

    def test_foreign_symlink_is_left_alone_on_disable(self):
        d = self.ext_dir()
        other = self.path("other.ts")
        other.write_text("// 别人的\n", encoding="utf-8")
        link = d / "todo-nudge.ts"
        link.symlink_to(other)
        code, out, _ = self.run_cli("disable", "todo-nudge", "--host", "pi")
        self.assertEqual(code, 0)
        self.assertTrue(link.is_symlink())
        self.assertIn("不是我们装的", out)


class ModeTest(Base):
    """4：写 JSON / 备份都保留原文件权限。"""

    def test_settings_mode_survives_enable_and_backup(self):
        p = self.write(".claude/settings.json", {"hooks": {}})
        p.chmod(0o600)
        self.run_cli("enable", "todo-nudge", "--host", "claude")
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        backups = list((Path(os.environ["TMPDIR"]) / "tower-setup-backup").rglob("settings.json"))
        self.assertTrue(backups)
        self.assertEqual(stat.S_IMODE(backups[0].stat().st_mode), 0o600)


class LayoutTest(Base):
    """除权限外，排版也照原文件抄：紧凑 JSON 别被撑成缩进版。"""

    def test_compact_json_and_toml_come_back_byte_identical(self):
        settings = self.path(".claude/settings.json")
        settings.parent.mkdir(parents=True, exist_ok=True)
        settings.write_text('{"hooks":{}}', encoding="utf-8")
        toml = self.path(".codex/config.toml")
        toml.parent.mkdir(parents=True, exist_ok=True)
        toml.write_text('[mcp_servers.tower-messages]\ncommand = "/x"\n', encoding="utf-8")
        snap = (settings.read_bytes(), toml.read_bytes())
        self.run_cli("enable", "tower", "todo-nudge", "--host", "claude,codex")
        self.run_cli("disable", "tower", "todo-nudge", "--host", "claude,codex")
        self.assertEqual((settings.read_bytes(), toml.read_bytes()), snap)


class ToleranceTest(Base):
    """6：hooks 结构不合预期时只报错，不抛异常、不毁文件。"""

    def test_null_event_list_does_not_crash(self):
        p = self.write(".claude/settings.json", {"hooks": {"PostToolUse": None}})
        code, out, err = self.run_cli("enable", "todo-nudge", "--host", "claude")
        self.assertIn(code, (0, 1))
        json.loads(p.read_text(encoding="utf-8"))  # 文件仍是合法 JSON

    def test_hooks_key_not_a_dict_does_not_crash(self):
        p = self.write(".claude/settings.json", {"hooks": []})
        code, out, err = self.run_cli("enable", "todo-nudge", "--host", "claude")
        self.assertIn(code, (0, 1))
        json.loads(p.read_text(encoding="utf-8"))


class TrustTest(Base):
    """7：Codex 的信任键只证明「登记过」，status 不能报「已信任」。"""

    def test_status_says_confirm_in_hooks_not_trusted(self):
        self.run_cli("enable", "todo-nudge", "--host", "codex")
        trust = self.path(".codex/config.toml")
        path = self.path(".codex/hooks.json")
        trust.write_text('[hooks.state."%s:post_tool_use:0:0"]\ntrusted_hash = "sha256:x"\n'
                         '[hooks.state."%s:user_prompt_submit:0:0"]\ntrusted_hash = "sha256:y"\n'
                         % (path, path), encoding="utf-8")
        code, out, _ = self.run_cli("status", "--host", "codex")
        self.assertNotIn("已信任", out)
        self.assertIn("/hooks", out)

    def test_status_without_record_says_pending(self):
        self.run_cli("enable", "todo-nudge", "--host", "codex")
        code, out, _ = self.run_cli("status", "--host", "codex")
        self.assertIn("待信任", out)


class PrecheckTest(Base):
    """12：源文件缺一个就整次不动，不留半装状态。"""

    def test_missing_extension_source_aborts_whole_enable(self):
        settings = self.write(".claude/settings.json", {"hooks": {}})
        before = settings.read_bytes()
        old = os.environ.get("TOWER_SETUP_REPO")
        os.environ["TOWER_SETUP_REPO"] = str(self.path("empty-repo"))
        self.addCleanup(lambda: os.environ.__setitem__("TOWER_SETUP_REPO", old)
                        if old else os.environ.pop("TOWER_SETUP_REPO", None))
        self.path("empty-repo").mkdir()
        code, out, err = self.run_cli("enable", "todo-nudge", "--host", "claude,pi")
        self.assertEqual(code, 1)
        self.assertIn("不存在", out + err)
        self.assertEqual(settings.read_bytes(), before)  # claude 那半条没落下


if __name__ == "__main__":
    unittest.main()
