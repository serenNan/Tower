"""MCP send_message 默认直发：不入库、无状态机、失败不抛异常；TOWER_MSG_LEGACY=1 回退旧路径。

直发信封与 msg.py say 同一份（agent_message_say.envelope），不加 message_id / ACK 提示；
返回字段保持旧形状，auto_notify 依赖的 id / delivery 仍在。
"""
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_plugins.messages.store import Store
from tower_plugins.messages.service import MessageService
from tests.test_agent_messages import Transport

DELIVER = "tower_plugins.messages.service.deliver"
LEGACY = {"TOWER_MSG_LEGACY": "1"}


class TestDirectSend(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(tmp) / "messages.sqlite3")
        self.transport = Transport()
        self.oc = MessageService("oc", self.store, self.transport)
        self.cx = MessageService("cx", self.store, self.transport)

    def send(self, to="cx", text="干活", key="k1", ok=True, error=""):
        with patch(DELIVER, return_value=(ok, error)) as deliver:
            row = self.oc.send_message(to, text, key)
        return row, deliver

    def test_send_message_direct_by_default_and_writes_no_message_row(self):
        row, deliver = self.send(text="直发正文", key="key-1")
        self.assertTrue(re.fullmatch(r"[0-9a-f]{32}", row["id"]), row["id"])
        self.assertEqual(
            (row["sender"], row["recipient"], row["text"]), ("oc", "cx", "直发正文"))
        self.assertEqual((row["thread_id"], row["reply_to"]), (row["id"], None))
        self.assertEqual(row["idempotency_key"], "key-1")
        self.assertEqual(row["delivery"], "submitted")
        self.assertEqual(row["detail"], "直发")
        self.assertTrue(row["created_at"])
        self.assertIsNone(row["read_at"])
        self.assertIsNone(row["ack_at"])
        # 收件人 pane、发件人真实 pane 与名字都来自会话发现，不猜环境变量
        deliver.assert_called_once_with("p2", "p1", "OpenCode", "直发正文")
        # 不写 messages 表、不走投递桥
        self.assertEqual(self.store.inbox("cx", 10, False), [])
        self.assertEqual(self.store.inbox("cx", 10, False, unread_only=False), [])
        self.assertEqual(self.transport.sent, [])

    def test_recipient_without_pane_fails_instead_of_raising(self):
        """收件人 pane 为空（已离线/未就绪）：返回 failed，不进 deliver，不抛异常。"""
        self.transport.rows.append({"session_id": "cx2", "name": "Codex2", "runtime": "codex",
                                    "pane": "", "status": "idle"})
        with patch(DELIVER) as deliver:
            row = self.oc.send_message("cx2", "离线了", "k-nopane")
        deliver.assert_not_called()
        self.assertEqual((row["recipient"], row["delivery"]), ("cx2", "failed"))
        self.assertIn("pane", row["detail"])
        self.assertEqual(self.transport.sent, [])

    def test_send_by_full_session_id_reaches_that_pane(self):
        """按完整 sid 发送命中 by_id 分支，不靠名字匹配。"""
        self.transport.rows.append({"session_id": "ses_abcdef123456", "name": "长名会话",
                                    "runtime": "codex", "pane": "p9", "status": "idle"})
        with patch(DELIVER, return_value=(True, "")) as deliver:
            row = self.oc.send_message("ses_abcdef123456", "按 sid 发", "k-sid")
        self.assertEqual((row["recipient"], row["delivery"]), ("ses_abcdef123456", "submitted"))
        deliver.assert_called_once_with("p9", "p1", "OpenCode", "按 sid 发")

    def test_envelope_is_direct_format_without_message_id_or_ack(self):
        from tower_plugins.messages.say import envelope
        got = envelope("OpenCode", "干活", "p1")
        self.assertEqual(got[0], "来")
        self.assertIn('python3 ~/Projects/Tower/bin/msg.py say p1 "<正文>"', got)
        for word in ("message_id", "reply_message", "acknowledge_message", "幂等"):
            self.assertNotIn(word, got)

    def test_failed_command_returns_failed_instead_of_raising(self):
        row, _ = self.send(ok=False, error="agent_blocked：对方在等输入")
        self.assertEqual(row["delivery"], "failed")
        self.assertIn("agent_blocked", row["detail"])
        self.assertTrue(re.fullmatch(r"[0-9a-f]{32}", row["id"]))
        self.assertEqual(self.store.inbox("cx", 10, False, unread_only=False), [])

    def test_return_fields_still_satisfy_auto_notify(self):
        """auto_notify 只读 send 返回 JSON 里的 id 与 delivery。"""
        row, _ = self.send()
        self.assertIsInstance(row["id"], str)
        self.assertTrue(row["id"].strip())
        self.assertIn(row["delivery"], {"submitted", "queued", "unknown", "failed"})

    def test_claude_to_claude_still_rejected(self):
        cl = MessageService("cl", self.store, self.transport)
        with patch(DELIVER) as deliver, self.assertRaisesRegex(ValueError, "SendMessage"):
            cl.send_message("cl2", "不要转路由", "cl-1")
        deliver.assert_not_called()

    def test_rejects_empty_text_bad_key_oversize_and_missing_recipient(self):
        for text, key, to in ((" ", "k", "cx"), ("正文", "", "cx"), ("x" * 4000, "k", "cx"),
                              ("正文", "k", "nobody")):
            with self.subTest(text=text[:8], key=key, to=to), patch(DELIVER) as deliver, \
                    self.assertRaises(ValueError):
                self.oc.send_message(to, text, key)
            deliver.assert_not_called()

    def test_legacy_switch_restores_old_path_at_call_time(self):
        with patch.dict(os.environ, LEGACY), patch(DELIVER) as deliver:
            row = self.oc.send_message("cx", "旧路径", "k-legacy")
        deliver.assert_not_called()
        self.assertEqual(row["delivery"], "submitted")
        self.assertIn("发来消息：", self.transport.sent[0][1])
        self.assertIn("acknowledge_message", self.transport.sent[0][1])
        self.assertNotEqual(row["detail"], "直发")
        self.assertEqual(self.store.inbox("cx", 10, False, unread_only=False)[0]["id"], row["id"])


