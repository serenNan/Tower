"""NOTIFY 自动通知：解析与幂等，不连真实 Herdr。"""
import io
import os
import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "skills/central-hub/scripts"))

import auto_notify  # noqa: E402


def setUpModule():
    import tempfile
    tmp = unittest.enterModuleContext(tempfile.TemporaryDirectory())
    unittest.enterModuleContext(patch.object(auto_notify, "LOG_PATH", Path(tmp) / "auto-notify.log"))


class TestParseNotify(unittest.TestCase):
    def test_single_line(self):
        self.assertEqual(auto_notify.parse_notify("干完了\nNOTIFY: merge-desk 可以合了"),
                         [("merge-desk", "可以合了")])

    def test_multiple_targets(self):
        text = "NOTIFY: a 第一件\n中间\nNOTIFY: b 第二件"
        self.assertEqual(auto_notify.parse_notify(text),
                         [("a", "第一件"), ("b", "第二件")])

    def test_duplicate_in_same_text_is_collapsed(self):
        text = "NOTIFY: a 同一件\nNOTIFY: a 同一件"
        self.assertEqual(auto_notify.parse_notify(text), [("a", "同一件")])

    def test_different_body_same_target_kept(self):
        text = "NOTIFY: a 甲\nNOTIFY: a 乙"
        self.assertEqual(auto_notify.parse_notify(text), [("a", "甲"), ("a", "乙")])

    def test_requires_body(self):
        self.assertEqual(auto_notify.parse_notify("NOTIFY: only-target"), [])
        self.assertEqual(auto_notify.parse_notify("NOTIFY:   "), [])

    def test_not_matched_mid_line(self):
        self.assertEqual(auto_notify.parse_notify("见 NOTIFY: a x"), [])


    def test_fenced_code_block_is_ignored(self):
        text = "说明如下：\n```\nNOTIFY: a 示例别发\n```\n真通知：\nNOTIFY: b 要发"
        self.assertEqual(auto_notify.parse_notify(text), [("b", "要发")])

    def test_command_prefix_body_is_skipped(self):
        self.assertEqual(auto_notify.parse_notify("NOTIFY: a !rm -rf /"), [])
        self.assertEqual(auto_notify.parse_notify("NOTIFY: a /etc/passwd"), [])

    def test_body_at_bridge_limit_is_kept(self):
        text = "NOTIFY: a " + "x" * 4000
        self.assertEqual(auto_notify.parse_notify(text), [("a", "x" * 4000)])

    def test_non_string_is_empty(self):
        self.assertEqual(auto_notify.parse_notify(None), [])
        self.assertEqual(auto_notify.parse_notify(["NOTIFY: a x"]), [])

    def test_idempotency_key_is_stable_and_distinct(self):
        a = auto_notify.idempotency_key("s1", "t", "body")
        b = auto_notify.idempotency_key("s1", "t", "body")
        c = auto_notify.idempotency_key("s1", "t", "other")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertTrue(a.startswith("auto-notify-"))


class TestTurnIdempotency(unittest.TestCase):
    def _rows(self, *uuids):
        import tempfile
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        self.addCleanup(os.unlink, path)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for uid in uuids:
                fh.write(json.dumps({"type": "assistant", "uuid": uid, "message": {
                    "content": [{"type": "text", "text": "NOTIFY: 总管 完成"}]}}, ensure_ascii=False) + "\n")
        return path

    def _keys(self, payload):
        keys = []
        with patch.object(auto_notify.subprocess, "run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = "{}"
            for _ in range(2):
                auto_notify.main([], io.StringIO(json.dumps(payload, ensure_ascii=False)))
            keys = [json.loads(c.kwargs["input"])["idempotency_key"] for c in run.call_args_list]
        return keys

    def test_key_includes_turn(self):
        base = auto_notify.idempotency_key("s", "t", "b")
        self.assertEqual(base, auto_notify.idempotency_key("s", "t", "b", ""))
        self.assertEqual(auto_notify.idempotency_key("s", "t", "b", "u1"),
                         auto_notify.idempotency_key("s", "t", "b", "u1"))
        self.assertNotEqual(auto_notify.idempotency_key("s", "t", "b", "u1"),
                            auto_notify.idempotency_key("s", "t", "b", "u2"))

    def test_same_turn_same_key_next_turn_new_key(self):
        path = self._rows("u1")
        payload = {"session_id": "ses_c", "transcript_path": path}
        first = self._keys(payload)
        self.assertEqual(first[0], first[1])
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "assistant", "uuid": "u2", "message": {
                "content": [{"type": "text", "text": "NOTIFY: 总管 完成"}]}}, ensure_ascii=False) + "\n")
        second = self._keys(payload)
        self.assertEqual(second[0], second[1])
        self.assertNotEqual(first[0], second[0])

    def test_codex_turn_id_and_size_and_minute_fallbacks(self):
        self.assertEqual(auto_notify.turn_marker({"turn_id": "t9"}), "turn:t9")
        import tempfile
        fd, rollout = tempfile.mkstemp(suffix=".jsonl")
        self.addCleanup(os.unlink, rollout)
        with os.fdopen(fd, "w") as fh:
            fh.write('{"type":"response_item"}\n')
        self.assertEqual(auto_notify.turn_marker({"transcript_path": rollout}),
                         f"size:{os.path.getsize(rollout)}")
        with patch.object(auto_notify.time, "strftime", return_value="202611141200"):
            self.assertEqual(auto_notify.turn_marker({}), "minute:202611141200")

    def test_store_sends_again_on_new_turn_but_dedups_same_turn(self):
        import tempfile
        from tower_plugins.messages.store import Store
        store = Store(Path(tempfile.mkdtemp()) / "m.sqlite3")
        store.sync_agents([{"session_id": sid, "name": sid, "runtime": "codex", "pane": ""}
                           for sid in ("s", "总管")])
        key = lambda turn: auto_notify.idempotency_key("s", "总管", "完成", turn)
        created = [store.create_message("s", "总管", "完成", key(t))[1] for t in ("u1", "u1", "u2")]
        self.assertEqual(created, [True, False, True])


