"""tg_topic_push.py 的单测：mock 掉 subprocess（tasks.py/ctx.py）与网络发送 _send，
TOWER_TG_PUSH_LOG 指向临时文件隔离，不碰真实 .local/tg-topic-push.log，不真调 Bot API。"""
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/telegram/tg_topic_push.py"
COMMON_SCRIPT = REPO / "tower_plugins/telegram/tg_topic_common.py"
FIXTURE_TRANSCRIPT = REPO / "tests/fixtures/tg_topic_push_transcript.jsonl"

_spec = importlib.util.spec_from_file_location("tg_topic_push", SCRIPT)
push = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(push)

_common_spec = importlib.util.spec_from_file_location("tg_topic_common_for_push_test", COMMON_SCRIPT)
common = importlib.util.module_from_spec(_common_spec)
_common_spec.loader.exec_module(common)


def make_task(**kw):
    task = {"id": 1, "title": "乙方回填", "space": "w2M", "pane": "w34:p1D",
            "agent": "", "session": "s1", "repo": "", "report": "",
            "state": "running", "topic": 18}
    task.update(kw)
    return task


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.log_path = Path(td.name) / "tg-topic-push.log"
        self._patch_env("TOWER_TG_PUSH_LOG", str(self.log_path))
        self._patch_env("TELEGRAM_BOT_TOKEN", "fake-token")
        self._patch_env("TOWER_TG_CHAT", "-100555000111")  # 假话题群号；未配置的情形见 TestNoChatConfigured
        self._patch_env("HERDR_PANE_ID", None)
        self._patch_env("TOWER_TG_PUSH_MODE", None)  # 用默认值 all
        self.tasks = [make_task()]
        self.rewrite_calls = []
        self.sent = []
        self.reply_targets = []

    def _patch_env(self, key, value):
        old = os.environ.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
        self.addCleanup(lambda: (os.environ.pop(key, None) if old is None
                                  else os.environ.__setitem__(key, old)))

    def fake_run(self, ctx_pct=15, ctx_rc=0):
        def _run(cmd, **kw):
            if str(push.TASKS_PY) in cmd and "list" in cmd:
                return subprocess.CompletedProcess(cmd, 0, json.dumps(self.tasks), "")
            if str(push.TASKS_PY) in cmd and "set" in cmd:
                self.rewrite_calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, "{}", "")
            if str(push.CTX_PY) in cmd:
                if ctx_rc != 0:
                    return subprocess.CompletedProcess(cmd, ctx_rc, "", "")
                out = f"上下文已用 {ctx_pct}% · 周额度已用 40%\n"
                return subprocess.CompletedProcess(cmd, 0, out, "")
            raise AssertionError(f"unexpected cmd: {cmd}")
        return _run

    def fake_send(self, exc=None):
        def _send(token, chat, topic, text, reply_to=None, deadline=None):
            if exc:
                raise exc
            self.sent.append((token, chat, topic, text))
            self.reply_targets.append(reply_to)
        return _send

    def run_hook(self, payload, ctx_pct=15, ctx_rc=0, send_exc=None):
        stdin = io.StringIO(json.dumps(payload))
        with mock.patch.object(push.subprocess, "run", side_effect=self.fake_run(ctx_pct, ctx_rc)), \
             mock.patch.object(push, "_send", side_effect=self.fake_send(send_exc)), \
             mock.patch.object(push.sys, "stdin", stdin):
            push.main()

    def log_lines(self):
        try:
            return self.log_path.read_text(encoding="utf-8").splitlines()
        except Exception:
            return []


