"""在线优先路由、收件箱排除已注入、pane 重复只影响 pane 工具；全部 TEMP fixture。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService
from tests.test_agent_messages import Transport


def row(sid, name, runtime="codex", pane=None):
    return {"session_id": sid, "name": name, "runtime": runtime,
            "pane": pane or "p-" + sid, "status": "idle"}


class TestRouting(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"TOWER_MSG_LEGACY": "1"}))
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(tmp) / "messages.sqlite3")
        self.transport = Transport()
        self.oc = MessageService("oc", self.store, self.transport)

    def svc(self, sid):
        return MessageService(sid, self.store, self.transport)

    def _go_offline(self, *sids):
        self.transport.rows = [r for r in self.transport.rows if r["session_id"] not in sids]

    def test_offline_same_names_do_not_block_online_recipient(self):
        for sid in ("old1", "old2", "old3"):
            self.transport.rows.append(row(sid, "日报台"))
            self.oc.list_agents()
        self._go_offline("old1", "old2", "old3")
        self.transport.rows.append(row("live", "日报台"))
        sent = self.oc.send_message("日报台", "hi", "k1")
        self.assertEqual((sent["recipient"], sent["delivery"]), ("live", "submitted"))

    def test_two_online_same_names_still_ambiguous(self):
        self.transport.rows += [row("a", "部署台"), row("b", "部署台")]
        with self.assertRaisesRegex(ValueError, "不唯一"):
            self.oc.send_message("部署台", "hi", "k2")
        self.assertEqual(self.transport.sent, [])

    def test_only_offline_same_names_ambiguous_single_offline_queues(self):
        self.transport.rows += [row("a", "dup"), row("b", "dup"), row("c", "solo")]
        self.oc.list_agents()
        self._go_offline("a", "b", "c")
        with self.assertRaises(ValueError):
            self.oc.send_message("dup", "hi", "k3")
        self.assertEqual(self.oc.send_message("solo", "hi", "k4")["delivery"], "queued")

    def test_register_alias_ignores_offline_but_rejects_online_conflict(self):
        self.transport.rows.append(row("old", "worker"))
        self.svc("old").register_agent("leader")
        self._go_offline("old")
        self.assertEqual(self.svc("cx").register_agent("leader")["name"], "leader")
        with self.assertRaisesRegex(ValueError, "名称已被"):
            self.oc.register_agent("leader")
        with self.assertRaises(ValueError):
            self.oc.register_agent("old")

    def test_inbox_skips_injected_messages_by_default(self):
        ids = {}
        for status in ("submitted", "failed", "unknown"):
            self.transport.result = {"status": status, "detail": status}
            ids[status] = self.oc.send_message("cx", status, "k-" + status)["id"]
        self._go_offline("cx")
        ids["queued"] = self.oc.send_message("cx", "queued", "k-queued")["id"]
        self.transport.rows.append(row("cx", "Codex", pane="p2"))
        cx = self.svc("cx")
        got = {m["id"] for m in cx.get_inbox(mark_read=False)}
        self.assertEqual(got, {ids["failed"], ids["unknown"], ids["queued"]})
        everything = cx.get_inbox(include_delivered=True)
        self.assertEqual({m["id"] for m in everything}, set(ids.values()))
        self.assertEqual(cx.get_inbox(include_delivered=True), [])
        with self.assertRaises(ValueError):
            cx.get_inbox(include_delivered="yes")

    def test_duplicate_pane_only_breaks_pane_tools(self):
        self.transport.rows.append(row("dup", "Dup", pane="p1"))
        self.oc.send_message("cx", "still works", "k5")
        self.assertEqual(len(self.svc("cx").get_inbox(include_delivered=True)), 1)
        self.assertTrue(self.oc.list_agents())
        for call in (lambda: self.oc.list_panes(), lambda: self.oc.set_pane_parent("p2"),
                     lambda: self.oc.set_parent("cx")):
            with self.subTest(call=call), self.assertRaisesRegex(ValueError, "同一 pane"):
                call()


if __name__ == "__main__":
    unittest.main()