class TestMain(unittest.TestCase):
    def _run(self, payload, parent=None):
        stdin = io.StringIO(json.dumps(payload, ensure_ascii=False))
        with patch.object(auto_notify, "send") as fake, \
                patch.object(auto_notify, "parent_lookup", return_value=(parent, "session")):
            code = auto_notify.main([], stdin)
        return code, fake

    def test_sends_each_entry(self):
        code, send = self._run({"session_id": "ses_x", "text": "NOTIFY: a 甲\nNOTIFY: b 乙"})
        self.assertEqual(code, 0)
        self.assertEqual(send.call_count, 2)

    def test_no_notify_does_not_send(self):
        code, send = self._run({"session_id": "ses_x", "text": "普通结论，没有通知"})
        self.assertEqual(code, 0)
        send.assert_not_called()

    def test_parent_notified_on_completion(self):
        code, send = self._run({"session_id": "ses_child", "text": "干完了，结果 42"}, parent="parent-1")
        self.assertEqual(code, 0)
        send.assert_called_once()
        entry, sender, _ = send.call_args.args
        self.assertEqual(entry[0], "parent-1")
        self.assertIn("干完了", entry[1])
        self.assertEqual(sender, "ses_child")

    def test_parent_notice_strips_awaiting_tail(self):
        code, send = self._run(
            {"session_id": "ses_child",
             "text": "结论一行\n\nAWAITING:\n1. 等你拍 X"}, parent="parent-1")
        self.assertEqual(code, 0)
        body = send.call_args.args[0][1]
        self.assertIn("结论一行", body)
        self.assertNotIn("AWAITING", body)
        self.assertNotIn("等你拍", body)

    def test_parent_not_duplicated_when_manual_notify(self):
        code, send = self._run(
            {"session_id": "ses_child", "text": "NOTIFY: parent-1 手工通知"}, parent="parent-1")
        self.assertEqual(code, 0)
        self.assertEqual(send.call_count, 1)

    def test_parent_notify_can_be_disabled(self):
        code, send = self._run(
            {"session_id": "ses_child", "text": "结论", "notify_parent": False}, parent="parent-1")
        self.assertEqual(code, 0)
        send.assert_not_called()

    def test_voice_front_answers_stay_private(self):
        # 语音前台念给用户听的话（含「确认执行吗」）不能当消息送进别的会话
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            name = "voice-" + "a" * 16
            state = Path(tmp) / "front.json"
            state.write_text(json.dumps({"agent_name": name, "pane_id": "w1:p2", "channel": "web"}))
            (Path(tmp) / name).mkdir()
            (Path(tmp) / name / "2026_ses-front.jsonl").touch()
            with patch.dict(os.environ, {"TOWER_VOICE_FRONT_STATE": str(state), "TOWER_PI_SESSIONS": tmp}):
                for text in ("你要给B发送「部署」，确认执行吗？", "NOTIFY: b 部署"):
                    send = self._run({"session_id": "ses-front", "text": text}, parent="parent-1")[1]
                    send.assert_not_called()
                for sid in ("front", "ses-other", "*"):
                    send = self._run({"session_id": sid, "text": "结论"}, parent="parent-1")[1]
                    send.assert_called_once()
                state.write_text("{")
                self._run({"session_id": "ses-front", "text": "结论"}, parent="parent-1")[1].assert_called_once()

    def test_parent_of_reads_store(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "m.sqlite3"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE agent_parents "
                         "(child_session TEXT PRIMARY KEY,parent_session TEXT,source TEXT,updated_at TEXT)")
            conn.execute("INSERT INTO agent_parents VALUES ('kid','pa','explicit','now')")
            conn.commit()
            conn.close()
            with patch.dict(os.environ, {"TOWER_AGENT_MESSAGES_DB": str(db)}):
                self.assertEqual(auto_notify.parent_of("kid", tmp), "pa")
                self.assertIsNone(auto_notify.parent_of("nobody", tmp))
                self.assertIsNone(auto_notify.parent_of("pa", tmp))

    def test_missing_session_does_not_send(self):
        code, send = self._run({"text": "NOTIFY: a 甲"})
        self.assertEqual(code, 0)
        send.assert_not_called()

    def test_broken_input_exits_zero(self):
        stdin = io.StringIO("{not json")
        self.assertEqual(auto_notify.main([], stdin), 0)

    def test_oversized_input_exits_zero(self):
        stdin = io.StringIO("x" * (auto_notify.MAX_INPUT + 10))
        self.assertEqual(auto_notify.main([], stdin), 0)

    def test_send_failure_does_not_stop_others(self):
        stdin = io.StringIO(json.dumps(
            {"session_id": "ses_x", "text": "NOTIFY: a 甲\nNOTIFY: b 乙"}, ensure_ascii=False))
        with patch.object(auto_notify, "send", side_effect=[None, {"id": "m2"}]):
            self.assertEqual(auto_notify.main([], stdin), 0)