class TestSendWithTopic(Base):
    def test_last_assistant_message_sent_with_header_and_ctx(self):
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "已修好"})
        self.assertEqual(len(self.sent), 1)
        token, chat, topic, text = self.sent[0]
        self.assertEqual(token, "fake-token")
        self.assertEqual(topic, 18)
        lines = text.splitlines()
        self.assertEqual(lines[0], "已修好")  # 话题内不带 #id 标题
        self.assertNotIn("#1", text)
        self.assertEqual(lines[-1], "上下文已用 15% · 周额度已用 40%")
        self.assertNotIn("_", text)

    def test_ctx_line_uses_stdin_transcript_path(self):
        seen = {}

        def fake_run(cmd, **kw):
            if str(push.CTX_PY) in cmd:
                seen["cmd"] = cmd
                return subprocess.CompletedProcess(cmd, 0, "_上下文已用 5%_\n", "")
            if "list" in cmd:
                return subprocess.CompletedProcess(cmd, 0, json.dumps(self.tasks), "")
            return subprocess.CompletedProcess(cmd, 0, "{}", "")

        with mock.patch.object(push.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(push, "_send", side_effect=self.fake_send()), \
             mock.patch.object(push.sys, "stdin", io.StringIO(json.dumps(
                 {"session_id": "s1", "transcript_path": "/my/t.jsonl",
                  "last_assistant_message": "好了"}))):
            push.main()
        self.assertIn("--file", seen["cmd"])
        self.assertIn("/my/t.jsonl", seen["cmd"])

    def test_hook_cwd_passed_through_to_ctx_py(self):
        seen = {}

        def fake_run(cmd, **kw):
            if str(push.CTX_PY) in cmd:
                seen["cmd"] = cmd
                return subprocess.CompletedProcess(cmd, 0, "Opus 5 · medium · Tower\n", "")
            if "list" in cmd:
                return subprocess.CompletedProcess(cmd, 0, json.dumps(self.tasks), "")
            return subprocess.CompletedProcess(cmd, 0, "{}", "")

        with mock.patch.object(push.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(push, "_send", side_effect=self.fake_send()), \
             mock.patch.object(push.sys, "stdin", io.StringIO(json.dumps(
                 {"session_id": "s1", "transcript_path": "/my/t.jsonl", "cwd": "/my/proj",
                  "last_assistant_message": "好了"}))):
            push.main()
        self.assertEqual(seen["cmd"][seen["cmd"].index("--cwd") + 1], "/my/proj")

    def test_ctx_failure_still_sends_without_ctx_line(self):
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "已修好"}, ctx_rc=1)
        self.assertEqual(len(self.sent), 1)
        text = self.sent[0][3]
        self.assertEqual(text.splitlines()[-1], "已修好")
        self.assertNotIn("周额度", text)


class TestNoSend(Base):
    def test_no_task_no_send(self):
        self.tasks = []
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "已修好"})
        self.assertEqual(self.sent, [])

    def test_no_topic_no_send(self):
        self.tasks = [make_task(topic="")]
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "已修好"})
        self.assertEqual(self.sent, [])

    def test_empty_text_no_send(self):
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "   "})
        self.assertEqual(self.sent, [])

    def test_closed_task_no_send(self):
        self.tasks = [make_task(state="closed")]
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "已修好"})
        self.assertEqual(self.sent, [])

    def test_ambiguous_pane_no_send_logs(self):
        self._patch_env("HERDR_PANE_ID", "w34:p1D")
        self.tasks = [make_task(id=1, topic=18), make_task(id=2, topic=20)]
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "已修好"})
        self.assertEqual(self.sent, [])
        self.assertTrue(any("err=RuntimeError" in ln for ln in self.log_lines()))


class TestNoChatConfigured(Base):
    def test_hook_skips_quietly_and_logs(self):
        self._patch_env("TOWER_TG_CHAT", None)
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "已修好"})  # 不抛异常
        self.assertEqual(self.sent, [])
        self.assertTrue(any("err=RuntimeError" in ln for ln in self.log_lines()))

    def test_configured_chat_reaches_send(self):
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "已修好"})
        self.assertEqual(self.sent[0][1], "-100555000111")


class TestPaneVsSession(Base):
    def test_pane_priority_over_session_mismatch(self):
        """两个任务分别指向不同 pane/session；HERDR_PANE_ID 命中的那个胜出。"""
        self._patch_env("HERDR_PANE_ID", "w34:p2")
        self.tasks = [
            make_task(id=1, pane="w34:p1D", session="s1", topic=18),
            make_task(id=2, pane="w34:p2", session="OLD-SESSION", topic=20),
        ]
        self.run_hook({"session_id": "s-new", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "好了"})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][2], 20)
        self.assertEqual(len(self.rewrite_calls), 1)
        cmd = self.rewrite_calls[0]
        self.assertIn("2", cmd)
        self.assertIn("--session", cmd)
        self.assertIn("s-new", cmd)

    def test_no_pane_env_falls_back_to_session(self):
        self.tasks = [make_task(id=1, pane="w34:p9", session="s1", topic=18)]
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "好了"})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][2], 18)
        self.assertEqual(self.rewrite_calls, [])

    def test_pane_env_set_but_no_hit_falls_back_to_session(self):
        self._patch_env("HERDR_PANE_ID", "w34:no-such-pane")
        self.tasks = [make_task(id=1, pane="w34:p1D", session="s1", topic=18)]
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "好了"})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.rewrite_calls, [])

    def test_session_changed_but_same_value_no_rewrite(self):
        self._patch_env("HERDR_PANE_ID", "w34:p1D")
        self.tasks = [make_task(id=1, pane="w34:p1D", session="s1", topic=18)]
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "好了"})
        self.assertEqual(self.rewrite_calls, [])


