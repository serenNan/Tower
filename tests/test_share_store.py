"""分享会话存储单测：创建 / 摘要存储 / 过期 / 撤销 / 改权限 / 轮数 / 限流 / 审批队列。"""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_plugins.share import store


class StoreCase(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.db = Path(t.name) / "s.sqlite3"
        p = mock.patch.dict(os.environ, {"TOWER_SHARE_DB": str(self.db)})
        p.start()
        self.addCleanup(p.stop)

    def make(self, **kw):
        args = dict(mode="interactive", exec_policy="approve")
        args.update(kw)
        return store.create_share("w1:p1", "claude:sid-1", "测试会话", **args)


class TestCreate(StoreCase):
    def test_create_defaults_and_token_hashed(self):
        share, token = self.make(now=1000)
        self.assertEqual(len(share["id"]), 12)
        self.assertGreaterEqual(len(token), 20)
        self.assertEqual(share["token_hash"], store.hash_token(token))
        self.assertEqual((share["show_tools"], share["mask_sensitive"], share["max_turns"], share["rate_limit"]), (0, 1, 0, 0))  # 轮数/限流字段只为兼容旧库，默认 0 不拦截
        self.assertEqual(share["expires_at"], 1000 + 24 * 3600)
        self.assertEqual(share["turns_used"], 0)

    def test_db_never_contains_plaintext_token(self):
        _, token = self.make()
        raw = self.db.read_bytes()
        self.assertNotIn(token.encode(), raw)
        con = sqlite3.connect(self.db)
        dump = "\n".join(con.iterdump())
        con.close()
        self.assertNotIn(token, dump)

    def test_invalid_mode_or_policy_rejected(self):
        with self.assertRaises(ValueError):
            self.make(mode="admin")
        with self.assertRaises(ValueError):
            self.make(exec_policy="root")

    def test_never_expires_when_zero_hours(self):
        share, token = self.make(expires_hours=0, now=1)
        self.assertEqual(share["expires_at"], 0)
        self.assertIsNotNone(store.get_by_token(token, now=10 ** 12))

    def test_get_by_token_and_id(self):
        share, token = self.make()
        self.assertEqual(store.get_by_token(token)["id"], share["id"])
        self.assertEqual(store.get_by_id(share["id"])["pane_id"], "w1:p1")
        self.assertIsNone(store.get_by_token("x" * 30))
        self.assertIsNone(store.get_by_id("nope"))


class TestSandboxedColumn(StoreCase):
    def test_sandboxed_defaults_to_zero_and_can_be_set(self):
        self.assertEqual(self.make()[0]["sandboxed"], 0)
        self.assertEqual(self.make(sandboxed=True)[0]["sandboxed"], 1)

    def test_old_table_without_column_is_migrated(self):
        con = sqlite3.connect(self.db)
        con.executescript("""CREATE TABLE shares (
          id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL, pane_id TEXT NOT NULL, session_identity TEXT NOT NULL,
          title TEXT NOT NULL, mode TEXT NOT NULL, exec_policy TEXT NOT NULL,
          show_tools INTEGER NOT NULL DEFAULT 0, mask_sensitive INTEGER NOT NULL DEFAULT 1,
          max_turns INTEGER NOT NULL DEFAULT 20, turns_used INTEGER NOT NULL DEFAULT 0, rate_limit INTEGER NOT NULL DEFAULT 3,
          expires_at REAL NOT NULL DEFAULT 0, revoked INTEGER NOT NULL DEFAULT 0, paused INTEGER NOT NULL DEFAULT 0,
          created_at REAL NOT NULL, last_seen_at REAL NOT NULL DEFAULT 0);
          INSERT INTO shares (id, token_hash, pane_id, session_identity, title, mode, exec_policy, created_at)
          VALUES ('old1','h','w1:p1','claude:s','t','interactive','sandbox',1);""")
        con.commit()
        con.close()
        self.assertEqual(store.get_by_id("old1")["sandboxed"], 0)  # 旧的沙箱分享视为未绑定，发送会被拒
        self.assertEqual(self.make(sandboxed=True)[0]["sandboxed"], 1)
        self.assertEqual(store.get_by_id("old1")["sandboxed"], 0)  # 再次开库不重复迁移、不丢数据


class TestLifecycle(StoreCase):
    def test_expired_token_not_active(self):
        _, token = self.make(expires_hours=1, now=1000)
        self.assertIsNotNone(store.get_by_token(token, now=1000 + 3599))
        self.assertIsNone(store.get_by_token(token, now=1000 + 3600))
        self.assertIsNotNone(store.get_by_token(token, now=1000 + 7200, active_only=False))

    def test_revoke_blocks_token_and_rejects_pending(self):
        share, token = self.make()
        q = store.enqueue_message(share["id"], "hi")
        self.assertTrue(store.revoke_share(share["id"]))
        self.assertIsNone(store.get_by_token(token))
        self.assertEqual(store.get_queue(q["id"])["status"], "rejected")
        self.assertFalse(store.revoke_share("missing"))

    def test_update_whitelist(self):
        share, _ = self.make()
        got = store.update_share(share["id"], mode="readonly", show_tools=True, paused=True)
        self.assertEqual((got["mode"], got["show_tools"], got["paused"]), ("readonly", 1, 1))
        with self.assertRaises(ValueError):  # 轮数/限流不再是可改字段
            store.update_share(share["id"], max_turns=5)
        with self.assertRaises(ValueError):
            store.update_share(share["id"], pane_id="w9:p9")
        with self.assertRaises(ValueError):
            store.update_share(share["id"], token_hash="x")
        with self.assertRaises(ValueError):
            store.update_share(share["id"], exec_policy="bogus")

    def test_list_for_pane_hides_hash_and_revoked(self):
        a, _ = self.make()
        b, _ = self.make()
        store.revoke_share(b["id"])
        store.create_share("w2:p2", "claude:x", "别的", "readonly", "sandbox")
        rows = store.list_for_pane("w1:p1")
        self.assertEqual([r["id"] for r in rows], [a["id"]])
        self.assertNotIn("token_hash", rows[0])

    def test_bind_identity_only_fills_empty_sid(self):
        share, _ = store.create_share("w1:p9", "claude:", "沙箱", "interactive", "sandbox")
        self.assertTrue(store.bind_identity(share["id"], "claude:abc"))
        self.assertFalse(store.bind_identity(share["id"], "claude:other"))
        self.assertEqual(store.get_by_id(share["id"])["session_identity"], "claude:abc")


class TestNoTurnsOrRate(StoreCase):
    def test_turn_and_rate_helpers_are_gone(self):
        for name in ("increment_turn", "release_turn", "check_and_record_rate"):
            self.assertFalse(hasattr(store, name), name)

    def test_create_ignores_legacy_limits(self):
        share, _ = self.make(mode="interactive", exec_policy="direct")
        self.assertEqual((share["max_turns"], share["rate_limit"], share["turns_used"]), (0, 0, 0))

    def test_legacy_sandbox_migrated_to_approve(self):
        share, _ = store.create_share("w1:p1", "claude:s1", "旧沙箱", "interactive", "sandbox")
        self.assertEqual(store.get_by_id(share["id"])["exec_policy"], "approve")


class TestQueue(StoreCase):
    def test_enqueue_list_decide_once(self):
        share, _ = self.make()
        q = store.enqueue_message(share["id"], "问个问题")
        self.assertEqual((q["status"], len(q["send_id"])), ("pending", 22))
        self.assertEqual([x["id"] for x in store.list_queue(pane_id="w1:p1")], [q["id"]])
        self.assertEqual(store.count_pending(share["id"]), 1)
        done = store.decide_queue(q["id"], "approved")
        self.assertEqual(done["status"], "approved")
        self.assertGreater(done["decided_at"], 0)
        self.assertIsNone(store.decide_queue(q["id"], "rejected"))  # 只转一次
        self.assertEqual(store.list_queue(pane_id="w1:p1"), [])
        self.assertEqual(store.count_pending(share["id"]), 0)

    def test_pending_cap_per_share(self):
        a, _ = self.make()
        b, _ = self.make()
        for i in range(store.MAX_PENDING):
            self.assertIsNotNone(store.enqueue_message(a["id"], f"m{i}"))
        self.assertEqual(store.MAX_PENDING, 20)
        self.assertIsNone(store.enqueue_message(a["id"], "overflow"))
        self.assertEqual(store.count_pending(a["id"]), 20)
        self.assertIsNotNone(store.enqueue_message(b["id"], "other share ok"))
        store.decide_queue(store.list_queue(share_id=a["id"])[0]["id"], "rejected")  # 处理一条后腾出名额
        self.assertIsNotNone(store.enqueue_message(a["id"], "now ok"))
        self.assertIsNone(store.enqueue_message(a["id"], "full again"))

    def test_reopen_after_failed_delivery(self):
        share, _ = self.make()
        q = store.enqueue_message(share["id"], "x")
        store.decide_queue(q["id"], "approved")
        store.reopen_queue(q["id"])
        self.assertEqual(store.get_queue(q["id"])["status"], "pending")

    def test_decide_rejects_bad_status(self):
        share, _ = self.make()
        q = store.enqueue_message(share["id"], "x")
        with self.assertRaises(ValueError):
            store.decide_queue(q["id"], "pending")


if __name__ == "__main__":
    unittest.main()