class TestManualSaySkip(unittest.TestCase):
    """本轮执行者已自己 msg.py say 过组长：Stop hook 不再追加压缩版父通知。"""

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(tmp)
        self.marks = self.tmp / "tower-say"
        self.enterContext(patch.dict(os.environ, {"TMPDIR": str(self.tmp)}))
        self.db = self.tmp / "m.sqlite3"
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE agents (session_id TEXT PRIMARY KEY,name TEXT,display_name TEXT,"
                     "runtime TEXT,pane TEXT NOT NULL,registered INTEGER NOT NULL DEFAULT 0)")
        conn.execute("INSERT INTO agents VALUES ('kid','kid','kid','codex','w1:p2',0)")
        conn.execute("INSERT INTO agents VALUES ('pa','pa','pa','claude','w1:p1',0)")
        conn.commit()
        conn.close()
        self.enterContext(patch.dict(os.environ, {"TOWER_AGENT_MESSAGES_DB": str(self.db)}))

    def mark(self, target_pane="w1:p1", target="pa", ago=0.0, pane="w1:p2"):
        path = self.marks / f"{pane}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.time() - ago, "target": target,
                                 "target_pane": target_pane}, ensure_ascii=False) + "\n")

    def run_main(self, payload, parent="pa", argv=(), level="session"):
        stdin = io.StringIO(json.dumps(payload, ensure_ascii=False))
        with patch.object(auto_notify, "send") as fake, \
                patch.object(auto_notify, "parent_lookup", return_value=(parent, level)):
            code = auto_notify.main(list(argv), stdin)
        return code, fake

    def test_manual_say_this_turn_skips_parent_notice(self):
        self.mark()
        code, send = self.run_main({"session_id": "kid", "text": "干完了，结果 42"})
        self.assertEqual(code, 0)
        send.assert_not_called()

    def test_matching_by_target_herdr_name_only(self):
        self.mark(target_pane=None, target="pa")
        _, send = self.run_main({"session_id": "kid", "text": "干完了"})
        send.assert_not_called()

    def test_other_target_or_other_pane_does_not_count(self):
        self.mark(target_pane="w1:pX", target="别人")
        _, send = self.run_main({"session_id": "kid", "text": "干完了"})
        send.assert_called_once()

    def test_old_mark_before_this_turn_does_not_count(self):
        self.mark(ago=600)   # 上一轮的手发标记，早于本轮起点
        with patch.object(auto_notify, "turn_start", return_value=time.time()):
            _, send = self.run_main({"session_id": "kid", "text": "新一轮结论"})
        send.assert_called_once()

    def test_mark_after_turn_start_skips(self):
        with patch.object(auto_notify, "turn_start", return_value=time.time() - 5):
            self.mark(ago=0.0)
            _, send = self.run_main({"session_id": "kid", "text": "干完了"})
        send.assert_not_called()

    def test_unreadable_mark_falls_back_to_notice(self):
        self.marks.mkdir(parents=True, exist_ok=True)
        (self.marks / "w1:p2.jsonl").write_text("{坏行\n")
        _, send = self.run_main({"session_id": "kid", "text": "干完了"})
        send.assert_called_once()

    def test_explicit_notify_line_still_sent(self):
        self.mark()
        _, send = self.run_main({"session_id": "kid", "text": "NOTIFY: 别人 另一件事"})
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0][0], "别人")

    def test_claude_to_claude_still_skipped(self):
        with patch.object(auto_notify, "runtime_of", return_value="claude"):
            _, send = self.run_main({"session_id": "kid", "text": "结论"})
        send.assert_not_called()

    def test_claude_to_claude_via_pane_registration_notifies(self):
        with patch.object(auto_notify, "runtime_of", return_value="claude"):
            _, send = self.run_main({"session_id": "kid", "text": "结论"}, level="pane")
        send.assert_called_once()

    def test_claude_to_claude_env_only_pane_still_skips(self):
        with patch.object(auto_notify, "runtime_of", return_value="claude"):
            _, send = self.run_main({"session_id": "kid", "text": "结论"}, level="pane-env")
        send.assert_not_called()

    def test_no_sender_pane_still_notifies(self):
        self.mark(pane="w1:p2")
        with patch.dict(os.environ, {"HERDR_PANE_ID": ""}), \
                patch.object(auto_notify, "agent_pane_of", return_value=None):
            _, send = self.run_main({"session_id": "kid", "text": "干完了"})
        send.assert_called_once()