class TestTranscriptParsing(Base):
    def test_parses_last_main_line_assistant_text_skips_sidechain_and_tool_use(self):
        self.run_hook({"session_id": "s1", "transcript_path": str(FIXTURE_TRANSCRIPT)})
        self.assertEqual(len(self.sent), 1)
        text = self.sent[0][3]
        self.assertIn("查到了，已经修好，跑测试全绿。", text)
        self.assertNotIn("子会话内部文本", text)

    def test_tool_only_turn_not_pushed_no_rollback_to_old_text(self):
        """上一轮有文本「旧文本不该被取到」；新一轮真实用户消息后只有 tool_use，
        没出文本就 Stop——不推，且不得回溯拼上一轮的旧文本。"""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "t.jsonl"
            lines = [
                {"type": "user", "message": {"role": "user",
                    "content": [{"type": "text", "text": "第一轮请求"}]}},
                {"type": "assistant", "message": {"role": "assistant",
                    "content": [{"type": "text", "text": "旧文本不该被取到"}]}},
                {"type": "user", "message": {"role": "user",
                    "content": [{"type": "text", "text": "接着做吧"}]}},
                {"type": "assistant", "message": {"role": "assistant",
                    "content": [{"type": "tool_use", "id": "t1", "name": "Bash",
                                 "input": {"command": "ls"}}]}},
                {"type": "user", "message": {"role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "a.py"}]}},
            ]
            p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
            self.run_hook({"session_id": "s1", "transcript_path": str(p)})
        self.assertEqual(self.sent, [])


class TestTruncation(Base):
    def test_long_text_truncated_reserving_header_and_ctx(self):
        long_text = "字" * 5000
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": long_text})
        self.assertEqual(len(self.sent), 1)
        text = self.sent[0][3]
        self.assertLessEqual(len(text), push.MAX_LEN)
        self.assertTrue(text.startswith("字"))
        self.assertIn("…(已截断，全文见会话)", text)
        self.assertEqual(text.splitlines()[-1], "上下文已用 15% · 周额度已用 40%")

    def test_truncation_points_to_report_path_when_present(self):
        self.tasks = [make_task(report="/Users/x/repo1/r.md")]
        long_text = "字" * 5000
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": long_text})
        self.assertEqual(len(self.sent), 1)
        text = self.sent[0][3]
        self.assertIn("…(已截断，全文见报告 /Users/x/repo1/r.md)", text)
        self.assertNotIn("全文见会话", text)


class TestSendFailure(Base):
    def test_api_timeout_exit0_and_logs_no_secrets(self):
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "已修好"},
                       send_exc=TimeoutError("timed out"))
        self.assertEqual(self.sent, [])
        lines = self.log_lines()
        self.assertTrue(any("err=TimeoutError" in ln and "task=1" in ln for ln in lines))
        blob = "\n".join(lines)
        self.assertNotIn("fake-token", blob)
        self.assertNotIn("已修好", blob)

    def test_no_token_logs_and_no_send(self):
        self._patch_env("TELEGRAM_BOT_TOKEN", None)
        self._patch_env("TOWER_TG_ENV", "/nonexistent/.env")
        self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                        "last_assistant_message": "已修好"})
        self.assertEqual(self.sent, [])
        self.assertTrue(any("err=RuntimeError" in ln for ln in self.log_lines()))


class TestIsolation(Base):
    def test_two_sessions_only_reach_own_topic(self):
        self.tasks = [
            make_task(id=1, pane="w34:p1D", session="s1", topic=18),
            make_task(id=2, pane="w34:p2D", session="s2", topic=20),
        ]

        def run_for(session_id, pane, text):
            self._patch_env("HERDR_PANE_ID", pane)
            self.run_hook({"session_id": session_id, "transcript_path": "/fake.jsonl",
                            "last_assistant_message": text})

        run_for("s1", "w34:p1D", "s1 的回复")
        run_for("s2", "w34:p2D", "s2 的回复")

        by_topic = {topic: text for _, _, topic, text in self.sent}
        self.assertIn("s1 的回复", by_topic[18])
        self.assertNotIn("s2 的回复", by_topic[18])
        self.assertIn("s2 的回复", by_topic[20])
        self.assertNotIn("s1 的回复", by_topic[20])


