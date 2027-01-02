"""消息可靠性：确认可见、unknown 有出口、只读调用不反复发现与写库、会话换 id 后重绑。"""
import os
import sqlite3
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
        ]
        self.snapshots = 0
        self.result = {"status": "submitted", "detail": "ok"}

    def snapshot(self):
        self.snapshots += 1
        return self.rows

    def deliver(self, recipient, text):
        self.last = text
        return self.result


class TestReliability(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"TOWER_MSG_LEGACY": "1"}))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.transport = Transport()
        self.store = Store(Path(tmp.name) / "m.sqlite3")
        self.oc = MessageService("oc", self.store, self.transport)
        self.cx = MessageService("cx", self.store, self.transport)

    def test_reply_acknowledges_original_and_envelope_asks_for_ack(self):
        first = self.oc.send_message("cx", "干活", "k1")
        self.assertIn("acknowledge_message", self.transport.last)
        self.assertIsNone(self.oc.get_message_status(first["id"])["ack_at"])
        self.cx.reply_message(first["id"], "干完了", "k2")
        self.assertIsNotNone(self.oc.get_message_status(first["id"])["ack_at"])  # 回复即确认

    def test_sender_can_settle_unknown_delivery(self):
        self.transport.result = {"status": "unknown", "detail": "超时"}
        sent = self.oc.send_message("cx", "可能没到", "k1")
        self.assertEqual(sent["delivery"], "unknown")
        with self.assertRaises(PermissionError):
            self.cx.resolve_delivery(sent["id"], "failed")  # 只有发件方能核对
        with self.assertRaises(ValueError):
            self.oc.resolve_delivery(sent["id"], "queued")
        self.assertEqual(self.oc.resolve_delivery(sent["id"], "failed")["delivery"], "failed")
        with self.assertRaises(ValueError):
            self.oc.resolve_delivery(sent["id"], "submitted")  # 已有结论的不再改

    def test_read_only_calls_reuse_recent_snapshot(self):
        sent = self.oc.send_message("cx", "x", "k1")
        self.cx.get_inbox()
        before = self.transport.snapshots
        self.cx.get_inbox()
        self.cx.get_message_status(sent["id"])
        self.cx.acknowledge_message(sent["id"])
        self.cx.get_parent()
        self.assertEqual(self.transport.snapshots, before)  # 刚发现过，只读调用不再起发现
        self.oc.send_message("cx", "y", "k2")
        self.assertEqual(self.transport.snapshots, before + 1)  # 发送永远用新快照

    def test_unchanged_discovery_does_not_write(self):
        self.oc.list_agents()
        watcher = sqlite3.connect(self.store.path)
        self.addCleanup(watcher.close)
        version = watcher.execute("PRAGMA data_version").fetchone()[0]
        self.oc.list_agents()
        self.assertEqual(watcher.execute("PRAGMA data_version").fetchone()[0], version)
        self.transport.rows[1]["name"] = "改名了"
        self.oc.list_agents()
        self.assertNotEqual(watcher.execute("PRAGMA data_version").fetchone()[0], version)
        self.assertEqual(self.store.agent("cx")["display_name"], "改名了")

    def test_resolved_identity_rebinds_after_session_id_changes(self):
        current = ["cx"]
        me = MessageService(None, self.store, self.transport, lambda: current[0])
        me.list_agents()
        self.assertEqual(me.session_id, "cx")
        self.transport.rows[1] = {**self.transport.rows[1], "session_id": "cx2"}  # /resume 后换了 id
        current[0] = "cx2"
        self.oc.send_message("cx2", "给新身份", "k1")
        me._live = None  # 等同过了几秒，缓存的发现结果过期
        self.assertEqual([m["text"] for m in me.get_inbox(include_delivered=True)], ["给新身份"])
        self.assertEqual(me.session_id, "cx2")

    def test_explicit_identity_never_rebinds(self):
        me = MessageService("cx", self.store, self.transport, lambda: "oc")
        me.list_agents()
        self.transport.rows.pop(1)  # 自己掉线，resolver 会给出另一个在线会话
        me.get_inbox()
        self.assertEqual(me.session_id, "cx")

    def test_new_session_is_not_blocked_by_cached_discovery(self):
        current = []
        def resolver():
            if not current:
                raise ValueError("还没发现")
            return current[0]
        me = MessageService(None, self.store, self.transport, resolver)
        self.oc.list_agents()
        with self.assertRaises(PermissionError):
            me.get_inbox()
        current.append("cx")
        self.assertEqual(me.get_inbox(), [])  # 身份刚出现就能用，不用等缓存过期


if __name__ == "__main__":
    unittest.main()