class TestDetachKeepsParentSkip(unittest.TestCase):
    """Codex Stop hook 走 --detach：子进程没有 transcript_path，父通知的跳过判断必须由父进程算好带下去。"""

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(tmp)
        self.marks = self.tmp / "tower-say"
        self.enterContext(patch.dict(os.environ, {"TMPDIR": str(self.tmp)}))
        self.db = self.tmp / "m.sqlite3"
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE agents (session_id TEXT PRIMARY KEY,name TEXT,display_name TEXT,"
                     "runtime TEXT,pane TEXT NOT NULL,registered INTEGER NOT NULL DEFAULT 0)")
        conn.execute("INSERT INTO agents VALUES ('kid','kid','kid','codex','w1:p2',0)")
        conn.execute("INSERT INTO agents VALUES ('pa','pa','pa','codex','w1:p1',0)")
        conn.commit()
        conn.close()
        self.enterContext(patch.dict(os.environ, {"TOWER_AGENT_MESSAGES_DB": str(self.db)}))

    def mark(self, ago=0.0, target_pane="w1:p1", target="pa", pane="w1:p2"):
        path = self.marks / f"{pane}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": time.time() - ago, "target": target,
                                 "target_pane": target_pane}, ensure_ascii=False) + "\n")

    def parent_run(self, payload, turn_age=300):
        """模拟 hook 父进程：--detach + 真 transcript（本轮起点 = 现在 - turn_age）。"""
        path = self.tmp / "rollout.jsonl"
        stamp = datetime.fromtimestamp(time.time() - turn_age, timezone.utc).isoformat()
        path.write_text(json.dumps({"type": "response_item", "timestamp": stamp,
                                    "payload": {"type": "message", "role": "user",
                                                "content": "本轮任务"}}) + "\n")
        child = MagicMock()
        stdin = io.StringIO(json.dumps({**payload, "transcript_path": str(path)}, ensure_ascii=False))
        with patch.object(auto_notify, "send") as send, \
                patch.object(auto_notify, "parent_lookup", return_value=("pa", "session")), \
                patch.object(auto_notify.subprocess, "Popen", return_value=child) as popen:
            self.assertEqual(auto_notify.main(["--detach"], stdin), 0)
        send.assert_not_called()
        handed = json.loads(child.stdin.write.call_args.args[0])
        self.assertEqual(popen.call_count, 1)
        return handed

    def child_run(self, handed):
        stdin = io.StringIO(json.dumps(handed, ensure_ascii=False))
        with patch.object(auto_notify, "send") as send, \
                patch.object(auto_notify, "parent_lookup", return_value=("pa", "session")):
            self.assertEqual(auto_notify.main([], stdin), 0)
        return send

    def test_say_this_turn_hands_down_skip_true(self):
        self.mark(ago=0.0)
        handed = self.parent_run({"session_id": "kid", "turn_id": "t1",
                                  "last_assistant_message": "做完了\nNOTIFY: 别人 另一件事"})
        self.assertIs(handed.get("skip_parent_notice"), True)
        send = self.child_run(handed)
        send.assert_called_once()
        self.assertEqual(send.call_args.args[0][0], "别人")

    def test_skip_with_nothing_else_to_send_does_not_detach(self):
        self.mark(ago=0.0)
        child = MagicMock()
        stdin = io.StringIO(json.dumps({"session_id": "kid", "text": "做完了"}, ensure_ascii=False))
        with patch.object(auto_notify, "parent_lookup", return_value=("pa", "session")), \
                patch.object(auto_notify.subprocess, "Popen", return_value=child) as popen:
            self.assertEqual(auto_notify.main(["--detach"], stdin), 0)
        popen.assert_not_called()

    def test_no_say_hands_down_skip_false(self):
        handed = self.parent_run({"session_id": "kid", "turn_id": "t1",
                                  "last_assistant_message": "做完了\nNOTIFY: 别人 另一件事"})
        self.assertIs(handed.get("skip_parent_notice"), False)
        send = self.child_run(handed)
        self.assertEqual([call.args[0][0] for call in send.call_args_list], ["别人", "pa"])

    def test_old_turn_mark_does_not_swallow_this_turn(self):
        """上一轮的手发标记早于本轮起点：父进程算出 False，子进程不能再拿 30 分钟前重算成 True。"""
        self.mark(ago=1200)
        handed = self.parent_run({"session_id": "kid", "turn_id": "t2",
                                  "last_assistant_message": "新一轮结论\nNOTIFY: 别人 另一件事"})
        self.assertIs(handed.get("skip_parent_notice"), False)
        send = self.child_run(handed)
        self.assertEqual([call.args[0][0] for call in send.call_args_list], ["别人", "pa"])

    def test_child_without_turn_start_does_not_recompute(self):
        """子进程拿不到 transcript_path：只要带下来 skip=False，就不能用 30 分钟窗口把通知吐掉。

        本条也锁住「父进程没带 skip 字段（老 payload）时仍按现有逻辑算」的兼容：
        没 skip 字段且没 transcript 时才会退成 30 分钟前。
        """
        self.mark(ago=0.0)
        send = self.child_run({"session_id": "kid", "text": "做完了", "skip_parent_notice": False})
        send.assert_called_once()
        send = self.child_run({"session_id": "kid", "text": "做完了", "skip_parent_notice": True})
        send.assert_not_called()


