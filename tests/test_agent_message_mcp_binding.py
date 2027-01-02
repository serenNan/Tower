"""MCP 启动身份解析与可选依赖隔离；不查询真实 Herdr。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from tower_app.mcp_identity import resolve_session


class TestSessionBinding(unittest.TestCase):
    def test_explicit_session_does_not_query_pane(self):
        transport = Mock()
        self.assertEqual(resolve_session("real-sid", transport, "w1:p1", parent_pid=0), "real-sid")
        transport.snapshot.assert_not_called()

    def test_inherited_pane_matches_only_one_live_session(self):
        transport = Mock()
        transport.snapshot.return_value = [
            dict(session_id="other", pane="w1:p2", runtime="claude"),
            dict(session_id="real-sid", pane="w1:p1", runtime="codex"),
        ]
        self.assertEqual(resolve_session(None, transport, "w1:p1", parent_pid=0), "real-sid")

    def test_agy_binds_via_herdr_pane(self):
        transport = Mock()
        transport.snapshot.return_value = [dict(session_id="agy-sid", pane="w1:p3", runtime="agy")]
        self.assertEqual(resolve_session(None, transport, "w1:p3", parent_pid=0), "agy-sid")

    def test_unavailable_or_reused_or_unknown_pane_is_rejected(self):
        transport = Mock()
        for rows in (None, [], [dict(session_id="a", pane="w1:p1", runtime="codex"),
                                dict(session_id="b", pane="w1:p1", runtime="opencode")]):
            with self.subTest(rows=rows):
                transport.snapshot.return_value = rows
                with self.assertRaises(ValueError):
                    resolve_session(None, transport, "w1:p1", parent_pid=0)

    def test_no_binding_does_not_query_transport(self):
        transport = Mock()
        with self.assertRaises(ValueError):
            resolve_session(None, transport, None, parent_pid=0)
        transport.snapshot.assert_not_called()

    def test_parent_opencode_session_id_is_used_without_pane(self):
        transport = Mock()
        with patch("tower_app.mcp_identity._ps_command",
                   side_effect=self._parent_chain("opencode -s ses_parent 1", 1)):
            self.assertEqual(resolve_session(None, transport, None, parent_pid=42), "ses_parent")
        transport.snapshot.assert_not_called()

    def test_parent_session_wins_over_pane_lookup(self):
        transport = Mock()
        with patch("tower_app.mcp_identity._ps_command",
                   side_effect=self._parent_chain("opencode --session ses_cx 1", 1)):
            self.assertEqual(resolve_session(None, transport, "w1:p1", parent_pid=42), "ses_cx")
        transport.snapshot.assert_not_called()

    def test_codex_sandbox_flag_is_not_a_session_id(self):
        transport = Mock()
        transport.snapshot.return_value = [dict(session_id="real-sid", pane="w1:p1", runtime="codex")]
        for argv in ("codex -s workspace-write -p wb-deepseek", "codex --session workspace-write",
                     "codex resume --last", "opencode -s workspace-write",
                     "codex resume 019a2b3c-4d5e-7f80-9a1b-2c3d4e5f6a7b"):  # /new 后旧 id 会过期，按 pane 查
            with self.subTest(argv=argv), patch("tower_app.mcp_identity._ps_command",
                                                side_effect=self._parent_chain(argv, 1)):
                self.assertEqual(resolve_session(None, transport, "w1:p1", parent_pid=42), "real-sid")


    def test_missing_parent_session_falls_back_to_pane(self):
        transport = Mock()
        transport.snapshot.return_value = [
            dict(session_id="real-sid", pane="w1:p1", runtime="opencode")]
        with patch("tower_app.mcp_identity._ps_command",
                   side_effect=self._parent_chain("/bin/zsh 1", 1)):
            self.assertEqual(resolve_session(None, transport, "w1:p1", parent_pid=42), "real-sid")

    def test_dangling_session_flag_is_not_used_as_identity(self):
        transport = Mock()
        with patch("tower_app.mcp_identity._ps_command",
                   side_effect=self._parent_chain("opencode -s --help 1", 1)):
            with self.assertRaises(ValueError):
                resolve_session(None, transport, None, parent_pid=42)
        transport.snapshot.assert_not_called()

    def test_non_host_parent_cannot_spoof_session(self):
        transport = Mock()
        with patch("tower_app.mcp_identity._ps_command",
                   side_effect=self._parent_chain("/bin/sh -c opencode -s ses_victim 1", 1)):
            with self.assertRaises(ValueError):
                resolve_session(None, transport, None, parent_pid=42)
        transport.snapshot.assert_not_called()

    def test_host_without_session_flag_is_rejected(self):
        transport = Mock()
        with patch("tower_app.mcp_identity._ps_command",
                   side_effect=self._parent_chain("opencode --model x 1", 1)):
            with self.assertRaises(ValueError):
                resolve_session(None, transport, None, parent_pid=42)
        transport.snapshot.assert_not_called()

    def test_real_ps_resolves_current_host_chain(self):
        from tower_app.agent_message_mcp import parent_session_id
        value = parent_session_id(os.getppid())
        self.assertTrue(value is None or isinstance(value, str))

    @staticmethod
    def _parent_chain(first, then_ppid):
        return lambda pid: (f"{then_ppid} {first}" if pid == 42 else "")

    def test_core_and_entry_import_do_not_load_sdk(self):
        source = ("import sys; from tower_app import agent_message_mcp; from tower_plugins.messages import "
                  "service as agent_messages, store as agent_message_store, transport as agent_message_transport; "
                  "assert not any(k == 'mcp' or k.startswith('mcp.') for k in sys.modules)")
        result = subprocess.run([sys.executable, "-c", source], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_unbound_service_resolves_identity_at_call_time(self):
        from tower_plugins.messages.store import Store
        from tower_plugins.messages.service import MessageService
        from tests.agent_message_fakes import FakeTransport
        answers = [ValueError("HERDR_PANE_ID 未匹配唯一真实会话"), "s-codex"]

        def resolver():
            value = answers.pop(0)
            if isinstance(value, Exception):
                raise value
            return value
        with tempfile.TemporaryDirectory() as tmp:
            service = MessageService(None, Store(Path(tmp) / "m.sqlite3"), FakeTransport(),
                                     resolver=resolver)
            with self.assertRaisesRegex(PermissionError, "TOWER_AGENT_SESSION") as caught:
                service.list_agents()
            self.assertIn("HERDR_PANE_ID 未匹配", str(caught.exception))
            self.assertIn("怎么办", str(caught.exception))
            self.assertTrue(service.list_agents())
            self.assertEqual(service.session_id, "s-codex")
            self.assertEqual(answers, [])

    def test_cli_missing_binding_still_starts_server(self):
        from tower_app import mcp_identity
        from tower_plugins.messages import mcp_entry as entry
        env = {k: v for k, v in os.environ.items() if k not in ("HERDR_PANE_ID", "TOWER_AGENT_SESSION")}
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, env, clear=True), \
                patch.object(mcp_identity, "parent_session_id", return_value=None), \
                patch.object(entry, "host_pane_id", return_value=None), \
                patch.object(entry, "create_server") as create:
            self.assertEqual(entry.main(["--db", str(Path(tmp) / "m.sqlite3")]), 0)
            create.return_value.run.assert_called_once_with(transport="stdio")
            service = create.call_args.args[0]
            with self.assertRaisesRegex(PermissionError, "--session"):
                service.get_inbox()

    def test_cli_explicit_empty_session_still_rejected(self):
        with self.assertRaises(SystemExit) as caught, patch("sys.stderr"):
            __import__("tower_app.agent_message_mcp", fromlist=["main"]).main(["--session", " "])
        self.assertEqual(caught.exception.code, 2)

    @staticmethod
    def _fake_ps(rows):
        """rows: pid -> (ppid, argv, env)；返回 (ps_argv stub, ps_env stub)，env 拼成 ps eww 真实样子。"""
        def ps_argv(pid):
            if pid not in rows:
                return None
            return rows[pid][0], rows[pid][1]
        def ps_env(pid):
            if pid not in rows:
                return None
            _, argv, env = rows[pid]
            return argv + (" " + env if env else "")
        return ps_argv, ps_env

    def test_host_pane_id_read_from_host_env(self):
        from tower_app.agent_message_mcp import host_pane_id
        argv, env = self._fake_ps({
            42: (1, "codex -m gpt-6.1-sol", "PATH=/usr/bin HERDR_PANE_ID=w2M:pHN HERDR_ENV=1"),
        })
        with patch("tower_app.mcp_identity._ps_argv", side_effect=argv), \
                patch("tower_app.mcp_identity._ps_env", side_effect=env):
            self.assertEqual(host_pane_id(42), "w2M:pHN")

    def test_host_pane_id_none_when_host_env_lacks_pane(self):
        from tower_app.agent_message_mcp import host_pane_id
        argv, env = self._fake_ps({42: (1, "codex -m gpt-6.1-sol", "PATH=/usr/bin")})
        with patch("tower_app.mcp_identity._ps_argv", side_effect=argv), \
                patch("tower_app.mcp_identity._ps_env", side_effect=env):
            self.assertIsNone(host_pane_id(42))

    def test_host_pane_id_ignores_pane_spoofed_in_argv(self):
        from tower_app.agent_message_mcp import host_pane_id
        argv, env = self._fake_ps({
            42: (1, "codex HERDR_PANE_ID=w1:victim", "PATH=/usr/bin"),
        })
        with patch("tower_app.mcp_identity._ps_argv", side_effect=argv), \
                patch("tower_app.mcp_identity._ps_env", side_effect=env):
            self.assertIsNone(host_pane_id(42))

    def test_host_pane_id_skips_non_host_parents(self):
        from tower_app.agent_message_mcp import host_pane_id
        argv, env = self._fake_ps({
            42: (9, "/bin/zsh", "HERDR_PANE_ID=w1:fake"),
            9: (1, "codex", "HERDR_PANE_ID=w2M:pHN"),
        })
        with patch("tower_app.mcp_identity._ps_argv", side_effect=argv), \
                patch("tower_app.mcp_identity._ps_env", side_effect=env):
            self.assertEqual(host_pane_id(42), "w2M:pHN")

    def test_host_pane_id_reads_claude_host(self):
        from tower_app.agent_message_mcp import host_pane_id
        argv, env = self._fake_ps({
            42: (1, "claude --model sonnet --effort high", "PATH=/usr/bin HERDR_PANE_ID=w3M:pD1"),
        })
        with patch("tower_app.mcp_identity._ps_argv", side_effect=argv), \
                patch("tower_app.mcp_identity._ps_env", side_effect=env):
            self.assertEqual(host_pane_id(42), "w3M:pD1")

    def test_host_pane_id_none_when_argv_misaligned(self):
        from tower_app.agent_message_mcp import host_pane_id
        with patch("tower_app.mcp_identity._ps_argv",
                   side_effect=lambda pid: (1, "codex -m x") if pid == 42 else None), \
                patch("tower_app.mcp_identity._ps_env",
                      side_effect=lambda pid: "codex  -m x HERDR_PANE_ID=w1:victim" if pid == 42 else None):
            self.assertIsNone(host_pane_id(42))

    def test_host_pane_id_does_not_walk_past_host_without_pane(self):
        from tower_app.agent_message_mcp import host_pane_id
        argv, env = self._fake_ps({
            42: (9, "codex -m x", "PATH=/usr/bin"),
            9: (1, "codex -m y", "HERDR_PANE_ID=w2M:pHN"),
        })
        with patch("tower_app.mcp_identity._ps_argv", side_effect=argv), \
                patch("tower_app.mcp_identity._ps_env", side_effect=env):
            self.assertIsNone(host_pane_id(42))

    def test_ps_env_skips_ps_header_line(self):
        from tower_app import mcp_identity as entry
        fake = Mock(stdout="  PID   TT  STAT      TIME COMMAND\n"
                            "  42   ??  Ss     0:01.23 codex -m x PATH=/usr/bin HERDR_PANE_ID=w9:p9\n")
        with patch("tower_app.mcp_identity.subprocess.run",
                   return_value=fake):
            self.assertEqual(entry._ps_env(42),
                             "codex -m x PATH=/usr/bin HERDR_PANE_ID=w9:p9")

    def test_resolve_session_uses_supplied_host_pane(self):
        transport = Mock()
        transport.snapshot.return_value = [
            dict(session_id="real-sid", pane="w2M:pHN", runtime="codex")]
        with patch("tower_app.mcp_identity._ps_command", return_value=""):
            self.assertEqual(
                resolve_session(None, transport, "w2M:pHN", parent_pid=0), "real-sid")
