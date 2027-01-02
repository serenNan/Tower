"""父子登记表：建表幂等、往返、老库自动建表、只读降级。"""
import sqlite3
import tempfile
import unittest
from pathlib import Path

import tower_plugins.messages.store as store_mod


class TestParentStore(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.tmp) / "messages.sqlite3"
        self.store = store_mod.Store(self.path)

    def test_schema_created_on_open(self):
        with sqlite3.connect(self.path) as db:
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("agent_parents", names)
        self.assertIn("agents", names)

    def test_reopen_is_idempotent(self):
        self.store.replace_parent_if_free("ses_c", "ses_p", ["ses_c", "ses_p"])
        again = store_mod.Store(self.path)
        self.assertEqual(again.parent_of("ses_c")["parent_session"], "ses_p")

    def test_set_get_clear_roundtrip(self):
        self.assertEqual(self.store.parent_of("ses_c"), None)
        self.store.replace_parent_if_free("ses_c", "ses_p", ["ses_c", "ses_p"])
        row = self.store.parent_of("ses_c")
        self.assertEqual((row["child_session"], row["parent_session"], row["source"]), ("ses_c", "ses_p", "explicit"))
        self.assertIsNotNone(row["updated_at"])
        self.store.clear_parent("ses_c")
        self.assertIsNone(self.store.parent_of("ses_c"))

    def test_set_same_parent_updates_timestamp_only(self):
        self.store.replace_parent_if_free("ses_c", "ses_p", ["ses_c", "ses_p"])
        first = self.store.parent_of("ses_c")
        self.store.replace_parent_if_free("ses_c", "ses_p", ["ses_c", "ses_p"])
        second = self.store.parent_of("ses_c")
        self.assertEqual(second["parent_session"], "ses_p")
        self.assertEqual(len(self.store.parents()), 1)
        self.assertGreaterEqual(second["updated_at"], first["updated_at"])

    def test_parents_returns_all_rows(self):
        self.store.replace_parent_if_free("ses_c1", "ses_p", ["ses_c1", "ses_p"])
        self.store.replace_parent_if_free("ses_c2", "ses_q", ["ses_c2", "ses_q"])
        self.assertEqual({r["child_session"] for r in self.store.parents()}, {"ses_c1", "ses_c2"})

    def test_direct_store_write_rejects_cycle(self):
        self.store.replace_parent_if_free("ses_b", "ses_a", ["ses_a", "ses_b"])
        with self.assertRaises(ValueError):
            self.store.replace_parent_if_free("ses_a", "ses_b", ["ses_a", "ses_b"])
        self.assertIsNone(self.store.parent_of("ses_a"))

    def test_direct_store_write_rejects_self_loop(self):
        with self.assertRaises(ValueError):
            self.store.replace_parent_if_free("ses_a", "ses_a", ["ses_a"])
        self.assertIsNone(self.store.parent_of("ses_a"))

    def test_direct_store_write_rejects_change_without_clear(self):
        self.store.replace_parent_if_free("ses_a", "ses_b", ["ses_a", "ses_b", "ses_c"])
        with self.assertRaises(ValueError):
            self.store.replace_parent_if_free("ses_a", "ses_c", ["ses_a", "ses_b", "ses_c"])

    def test_no_public_unchecked_write_path(self):
        self.assertFalse(hasattr(self.store, "set_parent"))

    def test_legacy_database_gets_table_on_write(self):
        legacy = Path(self.tmp) / "legacy.sqlite3"
        with sqlite3.connect(legacy) as db:
            db.execute("CREATE TABLE agents (session_id TEXT PRIMARY KEY, name TEXT NOT NULL, "
                       "display_name TEXT NOT NULL, runtime TEXT NOT NULL, pane TEXT NOT NULL, "
                       "registered INTEGER NOT NULL DEFAULT 0)")
        store = store_mod.Store(legacy)
        store.replace_parent_if_free("ses_c", "ses_p", ["ses_c", "ses_p"])
        self.assertEqual(store.parent_of("ses_c")["parent_session"], "ses_p")


if __name__ == "__main__":
    unittest.main()