class TestDirectIdempotency(unittest.TestCase):
    """直发按 (sender, idempotency_key) 落盘去重：同轮被重复触发也只发一条。"""

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(tmp) / "messages.sqlite3")
        self.transport = Transport()
        self.oc = MessageService("oc", self.store, self.transport)

    def send(self, text="干活", key="k1", ok=True, error=""):
        with patch(DELIVER, return_value=(ok, error)) as deliver:
            row = self.oc.send_message("cx", text, key)
        return row, deliver

    def test_same_key_same_text_sends_once(self):
        first, deliver = self.send(text="同一句", key="dup-1")
        second, again = self.send(text="同一句", key="dup-1")
        deliver.assert_called_once()
        again.assert_not_called()
        self.assertEqual(second["id"], first["id"])
        self.assertEqual(second["delivery"], "submitted")
        self.assertEqual(second["detail"], "直发（幂等命中，未重发）")
        self.assertEqual((second["sender"], second["recipient"], second["text"],
                          second["idempotency_key"]), (first["sender"], first["recipient"],
                                                       "同一句", "dup-1"))

    def test_same_key_different_text_conflicts(self):
        self.send(text="甲", key="dup-2")
        with patch(DELIVER) as deliver, self.assertRaisesRegex(ValueError, "幂等"):
            self.oc.send_message("cx", "乙", "dup-2")
        deliver.assert_not_called()

    def test_failed_delivery_is_not_recorded_so_retry_sends(self):
        failed, _ = self.send(key="dup-3", ok=False, error="agent_blocked：等输入")
        self.assertEqual(failed["delivery"], "failed")
        ok, deliver = self.send(key="dup-3")
        deliver.assert_called_once()
        self.assertEqual(ok["delivery"], "submitted")
        self.assertNotEqual(ok["id"], failed["id"])

    def test_store_failure_does_not_break_sending(self):
        with patch.object(Store, "record_direct", side_effect=sqlite3.OperationalError("库锁了")), \
                patch(DELIVER, return_value=(True, "")) as deliver:
            row = self.oc.send_message("cx", "库坏了照发", "dup-4")
        deliver.assert_called_once()
        self.assertEqual(row["delivery"], "submitted")
        self.assertEqual(row["detail"], "直发")

    def test_lookup_failure_does_not_break_sending(self):
        with patch.object(Store, "direct_key", side_effect=sqlite3.OperationalError("库锁了")), \
                patch(DELIVER, return_value=(True, "")) as deliver:
            row = self.oc.send_message("cx", "查不了照发", "dup-5")
        deliver.assert_called_once()
        self.assertEqual(row["delivery"], "submitted")

    def test_keys_are_scoped_per_sender(self):
        other = MessageService("cx", self.store, self.transport)
        self.send(key="dup-6")
        with patch(DELIVER, return_value=(True, "")) as deliver:
            other.send_message("oc", "反向", "dup-6")
        deliver.assert_called_once()

    def test_expired_key_is_pruned_and_sends_again(self):
        first, _ = self.send(key="dup-7")
        with self.store._db() as db:
            db.execute("UPDATE direct_keys SET created_at=created_at-90000 WHERE key='dup-7'")
        second, deliver = self.send(key="dup-7")
        deliver.assert_called_once()
        self.assertNotEqual(second["id"], first["id"])
        with self.store._db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM direct_keys").fetchone()[0], 1)

    def test_pruning_happens_on_write_not_on_lookup(self):
        """过期清理在写路径：读路径不写库，不拿写锁。"""
        self.send(key="dup-9")
        with self.store._db() as db:
            db.execute("UPDATE direct_keys SET created_at=created_at-90000")
        self.assertIsNone(self.store.direct_key("oc", "dup-9"), "过期的读不到")
        with self.store._db() as db:  # 读不删行（专在写时清）
            self.assertEqual(db.execute("SELECT COUNT(*) FROM direct_keys").fetchone()[0], 1)
        self.store.record_direct("oc", "dup-9b", "id-b", "cx", "sha")
        with self.store._db() as db:
            self.assertEqual([row["key"] for row in db.execute(
                "SELECT key FROM direct_keys").fetchall()], ["dup-9b"])

    def test_concurrent_same_key_keeps_first_message_id(self):
        """两个进程同 key 并发：后写的不能把先写的 id 覆盖掉（INSERT OR IGNORE + 回读）。"""
        first = self.store.record_direct("oc", "race-1", "id-first", "cx", "sha-a")
        second = self.store.record_direct("oc", "race-1", "id-second", "cx", "sha-a")
        self.assertEqual(first, "id-first")
        self.assertEqual(second, "id-first")
        self.assertEqual(self.store.direct_key("oc", "race-1")["message_id"], "id-first")

    def test_write_lock_path_actually_persists(self):
        """record_direct 必须真的写进表（不能因为事务嵌套报错被静默吞掉）。"""
        message_id = self.store.record_direct("oc", "locked", "id-locked", "cx", "sha")
        self.assertEqual(message_id, "id-locked")
        self.assertEqual(self.store.direct_key("oc", "locked")["message_id"], "id-locked")
        self.store.record_direct("oc", "locked", "id-other", "cx", "sha")  # 重复写不抛

    def test_same_key_different_recipient_conflicts(self):
        self.store.sync_agents([{"session_id": "cx2", "name": "cx2", "runtime": "opencode",
                                "pane": "p3"}])
        self.send(key="dup-10")
        with patch(DELIVER) as deliver, self.assertRaisesRegex(ValueError, "幂等"):
            self.oc.send_message("cx2", "干活", "dup-10")
        deliver.assert_not_called()

    def test_record_failure_returns_submitted_without_fake_hit(self):
        """写幂等记录失败：仍返回 submitted（真发了），detail 不能写成幂等命中。"""
        with patch.object(Store, "record_direct", side_effect=sqlite3.OperationalError("database is locked")), \
                patch(DELIVER, return_value=(True, "")) as deliver:
            row = self.oc.send_message("cx", "锁了照发", "dup-11")
            again = self.oc.send_message("cx", "锁了照发", "dup-11")
        self.assertEqual(deliver.call_count, 2)
        for sent in (row, again):
            self.assertEqual(sent["delivery"], "submitted")
            self.assertEqual(sent["detail"], "直发")
        self.assertNotEqual(row["id"], again["id"])


    def test_legacy_switch_ignores_direct_keys(self):
        with patch.dict(os.environ, LEGACY):
            self.oc.send_message("cx", "旧路径", "dup-8")
        self.assertEqual(self.store.inbox("cx", 10, False, unread_only=False)[0]["idempotency_key"],
                         "dup-8")
        with self.store._db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM direct_keys").fetchone()[0], 0)

    def test_msg_say_cli_has_no_key_so_stays_unbounded(self):
        """CLI say 不带幂等键：同一段文字连发两次仍发两次（只 MCP 直发去重）。"""
        from tower_plugins.messages import say as agent_message_say
        self.assertNotIn("idempotency", agent_message_say.say.__code__.co_varnames)