class TestPushMode(Base):
    def setUp(self):
        super().setUp()
        self._patch_env("TOWER_TG_PUSH_MODE", "triggered")
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self._td = td

    def _write_transcript(self, last_user_text):
        p = Path(self._td.name) / "t.jsonl"
        lines = [
            json.dumps({"type": "user", "message": {"role": "user",
                        "content": [{"type": "text", "text": last_user_text}]}}),
            json.dumps({"type": "assistant", "message": {"role": "assistant",
                        "content": [{"type": "text", "text": "跑着呢"}]}}),
        ]
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(p)

    def test_ordinary_turn_not_pushed(self):
        transcript = self._write_transcript("接着做吧")
        self.run_hook({"session_id": "s1", "transcript_path": transcript,
                        "last_assistant_message": "已经改完了"})
        self.assertEqual(self.sent, [])

    def test_tg_triggered_turn_pushed(self):
        transcript = self._write_transcript("[TG #1] 停一下")
        self.run_hook({"session_id": "s1", "transcript_path": transcript,
                        "last_assistant_message": "好的，已停"})
        self.assertEqual(len(self.sent), 1)

    def test_tg_msg_mid_turn_before_queued_sendmessage_still_triggers(self):
        """会话忙时话题消息作为「轮中插入消息」进来：TG 消息不是本轮最后一条真实
        用户消息（后面还排了一条 SendMessage），triggered 闸仍要认出这是 TG 触发的
        一轮——不止看最后一条（见文件头部「本轮范围」注释）。"""
        p = Path(self._td.name) / "mid.jsonl"
        lines = [
            json.dumps({"type": "user", "message": {"content":
                        [{"type": "text", "text": "[TG #1] 停一下"}]}}),
            json.dumps({"type": "user", "message": {"content":
                        [{"type": "text", "text": "顺便看下另一个"}]}}),
            json.dumps({"type": "assistant", "message": {"content":
                        [{"type": "text", "text": "都处理了"}]}}),
        ]
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.run_hook({"session_id": "s1", "transcript_path": str(p),
                        "last_assistant_message": "都处理了"})
        self.assertEqual(len(self.sent), 1)

    def test_done_marker_pushed_even_without_tg_trigger(self):
        transcript = self._write_transcript("接着做吧")
        self.run_hook({"session_id": "s1", "transcript_path": transcript,
                        "last_assistant_message": "改完了\nDONE 已修好，测试全绿"})
        self.assertEqual(len(self.sent), 1)

    def test_pending_phrase_pushed(self):
        transcript = self._write_transcript("接着做吧")
        self.run_hook({"session_id": "s1", "transcript_path": transcript,
                        "last_assistant_message": "方案定了，等拍板"})
        self.assertEqual(len(self.sent), 1)

    def test_all_mode_pushes_ordinary_turn(self):
        self._patch_env("TOWER_TG_PUSH_MODE", "all")
        transcript = self._write_transcript("接着做吧")
        self.run_hook({"session_id": "s1", "transcript_path": transcript,
                        "last_assistant_message": "日常进度更新"})
        self.assertEqual(len(self.sent), 1)


