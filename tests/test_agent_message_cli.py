"""Claude 命令行入口：转调 MessageService；herdr 发现与投递全部用假适配。"""
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_app import agent_message_cli as cli
from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService
from tests.test_agent_messages import Transport


def pane_row(pane, sid, runtime):
    return dict(pane=pane, session_id=sid, runtime=runtime, name=pane, status="idle",
                terminal_id="term-" + pane, workspace_id="w", tab_id="t")


class TestMessageCli(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"TOWER_MSG_LEGACY": "1"}))
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = str(Path(tmp) / "m.sqlite3")
        self.store = Store(self.db)
        self.transport = Transport()

    def run_cli(self, sid, *argv):
        out, err = io.StringIO(), io.StringIO()
        service = MessageService(sid, self.store, self.transport)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv), service=service)
        return code, (json.loads(out.getvalue()) if out.getvalue() else None), err.getvalue()

    def test_send_reply_inbox_status_roundtrip(self):
        code, sent, _ = self.run_cli("cl", "send", "Codex", "hello", "--key", "k1")
        self.assertEqual((code, sent["recipient"], sent["delivery"]), (0, "cx", "submitted"))
        _, again, _ = self.run_cli("cl", "send", "Codex", "hello", "--key", "k1")
        self.assertEqual((again["id"], len(self.transport.sent)), (sent["id"], 1))
        _, reply, _ = self.run_cli("cx", "reply", sent["id"], "back")
        self.assertEqual((reply["recipient"], reply["thread_id"]), ("cl", sent["thread_id"]))
        self.assertEqual(self.run_cli("cl", "inbox")[1], [])
        _, inbox, _ = self.run_cli("cl", "inbox", "--include-delivered")
        self.assertEqual([m["text"] for m in inbox], ["back"])
        _, status, _ = self.run_cli("cl", "status", reply["id"])
        self.assertTrue(status["read_at"])
        self.assertTrue(self.run_cli("cl", "ack", reply["id"])[1]["ack_at"])

    def test_send_direct_by_default_outputs_same_json_shape(self):
        """命令行 send 默认也直发：退出码 0，JSON 字段不变（auto_notify 依赖 id/delivery）。"""
        self.enterContext(patch.dict(os.environ, {}))
        os.environ.pop("TOWER_MSG_LEGACY", None)  # 测「没设开关也直发」，不是设成 0
        with patch("tower_plugins.messages.service.deliver", return_value=(True, "")) as deliver:
            code, sent, _ = self.run_cli("cl", "send", "Codex", "hello", "--key", "k1")
        self.assertEqual((code, sent["recipient"], sent["delivery"]), (0, "cx", "submitted"))
        self.assertTrue(sent["id"])
        self.assertEqual(deliver.call_args.args, ("p2", "p3", "Claude", "hello"))
        self.assertEqual(self.transport.sent, [])  # 不走投递桥

    def test_list_only_online_and_claude_to_claude_rejected(self):
        self.run_cli("cl", "list")
        self.transport.rows = [r for r in self.transport.rows if r["session_id"] != "oc"]
        _, online, _ = self.run_cli("cl", "list")
        self.assertEqual({a["session_id"] for a in online}, {"cx", "cl", "cl2"})
        code, _, err = self.run_cli("cl", "send", "Claude2", "no", "--key", "k2")
        self.assertEqual(code, 2)
        self.assertIn("SendMessage", err)

    def test_set_pane_parent_default_and_parent_pane(self):
        self.transport.rows = [pane_row("p", "cl", "claude"), pane_row("c", None, "codex"),
                               pane_row("q", "cx", "codex")]
        _, row, _ = self.run_cli("cl", "set-pane-parent", "c")
        self.assertEqual((row["child_pane"], row["parent_session"]), ("c", "cl"))
        code, _, err = self.run_cli("cl", "set-pane-parent", "c", "--parent-pane", "nope")
        self.assertEqual(code, 2)
        self.assertIn("nope", err)
        code, _, err = self.run_cli("cl", "set-pane-parent", "q", "--parent-pane", "q")
        self.assertEqual(code, 2)

    def test_identity_resolved_from_herdr_pane_or_clear_error(self):
        env = {k: v for k, v in os.environ.items() if k not in ("HERDR_PANE_ID", "TOWER_AGENT_SESSION")}
        transport = self.transport
        with patch.dict(os.environ, {**env, "HERDR_PANE_ID": "p3"}, clear=True), \
                patch("tower_plugins.messages.transport.Transport", return_value=transport), \
                patch("tower_app.agent_message_mcp.parent_session_id", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["--db", self.db, "send", "Codex", "via pane", "--key", "k"]), 0)
        self.assertEqual(json.loads(out.getvalue())["sender"], "cl")
        with patch.dict(os.environ, env, clear=True), \
                patch("tower_plugins.messages.transport.Transport", return_value=transport), \
                patch("tower_app.mcp_identity.parent_session_id", return_value=None), \
                patch("tower_app.mcp_identity.host_pane_id", return_value=None), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["--db", self.db, "inbox"]), 2)
        self.assertIn("怎么办", err.getvalue())

    def test_placeholder_pane_env_falls_back_to_host_pane_id(self):
        env = {k: v for k, v in os.environ.items() if k not in ("HERDR_PANE_ID", "TOWER_AGENT_SESSION")}
        self.transport.rows = [pane_row("p3", "cl", "agy"), pane_row("c", None, "pi")]
        with patch.dict(os.environ, {**env, "HERDR_PANE_ID": "${HERDR_PANE_ID}"}, clear=True), \
                patch("tower_plugins.messages.transport.Transport", return_value=self.transport), \
                patch("tower_app.mcp_identity.parent_session_id", return_value=None), \
                patch("tower_app.mcp_identity.host_pane_id", return_value="p3"), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["--db", self.db, "set-pane-parent", "c"]), 0)
        self.assertEqual(json.loads(out.getvalue())["parent_session"], "cl")



