"""父子登记的服务层校验：身份、在线、自环、成环、多父、离线父替换。"""
import tempfile
import threading
import unittest
from pathlib import Path

from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService


class FakeTransport:
    """只返回给定行的伪发现；None 表示发现不可用。"""

    def __init__(self, rows):
        self.rows = rows
        self.calls = 0

    def snapshot(self):
        self.calls += 1
        return self.rows

    def deliver(self, recipient, text):
        return {"status": "submitted"}


def peer(sid, runtime="opencode"):
    return {"session_id": sid, "name": sid, "runtime": runtime, "pane": "w1:p" + sid[-1], "status": "idle"}


class TestParentService(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(tmp) / "messages.sqlite3")
        self.rows = [peer("ses_a"), peer("ses_b"), peer("ses_c"), peer("ses_p", "codex")]
        self.transport = FakeTransport(self.rows)

    def svc(self, sid):
        return MessageService(sid, self.store, self.transport)

    def test_set_parent_success_uses_caller_identity(self):
        got = self.svc("ses_a").set_parent("ses_p")
        self.assertEqual(got["child_session"], "ses_a")
        self.assertEqual(got["parent_session"], "ses_p")
        self.assertEqual(got["source"], "explicit")

    def test_unknown_parent_rejected(self):
        with self.assertRaises(ValueError):
            self.svc("ses_a").set_parent("ses_missing")
        self.assertIsNone(self.store.parent_of("ses_a"))

    def test_caller_not_live_rejected(self):
        self.transport.rows = [peer("ses_p")]
        with self.assertRaises(PermissionError):
            self.svc("ses_a").set_parent("ses_p")
        self.assertIsNone(self.store.parent_of("ses_a"))

    def test_self_parent_rejected(self):
        with self.assertRaises(ValueError):
            self.svc("ses_a").set_parent("ses_a")
        self.assertIsNone(self.store.parent_of("ses_a"))

    def test_cycle_rejected(self):
        self.svc("ses_b").set_parent("ses_a")
        with self.assertRaises(ValueError):
            self.svc("ses_a").set_parent("ses_b")
        self.assertIsNone(self.store.parent_of("ses_a"))
        self.assertEqual(self.store.parent_of("ses_b")["parent_session"], "ses_a")

    def test_deep_cycle_rejected(self):
        self.svc("ses_b").set_parent("ses_a")
        self.svc("ses_c").set_parent("ses_b")
        with self.assertRaises(ValueError):
            self.svc("ses_a").set_parent("ses_c")

    def test_same_parent_is_idempotent(self):
        first = self.svc("ses_a").set_parent("ses_p")
        second = self.svc("ses_a").set_parent("ses_p")
        self.assertEqual(first["parent_session"], second["parent_session"])
        self.assertEqual(len(self.store.parents()), 1)

    def test_change_parent_requires_clear_when_old_parent_online(self):
        self.svc("ses_a").set_parent("ses_b")
        with self.assertRaises(ValueError):
            self.svc("ses_a").set_parent("ses_p")
        self.assertEqual(self.store.parent_of("ses_a")["parent_session"], "ses_b")

    def test_offline_old_parent_can_be_replaced(self):
        self.svc("ses_a").set_parent("ses_b")
        self.transport.rows = [peer("ses_a"), peer("ses_p", "codex")]
        got = self.svc("ses_a").set_parent("ses_p")
        self.assertEqual(got["parent_session"], "ses_p")
        self.assertEqual(len(self.store.parents()), 1)

    def test_ambiguous_discovery_rejected(self):
        self.transport.rows = [peer("ses_a"), peer("ses_p"), peer("ses_p", "codex")]
        with self.assertRaises(ValueError):
            self.svc("ses_a").set_parent("ses_p")

    def test_clear_restores_detection_semantics(self):
        self.svc("ses_a").set_parent("ses_p")
        self.assertTrue(self.svc("ses_a").clear_parent())
        self.assertIsNone(self.store.parent_of("ses_a"))
        self.assertIsNone(self.svc("ses_a").get_parent())

    def test_concurrent_mutual_parents_only_one_wins(self):
        barrier = threading.Barrier(2)
        results = {}

        def run(sid, target):
            try:
                barrier.wait(timeout=5)
                results[sid] = self.svc(sid).set_parent(target)
            except Exception as error:  # noqa: BLE001 - 竞争失败就是预期之一
                results[sid] = error

        threads = [threading.Thread(target=run, args=("ses_a", "ses_b")),
                   threading.Thread(target=run, args=("ses_b", "ses_a"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        ok = [v for v in results.values() if isinstance(v, dict)]
        self.assertEqual(len(ok), 1, results)
        rows = self.store.parents()
        self.assertEqual(len(rows), 1)
        child, parent = rows[0]["child_session"], rows[0]["parent_session"]
        self.assertIsNone(self.store.parent_of(parent))
        self.assertEqual(self.store.parent_of(child)["parent_session"], parent)
        for sid in ("ses_a", "ses_b"):
            self.assertNotEqual(self.store.parent_of(sid) and self.store.parent_of(sid)["parent_session"], sid)

    def test_list_agents_reports_parent(self):
        self.svc("ses_a").set_parent("ses_p")
        listed = {row["session_id"]: row
                  for row in self.svc("ses_a").list_agents(include_offline=True)}
        self.assertEqual(listed["ses_a"]["parent"], "ses_p")
        self.assertIsNone(listed["ses_p"]["parent"])

    def test_list_agents_defaults_to_online_only(self):
        for sid in ("ses_a", "ses_b", "ses_c", "ses_p"):
            self.svc(sid).register_agent("别名" + sid)
        self.svc("ses_a").list_agents()
        self.transport.rows = [peer("ses_a")]  # 其余掉线，但仍留在登记库里
        me = self.svc("ses_a")
        self.assertEqual([r["session_id"] for r in me.list_agents(include_offline=True)],
                         ["ses_a", "ses_b", "ses_c", "ses_p"])
        default = me.list_agents()
        self.assertEqual([r["session_id"] for r in default], ["ses_a"])
        self.assertTrue(all(r["online"] for r in default))
        with self.assertRaisesRegex(ValueError, "布尔"):
            me.list_agents(include_offline="yes")


if __name__ == "__main__":
    unittest.main()