class TestReplyTarget(Base):
    """本轮有 TG 入站时，reply 引用 inbox 状态文件里对应的原始 message_id；
    非 TG 轮、无匹配条目都不带 reply_parameters。TOWER_TG_INBOX_DIR 隔离到临时目录。"""

    def setUp(self):
        super().setUp()
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self._patch_env("TOWER_TG_INBOX_DIR", td.name)
        self._transcript_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._transcript_dir.cleanup)

    def _write(self, lines):
        p = Path(self._transcript_dir.name) / "t.jsonl"
        p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        return str(p)

    def test_tg_turn_replies_to_recorded_message_id(self):
        common.inbox_append("w34:p1D", 555, ts=100.0)
        transcript = self._write([
            {"type": "user", "timestamp": "1970-01-01T00:01:35.000Z",
             "message": {"content": [{"type": "text", "text": "[TG #1] 停一下"}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "好的，已停"}]}},
        ])
        self.run_hook({"session_id": "s1", "transcript_path": transcript,
                        "last_assistant_message": "好的，已停"})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.reply_targets[-1], 555)
        # 消费过了，第二次同样条件应拿不到（已被删除）
        self.assertIsNone(common.inbox_consume("w34:p1D", max_ts=10_000.0))

    def test_non_tg_turn_no_reply_and_inbox_untouched(self):
        common.inbox_append("w34:p1D", 555, ts=100.0)
        transcript = self._write([
            {"type": "user", "timestamp": "1970-01-01T00:01:35.000Z",
             "message": {"content": [{"type": "text", "text": "接着做吧"}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "日常进度"}]}},
        ])
        self.run_hook({"session_id": "s1", "transcript_path": transcript,
                        "last_assistant_message": "日常进度"})
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(self.reply_targets[-1])
        # 没被消费，条目还在
        self.assertEqual(common.inbox_consume("w34:p1D", max_ts=10_000.0), 555)

    def test_future_inbox_entry_not_matched(self):
        """inbox 里唯一条目的 ts 远晚于本轮 TG 消息(超出 5s 容差)，不该被当成引用目标。"""
        common.inbox_append("w34:p1D", 999, ts=100_000.0)
        transcript = self._write([
            {"type": "user", "timestamp": "1970-01-01T00:01:35.000Z",
             "message": {"content": [{"type": "text", "text": "[TG #1] 停一下"}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "好的"}]}},
        ])
        self.run_hook({"session_id": "s1", "transcript_path": transcript,
                        "last_assistant_message": "好的"})
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(self.reply_targets[-1])

    def test_tg_plus_sendmessage_queued_replies_to_tg_one(self):
        """话题消息 + SendMessage 排到同一轮：最后一条真实用户消息是 SendMessage(无 TG
        前缀)，仍要引用更早那条 TG 消息的 message_id，而不是无引用。"""
        common.inbox_append("w34:p1D", 777, ts=50.0)
        transcript = self._write([
            {"type": "user", "timestamp": "1970-01-01T00:00:50.000Z",
             "message": {"content": [{"type": "text", "text": "[TG #1] 停一下"}]}},
            {"type": "user", "timestamp": "1970-01-01T00:00:51.000Z",
             "message": {"content": [{"type": "text", "text": "顺便看下另一个"}]}},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "都处理了"}]}},
        ])
        self.run_hook({"session_id": "s1", "transcript_path": transcript,
                        "last_assistant_message": "都处理了"})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.reply_targets[-1], 777)


class TestCliMode(Base):
    """CLI 模式：--pane 必填，正文从 stdin 读，无参数时走 Stop hook 模式(main)不受影响。"""

    def run_cli(self, argv, text, ctx_pct=15, ctx_rc=0):
        stdin = io.StringIO(text)
        with mock.patch.object(push.subprocess, "run", side_effect=self.fake_run(ctx_pct, ctx_rc)), \
             mock.patch.object(push, "_send", side_effect=self.fake_send()), \
             mock.patch.object(push.sys, "stdin", stdin):
            push.cli_main(argv)

    def test_cli_pane_reads_stdin_and_sends(self):
        self.run_cli(["--pane", "w34:p1D"], "已修好")
        self.assertEqual(len(self.sent), 1)
        token, chat, topic, text = self.sent[0]
        self.assertEqual(topic, 18)
        lines = text.splitlines()
        self.assertEqual(lines[0], "已修好")  # 话题内不带 #id 标题
        self.assertNotIn("#1", text)
        # 无 --transcript 就不拼 ctx 占比
        self.assertNotIn("上下文已用", text)

    def test_cli_with_transcript_appends_ctx_line(self):
        self.run_cli(["--pane", "w34:p1D", "--transcript", "/fake.jsonl"], "已修好")
        self.assertEqual(len(self.sent), 1)
        text = self.sent[0][3]
        self.assertEqual(text.splitlines()[-1], "上下文已用 15% · 周额度已用 40%")

    def test_cli_empty_stdin_no_send(self):
        self.run_cli(["--pane", "w34:p1D"], "   ")
        self.assertEqual(self.sent, [])

    def test_cli_pane_not_found_no_send(self):
        self.run_cli(["--pane", "w34:no-such-pane"], "已修好")
        self.assertEqual(self.sent, [])

    def test_cli_missing_pane_arg_raises_systemexit(self):
        with self.assertRaises(SystemExit):
            push.cli_main([])

    def test_dispatch_no_args_uses_stop_hook_mode(self):
        """`_dispatch([])` 走 main()（Stop hook 行为不变）。"""
        with mock.patch.object(push, "main") as mock_main, \
             mock.patch.object(push, "cli_main") as mock_cli:
            push._dispatch([])
        mock_main.assert_called_once()
        mock_cli.assert_not_called()

    def test_dispatch_with_args_uses_cli_mode(self):
        with mock.patch.object(push, "main") as mock_main, \
             mock.patch.object(push, "cli_main") as mock_cli:
            push._dispatch(["--pane", "w34:p1D"])
        mock_cli.assert_called_once_with(["--pane", "w34:p1D"])
        mock_main.assert_not_called()