class CountingTransport(Transport):
    def __init__(self, rows):
        super().__init__()
        self.rows = rows
        self.snaps = 0
        self.fail = False

    def snapshot(self):
        self.snaps += 1
        return None if self.fail else self.rows


class TestSetPaneParentDiscovery(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"TOWER_MSG_LEGACY": "1"}))
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = str(Path(tmp) / "m.sqlite3")

    def run_default(self, transport, *argv):
        env = {k: v for k, v in os.environ.items() if k not in ("HERDR_PANE_ID", "TOWER_AGENT_SESSION")}
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {**env, "HERDR_PANE_ID": "p"}, clear=True), \
                patch("tower_app.agent_message_mcp.parent_session_id", return_value=None), \
                patch("tower_plugins.messages.transport.Transport",
                      return_value=transport), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--db", self.db, *argv])
        return code, out.getvalue(), err.getvalue()

    def rows(self, parent_sid="cl"):
        return [pane_row("p", parent_sid, "claude"), pane_row("c", None, "codex"),
                pane_row("q", "cx", "codex")]

    def test_default_success_discovers_once(self):
        transport = CountingTransport(self.rows())
        code, out, err = self.run_default(transport, "set-pane-parent", "c")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["parent_session"], "cl")
        self.assertEqual(transport.snaps, 1)

    def test_discovery_failure_reported_and_not_retried(self):
        transport = CountingTransport(self.rows())
        transport.fail = True
        code, _, err = self.run_default(transport, "set-pane-parent", "c")
        self.assertEqual(code, 2)
        self.assertIn("发现", err)
        self.assertEqual(transport.snaps, 1)

    def test_duplicate_pane_or_missing_match_rejected_without_second_discovery(self):
        cases = {
            "dup_pane": [pane_row("p", "cl", "claude"), pane_row("p", "cx", "codex"),
                         pane_row("c", None, "codex")],
            "dup_sid": [pane_row("p", "cl", "claude"), pane_row("p2", "cl", "claude"),
                        pane_row("c", None, "codex")],
            "no_match": [pane_row("x", "cl", "claude"), pane_row("c", None, "codex")],
        }
        for name, rows in cases.items():
            with self.subTest(name=name):
                transport = CountingTransport(rows)
                code, out, _ = self.run_default(transport, "set-pane-parent", "c")
                self.assertEqual((code, out), (2, ""))
                self.assertEqual(transport.snaps, 1)

    def test_explicit_parent_pane_still_reverifies(self):
        transport = CountingTransport(self.rows())
        code, out, err = self.run_default(transport, "set-pane-parent", "c", "--parent-pane", "p")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["parent_session"], "cl")
        self.assertEqual(transport.snaps, 3)

    def test_next_call_refreshes_and_rebinds(self):
        transport = CountingTransport(self.rows("cl"))
        code, out, _ = self.run_default(transport, "set-pane-parent", "c")
        self.assertEqual((code, json.loads(out)["parent_session"]), (0, "cl"))
        self.assertEqual(transport.snaps, 1)
        transport.rows = [pane_row("p", "cl9", "claude"), pane_row("c2", None, "codex")]
        transport.snaps = 0
        code, out, _ = self.run_default(transport, "set-pane-parent", "c2")
        self.assertEqual((code, json.loads(out)["parent_session"]), (0, "cl9"))
        self.assertEqual(transport.snaps, 1)


if __name__ == "__main__":
    unittest.main()
