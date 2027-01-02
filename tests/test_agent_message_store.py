"""消息存储契约：临时 SQLite，跨连接持久化和幂等，不碰真实收件箱。"""
import os
from concurrent.futures import ThreadPoolExecutor
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_plugins.messages.store import Store


class TestAgentMessageStore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "messages.sqlite3"
        self.store = Store(self.path)
        self.store.sync_agents([
            {"session_id": "oc", "name": "OpenCode", "runtime": "opencode", "pane": "p1"},
            {"session_id": "cx", "name": "Codex", "runtime": "codex", "pane": "p2"},
        ])

    def test_runtime_flip_skips_that_row_warns_and_syncs_others(self):
        with self.assertLogs("tower_plugins.messages.store", level="WARNING") as logs:
            self.store.sync_agents([
                {"session_id": "oc", "name": "OpenCode", "runtime": "claude", "pane": "p1"},
                {"session_id": "cx", "name": "Codex renamed", "runtime": "codex", "pane": "p9"},
                {"session_id": "new", "name": "Fresh", "runtime": "claude", "pane": "p4"}])
        text = "\n".join(logs.output)
        self.assertIn("oc", text)
        self.assertIn("opencode", text)
        self.assertIn("claude", text)
        self.assertEqual(self.store.agent("oc")["runtime"], "opencode")
        self.assertEqual(self.store.agent("cx")["pane"], "p9")
        self.assertEqual(self.store.agent("new")["runtime"], "claude")

    def test_agents_persist_and_registered_alias_survives_discovery(self):
        self.store.register("oc", "worker")
        Store(self.path).sync_agents([
            {"session_id": "oc", "name": "new label", "runtime": "opencode", "pane": "p3"}])
        row = Store(self.path).agent("oc")
        self.assertEqual((row["name"], row["pane"]), ("worker", "p3"))
        with self.assertRaises(ValueError):
            self.store.register("cx", "worker")

    def test_idempotency_is_sender_scoped_and_payload_checked(self):
        first, created = self.store.create_message("oc", "cx", "hello", "key")
        second, again = Store(self.path).create_message("oc", "cx", "hello", "key")
        self.assertTrue(created)
        self.assertFalse(again)
        self.assertEqual(first["id"], second["id"])
        with self.assertRaises(ValueError):
            self.store.create_message("oc", "cx", "different", "key")
        third, _ = self.store.create_message("cx", "oc", "hello", "key")
        self.assertNotEqual(first["id"], third["id"])

    def test_only_one_connection_claims_delivery(self):
        row, _ = self.store.create_message("oc", "cx", "hello", "key")
        self.assertTrue(self.store.claim_delivery(row["id"]))
        self.assertFalse(Store(self.path).claim_delivery(row["id"]))
        self.store.set_delivery(row["id"], "unknown", "timeout")
        self.assertFalse(self.store.claim_delivery(row["id"]))

    def test_concurrent_duplicate_creates_one_message_and_one_claim(self):
        def submit(_):
            store = Store(self.path)
            row, created = store.create_message("oc", "cx", "hello", "race")
            return row["id"], created, store.claim_delivery(row["id"]) if created else False
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(submit, range(2)))
        self.assertEqual(len({r[0] for r in results}), 1)
        self.assertEqual(sum(r[1] for r in results), 1)
        self.assertEqual(sum(r[2] for r in results), 1)

    def test_read_is_separate_from_ack_and_actor_is_checked(self):
        row, _ = self.store.create_message("oc", "cx", "hello", "key")
        self.assertIsNone(self.store.inbox("cx", 10, False)[0]["read_at"])
        read = self.store.inbox("cx", 10, True)[0]
        self.assertIsNotNone(read["read_at"])
        self.assertIsNone(read["ack_at"])
        with self.assertRaises(PermissionError):
            self.store.acknowledge(row["id"], "oc")
        ack = self.store.acknowledge(row["id"], "cx")
        self.assertIsNotNone(ack["ack_at"])

    def test_sync_skips_runtime_change_without_transferring_identity(self):
        self.store.register("oc", "worker")
        with self.assertLogs("tower_plugins.messages.store", level="WARNING"):
            self.store.sync_agents([{"session_id": "oc", "name": "replacement",
                                     "runtime": "codex", "pane": "p-new"}])
        agent = self.store.agent("oc")
        self.assertEqual((agent["runtime"], agent["name"], agent["pane"]),
                         ("opencode", "worker", "p1"))

    def test_path_environment_is_resolved_at_call_time(self):
        other = self.path.with_name("other.sqlite3")
        with mock.patch.dict(os.environ, {"TOWER_AGENT_MESSAGES_DB": str(other)}):
            self.assertEqual(Store().path, other)
