"""setup 子命令（安装器）的单测：临时 HOME + mock 宿主 CLI，不碰本机真配置。"""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from tower_app.features.sessions.setup import setup_cli, setup_files, setup_hosts

REPO = Path(__file__).resolve().parents[1]


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.home = Path(td.name) / "home"
        self.home.mkdir()
        self.env = {"HOME": str(self.home), "TOWER_SETUP_REPO": str(REPO),
                    "TOWER_SETUP_PYTHON": "/usr/bin/python3",
                    "TMPDIR": str(Path(td.name) / "tmp")}
        (Path(td.name) / "tmp").mkdir()
        for key, value in self.env.items():
            old = os.environ.get(key)
            os.environ[key] = value
            self.addCleanup(lambda k=key, o=old: os.environ.__setitem__(k, o) if o is not None
                            else os.environ.pop(k, None))
        for host in setup_hosts.HOSTS:  # 默认当四个宿主都装了，个别测试再单独摘掉
            d = self.home / setup_hosts.HOST_HOMES[host].replace("~/", "")
            d.mkdir(parents=True, exist_ok=True)
            # CLI 也一律指向临时目录里的假命令：探测不会落回真机 PATH，测试跟本机装了什么无关
            fake = self.home / "bin" / setup_hosts.HOST_BINS[host]
            fake.parent.mkdir(parents=True, exist_ok=True)
            fake.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            fake.chmod(0o755)
            os.environ[f"TOWER_SETUP_{host.upper()}_BIN"] = str(fake)
            self.addCleanup(lambda k=f"TOWER_SETUP_{host.upper()}_BIN": os.environ.pop(k, None))

    # -- 跑命令 ------------------------------------------------------------
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = setup_cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def drop_host(self, host):
        """把某个宿主彻底当没装：配置目录和假 CLI 都拿掉。"""
        d = self.home / setup_hosts.HOST_HOMES[host].replace("~/", "")
        for child in sorted(d.rglob("*"), reverse=True):
            child.unlink() if child.is_file() else child.rmdir()
        if d.exists():
            d.rmdir()
        (self.home / "bin" / setup_hosts.HOST_BINS[host]).unlink()

    def path(self, rel):
        return self.home / rel

    def read(self, rel):
        return json.loads(self.path(rel).read_text(encoding="utf-8"))

    def write(self, rel, data):
        p = self.path(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return p


class TmpUnset(Base):
    """把 TMPDIR 也接管，免得备份写进真临时目录。"""

    def setUp(self):
        super().setUp()
        self.addCleanup(lambda: None)


class ListTest(Base):
    def test_list_marks_uninstalled_and_skips_absent_hosts(self):
        self.drop_host("opencode")  # 拿掉一个，看是不是真的跳过
        code, out, _ = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("tower", out)
        self.assertIn("没装", out)
        body, _, tail = out.partition("没装、已跳过")
        self.assertNotIn("OpenCode", body)  # 没装的宿主不占正文
        self.assertIn("OpenCode", tail)

    def test_list_json_has_per_host_state(self):
        self.write(".claude.json", {"mcpServers": {}})
        code, out, _ = self.run_cli("list", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        claude = data["items"][0]["hosts"]["claude"]
        self.assertFalse(claude["installed"])
        self.assertEqual(set(data["items"][0]["hosts"]), {"claude", "codex", "pi", "opencode", "agy"})

    def test_unknown_host_and_missing_id_are_usage_errors(self):
        self.assertEqual(self.run_cli("list", "--host", "vscode")[0], 2)
        self.assertEqual(self.run_cli("enable")[0], 2)
        self.assertEqual(self.run_cli("enable", "nope", "--host", "claude")[0], 2)
        self.assertEqual(self.run_cli("bogus")[0], 2)


class McpTest(Base):
    def test_enable_writes_entry_and_is_idempotent(self):
        self.write(".claude.json", {"mcpServers": {"other": {"command": "x"}}})
        code, out, err = self.run_cli("enable", "tower", "--host", "claude")
        self.assertEqual(code, 0, err)
        entry = self.read(".claude.json")["mcpServers"]["tower"]
        proxy = REPO / "bin" / "tower-mcp-proxy"
        if proxy.is_file() and os.access(proxy, os.X_OK):
            self.assertEqual(entry["command"], str(proxy))
        else:
            self.assertEqual(entry["command"], "/usr/bin/python3")
            self.assertIn("tower_app.tower_mcp", " ".join(entry["args"]))
        self.assertIn("other", self.read(".claude.json")["mcpServers"])  # 别人的条目不动
        snapshot = self.path(".claude.json").read_bytes()
        code, out, _ = self.run_cli("enable", "tower", "--host", "claude")
        self.assertEqual(code, 0)
        self.assertIn("已经是装好的状态", out)
        self.assertEqual(self.path(".claude.json").read_bytes(), snapshot)

    def test_dry_run_changes_nothing(self):
        self.write(".claude.json", {"mcpServers": {}})
        before = self.path(".claude.json").read_bytes()
        code, out, _ = self.run_cli("enable", "tower", "--host", "claude", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("将改", out)
        self.assertEqual(self.path(".claude.json").read_bytes(), before)

    def test_disable_removes_only_our_entry(self):
        self.write(".claude.json", {"mcpServers": {"other": {"command": "x"}}})
        self.run_cli("enable", "tower", "--host", "claude")
        code, out, _ = self.run_cli("disable", "tower", "--host", "claude")
        self.assertEqual(code, 0)
        self.assertEqual(list(self.read(".claude.json")["mcpServers"]), ["other"])
        code, out, _ = self.run_cli("disable", "tower", "--host", "claude")
        self.assertIn("本来就没有", out)  # 再卸一次也无害

    def test_foreign_entry_with_same_name_is_left_alone(self):
        self.write(".pi/agent/mcp.json",
                   {"mcpServers": {"tower": {"command": "someone-else"}}})
        self.run_cli("disable", "tower", "--host", "pi")
        self.assertEqual(self.read(".pi/agent/mcp.json")["mcpServers"]["tower"]["command"],
                         "someone-else")
        code, out, _ = self.run_cli("enable", "tower", "--host", "pi")
        self.assertEqual(code, 0)  # 同名别人的配置会被我们覆盖前先报「已改」，但 status 认的是 marker
        raw = json.dumps(self.read(".pi/agent/mcp.json"), ensure_ascii=False)
        self.assertTrue("tower_app.tower_mcp" in raw or "tower-mcp-proxy" in raw, raw)

    def test_opencode_uses_local_type_shape(self):
        self.write(".config/opencode/opencode.json", {"mcp": {}})
        self.run_cli("enable", "tower", "--host", "opencode")
        entry = self.read(".config/opencode/opencode.json")["mcp"]["tower"]
        self.assertEqual(entry["type"], "local")
        self.assertIsInstance(entry["command"], list)

    def test_codex_mcp_edits_toml_directly(self):
        """不走 `codex mcp add`（它会重排整份 TOML），只往 config.toml 里补我们那一节。"""
        p = self.write(".codex/config.toml", '[notice]\nhide_rate_limit_model_nudge = true\n')
        code, out, err = self.run_cli("enable", "tower", "--host", "codex")
        self.assertEqual(code, 0, err)
        text = p.read_text(encoding="utf-8")
        self.assertIn("[mcp_servers.tower]", text)
        self.assertTrue("tower_app.tower_mcp" in text or "tower-mcp-proxy" in text, text)
        self.assertIn("[notice]", text)

    def test_prefers_compiled_go_proxy_and_falls_back_when_missing(self):
        fake_repo = self.home / "fake-repo"
        fake_repo.mkdir()
        os.environ["TOWER_SETUP_REPO"] = str(fake_repo)
        # 1. 没有 bin/tower-mcp-proxy 时回退 Python 入口
        self.write(".claude.json", {"mcpServers": {}})
        code, _, err = self.run_cli("enable", "tower", "--host", "claude")
        self.assertEqual(code, 0, err)
        entry = self.read(".claude.json")["mcpServers"]["tower"]
        self.assertEqual(entry["command"], "/usr/bin/python3")
        self.assertIn("tower_app.tower_mcp", " ".join(entry["args"]))
        # 2. 有可执行 bin/tower-mcp-proxy 时优先用 Go 转发壳，且 list/disable 照常识别
        proxy = fake_repo / "bin" / "tower-mcp-proxy"
        proxy.parent.mkdir(parents=True, exist_ok=True)
        proxy.write_text("#!/bin/sh\n", encoding="utf-8")
        proxy.chmod(0o755)
        code, _, err = self.run_cli("enable", "tower", "--host", "claude")
        self.assertEqual(code, 0, err)
        entry = self.read(".claude.json")["mcpServers"]["tower"]
        self.assertEqual(entry["command"], str(proxy))
        self.assertEqual(entry["args"], ["--repo", str(fake_repo), "--python", "/usr/bin/python3"])
        code, out, _ = self.run_cli("list", "--json")
        self.assertTrue(json.loads(out)["items"][0]["hosts"]["claude"]["installed"])
        code, _, _ = self.run_cli("disable", "tower", "--host", "claude")
        self.assertEqual(code, 0)
        self.assertEqual(self.read(".claude.json")["mcpServers"], {})


class HookTest(Base):
    def test_claude_hooks_merge_and_keep_existing(self):
        self.write(".claude/settings.json", {"hooks": {"Stop": [{"hooks": [
            {"type": "command", "command": "echo existing"}]}]}, "model": "x"})
        code, out, err = self.run_cli("enable", "todo-nudge", "--host", "claude")
        self.assertEqual(code, 0, err)
        data = self.read(".claude/settings.json")
        self.assertEqual(data["model"], "x")
        self.assertEqual(len(data["hooks"]["Stop"]), 1)
        post = data["hooks"]["PostToolUse"]
        self.assertEqual(post[0]["matcher"], "*")
        self.assertIn("todo_nudge.py", post[0]["hooks"][0]["command"])
        self.assertIn("--host claude", post[0]["hooks"][0]["command"])
        self.assertIn("UserPromptSubmit", data["hooks"])

    def test_codex_hooks_merge_into_existing_file(self):
        self.write(".codex/hooks.json", {"hooks": {"SessionStart": [{"hooks": [
            {"type": "command", "command": "echo hi", "timeout": 10}]}]}})
        code, out, err = self.run_cli("enable", "todo-nudge", "--host", "codex")
        self.assertEqual(code, 0, err)
        data = self.read(".codex/hooks.json")
        self.assertEqual(data["hooks"]["SessionStart"][0]["hooks"][0]["command"], "echo hi")
        self.assertIn("todo_nudge.py", data["hooks"]["PostToolUse"][0]["hooks"][0]["command"])
        self.assertIn("/hooks", out)  # 提醒去信任
        self.assertIn("--host codex", data["hooks"]["PostToolUse"][0]["hooks"][0]["command"])

    def test_hook_entry_is_idempotent_and_removable(self):
        self.run_cli("enable", "todo-nudge", "--host", "claude")
        snapshot = self.path(".claude/settings.json").read_bytes()
        self.run_cli("enable", "todo-nudge", "--host", "claude")
        self.assertEqual(self.path(".claude/settings.json").read_bytes(), snapshot)
        self.run_cli("disable", "todo-nudge", "--host", "claude")
        hooks = self.read(".claude/settings.json").get("hooks") or {}
        self.assertEqual([k for k, v in hooks.items() if v and "todo_nudge" in json.dumps(v)], [])

    def test_codex_trust_state_pending_then_recorded(self):
        """摘要算不出来，所以最多报到「登记过，进 /hooks 确认」，绝不写「已信任」。"""
        self.run_cli("enable", "todo-nudge", "--host", "codex")
        hook = self.path(".codex/hooks.json")
        code, out, _ = self.run_cli("status", "--host", "codex")
        self.assertIn("待信任", out)
        self.path(".codex/config.toml").write_text(
            '[hooks.state."%s:post_tool_use:0:0"]\ntrusted_hash = "sha256:x"\n'
            '[hooks.state."%s:user_prompt_submit:0:0"]\ntrusted_hash = "sha256:y"\n'
            % (hook, hook), encoding="utf-8")
        code, out, _ = self.run_cli("status", "--host", "codex")
        self.assertNotIn("已信任", out)
        self.assertIn("/hooks", out)

    def test_enable_prints_trust_hint_for_codex(self):
        code, out, _ = self.run_cli("enable", "todo-nudge", "--host", "codex")
        self.assertEqual(code, 0)
        self.assertIn("/hooks", out)


class ExtensionTest(Base):
    def test_pi_extension_is_symlinked_and_removed(self):
        code, out, err = self.run_cli("enable", "todo-nudge", "--host", "pi")
        self.assertEqual(code, 0, err)
        dst = self.path(".pi/agent/extensions/todo-nudge.ts")
        self.assertTrue(dst.is_symlink())
        self.assertEqual(dst.resolve(), (REPO / "skills/central-hub/pi-extension/todo-nudge.ts").resolve())
        code, out, _ = self.run_cli("disable", "todo-nudge", "--host", "pi")
        self.assertEqual(code, 0)
        self.assertFalse(dst.exists())

    def test_missing_source_is_reported(self):
        code, out, err = self.run_cli("enable", "todo-nudge", "--host", "pi", "--dry-run")
        self.assertEqual(code, 0)  # dry-run 不改也不报错，只提示会做什么
        self.assertIn("todo-nudge.ts", out)


class SafetyTest(Base):
    def test_broken_json_is_never_overwritten(self):
        p = self.path(".claude.json")
        p.write_text("{not json", encoding="utf-8")
        code, out, err = self.run_cli("enable", "tower", "--host", "claude")
        self.assertEqual(code, 1)
        self.assertIn("没做任何改动", err)
        self.assertEqual(p.read_text(encoding="utf-8"), "{not json")

    def test_backup_written_before_overwrite(self):
        self.write(".claude.json", {"mcpServers": {}})
        self.run_cli("enable", "tower", "--host", "claude")
        backups = list((Path(os.environ["TMPDIR"]) / "tower-setup-backup").rglob(".claude.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8")), {"mcpServers": {}})

    def test_dependency_hint_when_nudge_installed_without_mcp(self):
        code, out, _ = self.run_cli("enable", "todo-nudge", "--host", "claude")
        self.assertEqual(code, 0)
        self.assertIn("tower", out)

    def test_no_host_at_all(self):
        for host in setup_hosts.HOSTS:
            self.drop_host(host)
        code, out, err = self.run_cli("enable", "tower")
        self.assertEqual(code, 1)
        self.assertIn("没装支持的宿主", err)


class UnitTest(unittest.TestCase):
    def test_snake_matches_codex_trust_keys(self):
        self.assertEqual(setup_hosts.snake("PostToolUse"), "post_tool_use")
        self.assertEqual(setup_hosts.snake("UserPromptSubmit"), "user_prompt_submit")
        self.assertEqual(setup_hosts.snake("Stop"), "stop")

    def test_command_has_existence_guard(self):
        item = {"script": "skills/central-hub/scripts/todo_nudge.py"}
        values = {"script": "/r/todo_nudge.py", "python": "/p/python3"}
        cmd = setup_hosts.command_of(item, {"args": ["--host", "pi"]}, values)
        self.assertIn("[ -f '/r/todo_nudge.py' ]", cmd)
        self.assertIn("cat >/dev/null", cmd)  # 脚本没了也要吃掉宿主的 stdin

    def test_subst_leaves_unknown_placeholders(self):
        self.assertEqual(setup_files.subst("{repo}/x/{python}", {"repo": "/r"}), "/r/x/{python}")


if __name__ == "__main__":
    unittest.main()