class TestBarkOnEveryPush(Base):
    """2026-09-13 用户定：去掉 is_key_turn 闸，每条真正推送的话题消息都推 Bark。"""

    def test_plain_turn_still_calls_notify_task(self):
        with mock.patch.object(push, "notify_task") as bark_mock:
            self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                            "last_assistant_message": "普通进展"})
        bark_mock.assert_called_once_with(self.tasks[0], "普通进展")

    def test_done_turn_also_calls_notify_task(self):
        with mock.patch.object(push, "notify_task") as bark_mock:
            self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                            "last_assistant_message": "DONE 已修好"})
        bark_mock.assert_called_once_with(self.tasks[0], "DONE 已修好")

    def test_no_send_no_notify(self):
        self.tasks = []
        with mock.patch.object(push, "notify_task") as bark_mock:
            self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                            "last_assistant_message": "已修好"})
        bark_mock.assert_not_called()

    def test_notify_task_exception_does_not_block_send(self):
        with mock.patch.object(push, "notify_task", side_effect=RuntimeError("boom")):
            self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                            "last_assistant_message": "已修好"})
        self.assertEqual(len(self.sent), 1)


class TestBarkOnSendFailure(Base):
    """2026-09-14 用户定：_send 重试仍失败**不再**额外发 Bark——Stop hook 8s 预算太紧，
    实际上很难吃满几次重试，几乎每次网络抖动都会触发，变成骚扰通知。退回到「只记日志，
    不主动推」（跟每条消息都有的 notify_task 例行副本是两回事，那个不受影响）。"""

    def test_send_exhausted_no_longer_fires_extra_bark_only_logs(self):
        self.assertFalse(hasattr(push, "notify"), "notify 不该再被 import——失败不推的功能已撤")
        with mock.patch.object(push, "notify_task") as routine_bark:
            self.run_hook({"session_id": "s1", "transcript_path": "/fake.jsonl",
                            "last_assistant_message": "已修好"},
                           send_exc=TimeoutError("timed out"))
        routine_bark.assert_called_once()  # 例行副本照常，跟发送成不成功无关
        self.assertTrue(any("err=TimeoutError" in ln for ln in self.log_lines()))


class TestSendDeadlineWiring(Base):
    """push_text 传给 _send 的 deadline 压在 _START + TIMEOUT_TOTAL 内，不是空转。"""

    def test_send_called_with_deadline_within_budget(self):
        captured = {}

        def _send(token, chat, topic, text, reply_to=None, deadline=None):
            captured["deadline"] = deadline
            self.sent.append((token, chat, topic, text))

        with mock.patch.object(push.subprocess, "run", side_effect=self.fake_run()), \
             mock.patch.object(push, "_send", side_effect=_send), \
             mock.patch.object(push.sys, "stdin", io.StringIO(json.dumps(
                 {"session_id": "s1", "transcript_path": "/fake.jsonl",
                  "last_assistant_message": "已修好"}))):
            push.main()
        self.assertIsNotNone(captured["deadline"])
        self.assertLessEqual(captured["deadline"], push._START + push.TIMEOUT_TOTAL + 0.01)


class TestFailOpen(unittest.TestCase):
    def test_bad_json_stdin_silent_exit0(self):
        with mock.patch.object(push.sys, "stdin", io.StringIO("not json")):
            push.main()  # 不抛异常即通过

    def test_subprocess_exception_fail_open(self):
        payload = json.dumps({"session_id": "s1", "transcript_path": "/fake.jsonl",
                               "last_assistant_message": "好了"})

        def boom(cmd, **kw):
            raise OSError("boom")

        with mock.patch.object(push.subprocess, "run", side_effect=boom), \
             mock.patch.object(push.sys, "stdin", io.StringIO(payload)):
            push.main()  # tasks 拿不到 -> 空列表 -> 无任务 -> 静默返回


if __name__ == "__main__":
    unittest.main()