class TestTurnStart(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(tmp)

    def _write(self, rows):
        path = self.tmp / "t.jsonl"
        path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n")
        return path

    def test_last_user_message_timestamp(self):
        path = self._write([
            {"type": "user", "timestamp": "2026-01-01T10:00:00Z", "message": {"content": "第一轮"}},
            {"type": "assistant", "timestamp": "2026-01-01T10:01:00Z",
             "message": {"content": [{"type": "text", "text": "答"}]}},
            {"type": "user", "timestamp": "2026-01-01T10:05:00Z", "message": {"content": "第二轮"}},
        ])
        self.assertAlmostEqual(auto_notify.turn_start({"transcript_path": str(path)}),
                               datetime(2026, 1, 1, 10, 5, tzinfo=timezone.utc).timestamp(),
                               delta=1)

    def test_pi_style_message_rows_are_supported(self):
        path = self._write([
            {"type": "message", "timestamp": "2026-01-01T10:05:00Z",
             "id": "a", "message": {"role": "user", "content": "这一轮的指令"}},
            {"type": "message", "timestamp": "2026-01-01T10:06:00Z",
             "id": "b", "message": {"role": "assistant", "content": "答"}},
        ])
        self.assertAlmostEqual(auto_notify.turn_start({"transcript_path": str(path)}),
                               datetime(2026, 1, 1, 10, 5, tzinfo=timezone.utc).timestamp(),
                               delta=1)

    def test_tool_result_rows_are_not_turn_start(self):
        """Claude/pi 的工具结果也是 user 行：不能当本轮起点，否则工具调用后手发的标记会被判过期。"""
        path = self._write([
            {"type": "user", "timestamp": "2026-01-01T10:05:00Z",
             "message": {"content": [{"type": "text", "text": "本轮任务书"}]}},
            {"type": "user", "timestamp": "2026-01-01T10:20:00Z",
             "message": {"content": [{"type": "tool_result", "content": "输出"}]}},
            {"type": "message", "timestamp": "2026-01-01T10:21:00Z",
             "message": {"role": "user", "content": [{"type": "toolResult", "output": "x"}]}},
        ])
        self.assertAlmostEqual(auto_notify.turn_start({"transcript_path": str(path)}),
                               datetime(2026, 1, 1, 10, 5, tzinfo=timezone.utc).timestamp(),
                               delta=1)

    def test_injected_context_rows_are_not_turn_start(self):
        for head in ("<INSTRUCTIONS>", "# AGENTS.md instructions for /repo",
                     "<user_instructions>", "<environment_context>"):
            with self.subTest(head=head):
                path = self._write([
                    {"type": "user", "timestamp": "2026-01-01T10:05:00Z",
                     "message": {"content": "本轮任务书"}},
                    {"type": "user", "timestamp": "2026-01-01T10:22:00Z",
                     "message": {"content": head + "\n注入的上下文"}},
                ])
                self.assertAlmostEqual(auto_notify.turn_start({"transcript_path": str(path)}),
                                       datetime(2026, 1, 1, 10, 5,
                                                tzinfo=timezone.utc).timestamp(), delta=1)

    def test_codex_rollout_rows_are_supported(self):
        path = self._write([
            {"type": "response_item", "timestamp": "2026-01-01T10:00:00.000Z",
             "payload": {"type": "message", "role": "user",
                         "content": [{"type": "input_text", "text": "旧轮"}]}},
            {"type": "response_item", "timestamp": "2026-01-01T10:09:00.000Z",
             "payload": {"type": "message", "role": "user",
                         "content": [{"type": "input_text", "text": "本轮"}]}},
            {"type": "response_item", "timestamp": "2026-01-01T10:10:00.000Z",
             "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text",
                                                                              "text": "答"}]}},
        ])
        self.assertAlmostEqual(auto_notify.turn_start({"transcript_path": str(path)}),
                               datetime(2026, 1, 1, 10, 9, tzinfo=timezone.utc).timestamp(),
                               delta=1)

    def test_codex_rollout_non_user_roles_are_not_turn_start(self):
        """rollout 里除了用户消息还有 role=developer 的注入行，不能当本轮起点。"""
        path = self._write([
            {"type": "response_item", "timestamp": "2026-01-01T10:05:00.000Z",
             "payload": {"type": "message", "role": "user", "content": [
                 {"type": "input_text", "text": "本轮任务书"}]}},
            {"type": "response_item", "timestamp": "2026-01-01T10:20:00.000Z",
             "payload": {"type": "message", "role": "developer", "content": [
                 {"type": "input_text", "text": "<permissions>"}]}},
            {"type": "response_item", "timestamp": "2026-01-01T10:21:00.000Z",
             "payload": {"type": "function_call_output", "output": "x"}},
        ])
        self.assertAlmostEqual(auto_notify.turn_start({"transcript_path": str(path)}),
                               datetime(2026, 1, 1, 10, 5, tzinfo=timezone.utc).timestamp(),
                               delta=1)

    def test_missing_or_unparsable_falls_back_to_thirty_minutes_ago(self):
        """回退值必须早于本轮里的任何标记，否则同轮更早手发的标记会被判过期。"""
        edge = time.time() - 30 * 60
        self.assertAlmostEqual(auto_notify.turn_start({}), edge, delta=5)
        path = self._write([{"type": "user", "timestamp": "不是时间"}])
        self.assertAlmostEqual(auto_notify.turn_start({"transcript_path": str(path)}), edge, delta=5)
        self.assertAlmostEqual(auto_notify.turn_start({"transcript_path": "/nope.jsonl"}),
                               edge, delta=5)


