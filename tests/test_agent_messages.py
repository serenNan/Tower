"""跨客户端消息业务：使用可控发现/投递，永不接触真实 Herdr。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService


class Transport:
    def __init__(self):
        self.rows = [
            {"session_id": "oc", "name": "OpenCode", "runtime": "opencode", "pane": "p1", "status": "idle"},
            {"session_id": "cx", "name": "Codex", "runtime": "codex", "pane": "p2", "status": "working"},
            {"session_id": "cl", "name": "Claude", "runtime": "claude", "pane": "p3", "status": "idle"},
            {"session_id": "cl2", "name": "Claude2", "runtime": "claude", "pane": "p4", "status": "idle"},
        ]
        self.sent = []
        self.result = {"status": "submitted", "detail": "harness accepted"}

    def snapshot(self):
        return self.rows

    def deliver(self, recipient, text):
        self.sent.append((recipient.copy(), text))
        return self.result


class TestAgentMessages(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"TOWER_MSG_LEGACY": "1"}))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "messages.sqlite3"
        self.transport = Transport()
        self.store = Store(self.path)
        self.oc = MessageService("oc", self.store, self.transport)
        self.cx = MessageService("cx", self.store, self.transport)
        self.cl = MessageService("cl", self.store, self.transport)

    def test_register_rejects_command_prefix_alias(self):
        for name in ("/x", "!x", "  /x"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.oc.register_agent(name)

    def test_opencode_codex_roundtrip_same_thread_and_explicit_ack(self):
        self.oc.register_agent("worker-oc")
        self.cx.register_agent("worker-codex")
        first = self.oc.send_message("worker-codex", "nonce-oc", "oc-1")
        self.assertEqual(self.cx.get_inbox(mark_read=False), [])  # 已注入终端，默认不重复返回
        inbox = self.cx.get_inbox(include_delivered=True)
        self.assertEqual(inbox[0]["text"], "nonce-oc")
        self.assertEqual(first["delivery"], "submitted")
        self.assertIsNone(inbox[0]["ack_at"])
        ack = self.cx.acknowledge_message(first["id"])
        self.assertIsNotNone(ack["ack_at"])
        reply = self.cx.reply_message(first["id"], "nonce-cx", "cx-1")
        self.assertEqual(reply["thread_id"], first["thread_id"])
        self.assertEqual(reply["recipient"], "oc")
        self.assertEqual(self.oc.get_inbox(include_delivered=True)[0]["id"], reply["id"])
        self.assertIn("发来消息：", self.transport.sent[0][1])

    def test_codex_opencode_independent_send_and_reply(self):
        first = self.cx.send_message("OpenCode", "cx-start", "cx-start")
        reply = self.oc.reply_message(first["id"], "oc-reply", "oc-reply")
        self.assertEqual(self.cx.get_inbox(include_delivered=True)[0]["text"], "oc-reply")
        self.assertEqual(reply["reply_to"], first["id"])

    def test_claude_to_claude_rejected_before_message_or_delivery(self):
        with self.assertRaisesRegex(ValueError, "SendMessage"):
            self.cl.send_message("Claude2", "do not reroute", "cl-1")
        self.assertEqual(self.store.inbox("cl2", 10, False), [])
        self.assertEqual(self.transport.sent, [])
        row = self.cl.send_message("Codex", "cross client", "cl-2")
        self.assertEqual(row["delivery"], "submitted")

    def test_duplicate_key_does_not_retry_unknown_delivery(self):
        self.transport.result = {"status": "unknown", "detail": "timeout"}
        first = self.oc.send_message("cx", "once", "key")
        second = self.oc.send_message("cx", "once", "key")
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["delivery"], "unknown")
        self.assertEqual(len(self.transport.sent), 1)
        with self.assertRaises(ValueError):
            self.oc.send_message("cx", "changed", "key")

    def test_offline_registered_recipient_queues_and_snapshot_failure_preserves_inbox(self):
        self.cx.register_agent("worker-codex")
        self.transport.rows = [r for r in self.transport.rows if r["session_id"] != "cx"]
        row = self.oc.send_message("worker-codex", "offline", "offline")
        self.assertEqual(row["delivery"], "queued")
        self.assertEqual(self.transport.sent, [])
        self.transport.rows = None
        self.assertEqual(self.cx.get_inbox()[0]["text"], "offline")
        with self.assertRaises(ValueError):
            self.oc.send_message("cx", "discovery down", "no-send")
        self.assertEqual(self.store.agent("cx")["name"], "worker-codex")

    def test_ambiguous_name_and_prefix_never_deliver(self):
        self.transport.rows[0]["name"] = "same"
        self.transport.rows[1]["name"] = "same"
        with self.assertRaises(ValueError):
            self.cl.send_message("same", "ambiguous", "a")
        with self.assertRaises(ValueError):
            self.cl.send_message("Cla", "prefix", "b")
        self.assertEqual(self.transport.sent, [])

    def test_message_access_and_reply_only_for_participants(self):
        row = self.oc.send_message("cx", "private", "key")
        with self.assertRaises(PermissionError):
            self.cl.get_message_status(row["id"])
        with self.assertRaises(PermissionError):
            self.cl.reply_message(row["id"], "spoof", "spoof")
        with self.assertRaises(PermissionError):
            self.oc.acknowledge_message(row["id"])

    def test_same_runtime_non_claude_roundtrip_allowed(self):
        self.transport.rows.append({"session_id": "oc2", "name": "OpenCode2",
                                    "runtime": "opencode", "pane": "p5", "status": "idle"})
        self.transport.rows.append({"session_id": "cx2", "name": "Codex2",
                                    "runtime": "codex", "pane": "p6", "status": "idle"})
        oc2 = MessageService("oc2", self.store, self.transport)
        cx2 = MessageService("cx2", self.store, self.transport)
        row = self.oc.send_message("oc2", "same runtime", "same")
        self.assertEqual(row["delivery"], "submitted")
        self.assertEqual(oc2.get_inbox(include_delivered=True)[0]["text"], "same runtime")
        reply = oc2.reply_message(row["id"], "same runtime reply", "same-reply")
        self.assertEqual(reply["thread_id"], row["thread_id"])
        self.assertEqual(self.oc.get_inbox(include_delivered=True)[0]["text"], "same runtime reply")
        codex_row = self.cx.send_message("cx2", "codex same runtime", "cx-same")
        self.assertEqual(codex_row["delivery"], "submitted")
        self.assertEqual(cx2.get_inbox(include_delivered=True)[0]["text"], "codex same runtime")

    def test_same_runtime_sender_reply_still_rejected(self):
        row = self.oc.send_message("cx", "hello", "hello")
        with self.assertRaises(PermissionError):
            self.oc.reply_message(row["id"], "not recipient", "sender-reply")


    def test_envelope_carries_short_sender_session_id(self):
        full = "ses_e78089ef6ffeReV5KYlDjoc2qC"
        self.transport.rows.append({"session_id": full, "name": "LongSid",
                                    "runtime": "opencode", "pane": "p8", "status": "idle"})
        long_sender = MessageService(full, self.store, self.transport)
        row = long_sender.send_message("cx", "hello", "env-1")
        envelope = self.transport.sent[0][1]
        self.assertIn("（opencode \u2026lDjoc2qC）", envelope)
        self.assertNotIn(full, envelope)
        self.assertEqual(row["delivery"], "submitted")

    def test_same_name_sessions_are_distinguishable_by_short_id(self):
        self.transport.rows.append({"session_id": "ses_e78089ef6ffeReV5KYlDjoc2qC",
                                    "name": "OpenCode", "runtime": "opencode",
                                    "pane": "p9", "status": "idle"})
        self.transport.rows[0]["name"] = "OpenCode"
        peer = MessageService("ses_e78089ef6ffeReV5KYlDjoc2qC", self.store, self.transport)
        self.oc.send_message("ses_e78089ef6ffeReV5KYlDjoc2qC", "hi", "dup-name")
        self.assertIn("（opencode \u2026oc）", self.transport.sent[0][1])
        peer.send_message("oc", "back", "dup-name-back")
        self.assertIn("（opencode \u2026lDjoc2qC）", self.transport.sent[1][1])
        self.assertNotEqual(self.transport.sent[0][1].split("]")[0],
                            self.transport.sent[1][1].split("]")[0])

    def test_unverified_sender_cannot_register_or_send(self):
        unknown = MessageService("missing", self.store, self.transport)
        with self.assertRaises(PermissionError):
            unknown.register_agent("spoof")
        with self.assertRaises(PermissionError):
            unknown.send_message("cx", "spoof", "spoof")

    def test_reused_pane_and_title_never_transfer_old_inbox(self):
        self.oc.send_message("cx", "old-owner-only", "old")
        self.transport.rows = [r for r in self.transport.rows if r["session_id"] != "cx"]
        self.transport.rows.append({"session_id": "cx-new", "name": "Codex",
                                    "runtime": "codex", "pane": "p2", "status": "idle"})
        replacement = MessageService("cx-new", self.store, self.transport)
        self.assertEqual(replacement.get_inbox(include_delivered=True), [])
        # 离线旧身份同名不再造成歧义：按名字发给在线的新会话，旧收件箱不转移。
        row = self.oc.send_message("Codex", "online-wins", "online")
        self.assertEqual(row["recipient"], "cx-new")
        self.assertEqual(len(self.cx.get_inbox(include_delivered=True)), 1)

    def test_unread_batches_drain_every_message_beyond_default_limit(self):
        self.transport.result = {"status": "failed", "detail": "未注入，留在收件箱"}
        sent = {self.oc.send_message("cx", f"message-{i}", f"batch-{i}")["id"]
                for i in range(53)}
        first = self.cx.get_inbox()
        second = self.cx.get_inbox()
        self.assertEqual((len(first), len(second)), (50, 3))
        self.assertEqual({m["id"] for m in first + second}, sent)
        self.assertEqual(self.cx.get_inbox(), [])
        self.assertEqual(len(self.cx.get_inbox(limit=200, unread_only=False)), 53)
        self.assertTrue(all(m["ack_at"] is None for m in first + second))

    def test_arriving_messages_cannot_starve_older_unread_messages(self):
        self.transport.result = {"status": "failed", "detail": "未注入，留在收件箱"}
        initial = {self.oc.send_message("cx", f"old-{i}", f"old-{i}")["id"]
                   for i in range(6)}
        seen = set()
        for batch in range(3):
            seen.update(m["id"] for m in self.cx.get_inbox(limit=2))
            for i in range(2):
                self.oc.send_message("cx", f"new-{batch}-{i}", f"new-{batch}-{i}")
        self.assertTrue(initial <= seen)
        history = self.cx.get_inbox(limit=2, mark_read=False, unread_only=False)
        self.assertEqual([m["text"] for m in history], ["new-2-1", "new-2-0"])

    def test_runtime_change_keeps_old_identity_and_warns_without_failing_calls(self):
        self.oc.register_agent("worker")
        self.transport.rows[0]["runtime"] = "codex"
        with self.assertLogs("tower_plugins.messages.store", level="WARNING"):
            result = self.oc.send_message("cl", "changed client identity", "runtime-change")
        self.assertEqual(result["sender"], "oc")
        self.assertEqual(self.store.agent("oc")["runtime"], "opencode")
        self.assertEqual(self.store.agent("oc")["name"], "worker")

    def test_empty_key_and_envelope_over_limit_reject_before_delivery(self):
        for text, key in [("hello", ""), ("x" * 4000, "oversize"), (" ", "empty")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.oc.send_message("cx", text, key)
        self.assertEqual(self.transport.sent, [])