class TestReplyUnderDirectDefault(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(Path(tmp) / "messages.sqlite3")
        self.transport = Transport()
        self.oc = MessageService("oc", self.store, self.transport)
        self.cx = MessageService("cx", self.store, self.transport)

    def test_reply_to_message_in_store_keeps_old_behaviour(self):
        with patch.dict(os.environ, LEGACY):
            first = self.oc.send_message("cx", "旧库消息", "k-first")
        reply = self.cx.reply_message(first["id"], "旧库回复", "k-reply")
        self.assertEqual(reply["thread_id"], first["thread_id"])
        self.assertEqual(reply["recipient"], "oc")
        self.assertIsNotNone(self.oc.get_message_status(first["id"])["ack_at"])  # 回复即确认

    def test_reply_to_direct_message_points_at_msg_say(self):
        row, _ = (None, None)
        with patch(DELIVER, return_value=(True, "")):
            row = self.oc.send_message("cx", "直发消息", "k-direct")
        with self.assertRaisesRegex(ValueError, r"msg\.py say"):
            self.cx.reply_message(row["id"], "回不了", "k-reply")

    def test_reply_unknown_message_id_is_a_clear_error(self):
        with self.assertRaisesRegex(ValueError, r"msg\.py say"):
            self.cx.reply_message("0" * 32, "随便", "k-reply")


if __name__ == "__main__":
    unittest.main()