class TestMarkedFor(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(tmp)
        self.marks = self.tmp / "tower-say"
        self.enterContext(patch.dict(os.environ, {"TMPDIR": str(self.tmp)}))

    def write(self, rows, pane="w1:p2"):
        self.marks.mkdir(parents=True, exist_ok=True)
        with (self.marks / f"{pane}.jsonl").open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write((row if isinstance(row, str) else json.dumps(row)) + "\n")

    def test_hit_by_pane_or_target(self):
        now = time.time()
        self.write([{"ts": now, "target": "组长名", "target_pane": "w1:p1"}])
        self.assertTrue(auto_notify.marked_for("w1:p2", "pa", "w1:p1", "", now - 10))
        self.assertTrue(auto_notify.marked_for("w1:p2", "pa", "", "组长名", now - 10))

    def test_before_start_or_other_target_misses(self):
        now = time.time()
        self.write([{"ts": now - 100, "target": "x", "target_pane": "w1:p9"}])
        self.assertFalse(auto_notify.marked_for("w1:p2", "pa", "w1:p1", "pa", now - 10))
        self.assertFalse(auto_notify.marked_for("w1:p2", "pa", "w1:p1", "pa", now - 200))

    def test_missing_pane_or_unreadable_file_misses(self):
        self.assertFalse(auto_notify.marked_for("", "pa", "w1:p1", "", 0))
        self.write(["{坏"])
        self.assertFalse(auto_notify.marked_for("w1:p2", "pa", "w1:p1", "", 0))


class TestEntrypoint(unittest.TestCase):
    def test_runs_as_script_without_stdin(self):
        result = subprocess.run(
            [sys.executable, str(REPO / "skills/central-hub/scripts/auto_notify.py")],
            input="", capture_output=True, text=True, timeout=30,
            env={**os.environ, "TOWER_AUTO_NOTIFY_LOG": str(Path(auto_notify.LOG_PATH))})
        self.assertEqual(result.returncode, 0, result.stderr)


class TestSendScript(unittest.TestCase):
    """真实子进程：身份未验证时必须拒绝，且不得写库。"""

    def test_unknown_identity_is_refused_without_writing(self):
        import tempfile
        script = REPO / "skills/central-hub/scripts/agent_message_notify_send.py"
        with tempfile.TemporaryDirectory() as tmp:
            from tower_plugins.messages.store import Store
            db = str(Path(tmp) / "m.sqlite3")
            Store(db).agents()
            env = {"TOWER_AGENT_MESSAGES_DB": db, "PATH": "/usr/bin:/bin", "TOWER_LOG_DIR": os.environ["TOWER_LOG_DIR"]}
            result = subprocess.run(
                [sys.executable, str(script)],
                input=json.dumps({"session_id": "ses_not_real", "to": "ses_x",
                                  "text": "x", "idempotency_key": "k", "repo": str(REPO)}),
                capture_output=True, text=True, timeout=60, env=env, cwd=str(REPO))
            self.assertEqual(result.returncode, 1)
            self.assertIn("error", result.stdout)
            with sqlite3.connect(db) as conn:
                count = conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
            self.assertEqual(count, 0)


class TestClaudeTranscript(unittest.TestCase):
    def _write(self, rows):
        import tempfile
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.addCleanup(os.unlink, path)
        return path

    def test_last_assistant_text(self):
        path = self._write([
            {"type": "user", "message": {"content": "hi"}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "旧结论"}]}},
            {"type": "assistant", "message": {"content": [
                {"type": "text", "text": "新结论"}]}},
        ])
        self.assertEqual(auto_notify.last_assistant_text(path), "新结论")

    def test_missing_transcript_is_empty(self):
        self.assertEqual(auto_notify.last_assistant_text("/nope/x.jsonl"), "")
        self.assertEqual(auto_notify.last_assistant_text(None), "")

    def test_main_uses_transcript_for_parent_notice(self):
        path = self._write([
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "子任务完成"}]}},
        ])
        stdin = io.StringIO(json.dumps({"session_id": "ses_c", "transcript_path": path}))
        with patch.object(auto_notify, "send") as fake, \
                patch.object(auto_notify, "parent_lookup", return_value=("p1", "session")):
            self.assertEqual(auto_notify.main([], stdin), 0)
        fake.assert_called_once()
        self.assertIn("子任务完成", fake.call_args.args[0][1])

    def test_long_single_message_expands_window(self):
        import tempfile
        big = "长" * 200_000  # > 256KB 在 utf-8 下
        fd, path = tempfile.mkstemp(suffix=".jsonl")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "assistant",
                                 "message": {"content": [{"type": "text", "text": big}]}},
                                ensure_ascii=False) + "\n")
        self.addCleanup(os.unlink, path)
        self.assertEqual(auto_notify.last_assistant_text(path), big)

    def test_claude_to_claude_parent_skipped(self):
        stdin = io.StringIO(json.dumps({"session_id": "kid", "text": "结论"}))
        with patch.object(auto_notify, "send") as fake, \
                patch.object(auto_notify, "parent_lookup", return_value=("pa", "session")), \
                patch.object(auto_notify, "runtime_of", return_value="claude"):
            self.assertEqual(auto_notify.main([], stdin), 0)
        fake.assert_not_called()

    def test_parent_of_path_with_space(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "a b.sqlite3"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE agent_parents "
                         "(child_session TEXT PRIMARY KEY,parent_session TEXT,source TEXT,updated_at TEXT)")
            conn.execute("INSERT INTO agent_parents VALUES ('kid','pa','explicit','now')")
            conn.commit(); conn.close()
            with patch.dict(os.environ, {"TOWER_AGENT_MESSAGES_DB": str(db)}):
                self.assertEqual(auto_notify.parent_of("kid", tmp), "pa")


class TestParentLookup(unittest.TestCase):
    """父会话查找：库不跟着子会话的工作目录走；按 pane 登记的父子关系也算。"""

    def _db(self, tmp, *, sid_parent=None, anchor_sid=None, invalid="", known=True):
        db = Path(tmp) / "m.sqlite3"
        conn = sqlite3.connect(db)
        conn.executescript(
            "CREATE TABLE agent_parents (child_session TEXT PRIMARY KEY,parent_session TEXT,source TEXT,updated_at TEXT);"
            "CREATE TABLE agents (session_id TEXT PRIMARY KEY,name TEXT,display_name TEXT,runtime TEXT,pane TEXT,"
            "registered INTEGER);"
            "CREATE TABLE agent_pane_parents (child_pane TEXT PRIMARY KEY,parent_session TEXT,child_anchor TEXT,"
            "parent_anchor TEXT,registered_by TEXT,updated_at TEXT,invalid_reason TEXT NOT NULL DEFAULT '');")
        if known:
            conn.execute("INSERT INTO agents VALUES ('kid','k','k','codex','w1:p2',0)")
        conn.execute("INSERT INTO agent_pane_parents VALUES ('w1:p2','lead',?,'{}','lead','now',?)",
                     (json.dumps({"pane": "w1:p2", "session_id": anchor_sid}), invalid))
        if sid_parent:
            conn.execute("INSERT INTO agent_parents VALUES ('kid',?,'explicit','now')", (sid_parent,))
        conn.commit()
        conn.close()
        return patch.dict(os.environ, {"TOWER_AGENT_MESSAGES_DB": str(db), "HERDR_PANE_ID": ""})

    def _parent(self, pane_env="", **kw):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, self._db(tmp, **kw), \
                patch.dict(os.environ, {"HERDR_PANE_ID": pane_env}):
            return auto_notify.parent_of("kid", tmp)

    def test_pane_registration_counts_as_parent(self):
        self.assertEqual(self._parent(), "lead")  # 登记时子会话 id 还没出来
        self.assertEqual(self._parent(anchor_sid="kid"), "lead")

    def test_unregistered_child_uses_hook_pane(self):
        self.assertIsNone(self._parent(known=False))
        self.assertEqual(self._parent(known=False, pane_env="w1:p2"), "lead")

    def test_session_registration_wins_over_pane(self):
        self.assertEqual(self._parent(sid_parent="boss"), "boss")

    def test_invalid_or_reused_pane_is_not_a_parent(self):
        self.assertIsNone(self._parent(invalid="登记的一端已退出"))
        self.assertIsNone(self._parent(anchor_sid="someone-else"))  # pane 后来换了别的会话

    def _level(self, pane_env="", **kw):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp, self._db(tmp, **kw), \
                patch.dict(os.environ, {"HERDR_PANE_ID": pane_env}):
            return auto_notify.parent_lookup("kid", tmp)

    def test_level_session_wins_when_both_registered(self):
        self.assertEqual(self._level(sid_parent="boss", anchor_sid="kid"), ("boss", "session"))

    def test_level_pane_when_identity_confirmed(self):
        self.assertEqual(self._level(anchor_sid="kid"), ("lead", "pane"))
        self.assertEqual(self._level(), ("lead", "pane"))  # agents 表里它自己有 pane

    def test_level_env_only_pane_with_empty_anchor_is_not_pane(self):
        # 内置 subagent：agents 表无它、靠继承的 HERDR_PANE_ID 回落，anchor 没会话号
        self.assertEqual(self._level(known=False, pane_env="w1:p2"), ("lead", "pane-env"))
        self.assertEqual(self._level(known=False, pane_env="w1:p2", anchor_sid="kid"), ("lead", "pane"))

    def test_level_invalid_registration_gives_none(self):
        self.assertEqual(self._level(invalid="登记的一端已退出"), (None, None))

    def test_db_falls_back_to_tower_when_workdir_has_none(self):
        import tempfile
        tower = Path(auto_notify.__file__).resolve().parents[3] / ".local" / "agent-messages.sqlite3"
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ):
            os.environ.pop("TOWER_AGENT_MESSAGES_DB", None)
            self.assertEqual(auto_notify.messages_db(tmp), tower)  # 子会话在别的仓库干活
            own = Path(tmp) / ".local" / "agent-messages.sqlite3"
            own.parent.mkdir()
            own.write_bytes(b"")
            self.assertEqual(auto_notify.messages_db(tmp), own)  # 工作目录自己有库才用它


class TestSendRetryAndTrace(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.log = Path(tmp) / "n.log"
        self.enterContext(patch.dict(os.environ, {"TOWER_AUTO_NOTIFY_LOG": str(self.log)}))

    def run_send(self, side_effect):
        ok = MagicMock(returncode=0, stdout='{"id": "m"}')
        bad = MagicMock(returncode=1, stdout="boom")
        effects = [ok if e else bad for e in side_effect]
        with patch.object(auto_notify.subprocess, "run", side_effect=effects):
            return auto_notify.send(("pa", "干完了"), "kid", "", retry_delay=0)

    def test_success_logs_ok(self):
        self.assertEqual(self.run_send([True]), {"id": "m"})
        lines = self.log.read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("OK kid -> pa", lines[0])

    def test_fail_then_retry_ok(self):
        self.assertEqual(self.run_send([False, True]), {"id": "m"})
        lines = self.log.read_text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("FAIL", lines[0])
        self.assertIn("RETRY-OK", lines[1])

    def test_two_failures_log_two_lines_no_raise(self):
        self.assertIsNone(self.run_send([False, False]))
        lines = self.log.read_text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("RETRY-FAIL", lines[1])

    def test_log_over_1mb_drops_first_half(self):
        self.log.write_text("".join(f"old{i:06d} {'x' * 90}\n" for i in range(11000)))
        before = self.log.stat().st_size
        self.assertGreater(before, auto_notify.LOG_MAX_BYTES)
        self.run_send([True])
        lines = self.log.read_text().splitlines()
        self.assertLess(self.log.stat().st_size, before * 0.6)
        self.assertTrue(lines[0].startswith("old"))
        self.assertGreater(int(lines[0][3:9]), 5000)
        self.assertIn("OK kid -> pa", lines[-1])

    def test_unwritable_log_does_not_break_send(self):
        with patch.dict(os.environ, {"TOWER_AUTO_NOTIFY_LOG": "/dev/null/x/n.log"}):
            self.assertEqual(self.run_send([True]), {"id": "m"})


class TestAgyAndPiTranscriptTurn(unittest.TestCase):
    def test_agy_user_input_and_planner_response(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "transcript_full.jsonl"
            ts = "2026-11-21T09:30:00+00:00"
            path.write_text("\n".join([
                json.dumps({"step_index": 1, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                            "created_at": ts, "content": "<USER_REQUEST>干活</USER_REQUEST>"}),
                json.dumps({"step_index": 2, "source": "MODEL", "type": "PLANNER_RESPONSE",
                            "created_at": "2026-11-21T09:30:05+00:00", "content": "干完了"}),
            ]) + "\n")
            expected = datetime.fromisoformat(ts).timestamp()
            self.assertEqual(auto_notify.turn_start({"transcript_path": str(path)}), expected)
            self.assertEqual(auto_notify.turn_marker({"transcript_path": str(path)}), "msg:agy-2")

    def test_pi_assistant_message_turn_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "session.jsonl"
            path.write_text("\n".join([
                json.dumps({"type": "message", "id": "u1", "timestamp": "2026-11-21T09:31:00Z",
                            "message": {"role": "user", "content": [{"type": "text", "text": "做完"}]}}),
                json.dumps({"type": "message", "id": "a2", "timestamp": "2026-11-21T09:31:05Z",
                            "message": {"role": "assistant", "content": [{"type": "text", "text": "好了"}]}}),
            ]) + "\n")
            self.assertEqual(auto_notify.turn_marker({"transcript_path": str(path)}), "msg:a2")
