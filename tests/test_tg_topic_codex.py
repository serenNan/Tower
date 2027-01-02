"""tg_topic_codex.py（Codex Stop hook 分支）的单测：mock subprocess（tasks.py/ctx.py）
与网络发送 _send，TOWER_TG_PUSH_LOG / TOWER_TG_PUSH_SEEN 指临时文件隔离，不真调 Bot
API、不碰真实 .local 目录。跟 test_tg_topic_push.py 用同一套 mock 手法（同一个 push
模块对象，import 一次即含 tg_topic_codex 子模块）。"""
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/telegram/tg_topic_push.py"
COMMON_SCRIPT = REPO / "tower_plugins/telegram/tg_topic_common.py"

_spec = importlib.util.spec_from_file_location("tg_topic_push", SCRIPT)
push = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(push)
codex = push.tg_topic_codex

_common_spec = importlib.util.spec_from_file_location("tg_topic_common_for_codex_test", COMMON_SCRIPT)
common = importlib.util.module_from_spec(_common_spec)
_common_spec.loader.exec_module(common)


def make_task(**kw):
    task = {"id": 1, "title": "codex 会话", "space": "w2M", "pane": "w34:pC1",
            "agent": "", "session": "s1", "repo": "", "report": "",
            "state": "running", "topic": 18, "runtime": "codex"}
    task.update(kw)
    return task


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.log_path = Path(td.name) / "tg-topic-push.log"
        self.seen_path = Path(td.name) / "tg-topic-push-seen.json"
        self._patch_env("TOWER_TG_PUSH_LOG", str(self.log_path))
        self._patch_env("TOWER_TG_PUSH_SEEN", str(self.seen_path))
        self._patch_env("TELEGRAM_BOT_TOKEN", "fake-token")
        self._patch_env("TOWER_TG_CHAT", "-100555000111")  # 假话题群号
        self._patch_env("HERDR_PANE_ID", "w34:pC1")
        self._patch_env("CODEX_SESSION_ID", "wrong-session-should-be-ignored")
        self._patch_env("TOWER_TG_PUSH_MODE", None)  # 默认 all
        self.tasks = [make_task()]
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
                return subprocess.CompletedProcess(cmd, 0, "{}", "")
            if str(push.CTX_PY) in cmd:
                if ctx_rc != 0:
                    return subprocess.CompletedProcess(cmd, ctx_rc, "", "")
                out = f"🤖 gpt-6-astra  🧠 medium  📁 proj  ⚡ {ctx_pct}%  📅 40%\n"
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
            push._dispatch(["--runtime", "codex"])

    def log_lines(self):
        try:
            return self.log_path.read_text(encoding="utf-8").splitlines()
        except Exception:
            return []


def _rollout(lines):
    p = Path(tempfile.mkstemp(suffix=".jsonl")[1])
    p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    return str(p)


SESSION_META = {"type": "session_meta", "payload": {"id": "thread-1", "cwd": "/x"}}


def _task_started(turn_id):
    return {"type": "event_msg", "payload": {"type": "task_started", "turn_id": turn_id}}


def _turn_context(turn_id, model="gpt-6-astra", effort="medium"):
    return {"type": "turn_context", "payload": {"turn_id": turn_id, "model": model, "effort": effort}}


def _user(text, ts=None):
    rec = {"type": "response_item", "payload": {"type": "message", "role": "user",
                                                 "content": [{"type": "input_text", "text": text}]}}
    if ts:
        rec["timestamp"] = ts
    return rec


def _assistant(text):
    return {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                  "content": [{"type": "output_text", "text": text}]}}


class TestCodexPush(Base):
    def test_pushes_with_header_and_ctx_tail(self):
        rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1"),
                             _user("查下进度"), _assistant("查到了")])
        self.run_hook({"session_id": "s1", "turn_id": "T1", "transcript_path": rollout,
                        "cwd": "/x", "last_assistant_message": "查到了，已经修好"})
        self.assertEqual(len(self.sent), 1)
        text = self.sent[0][3]
        lines = text.splitlines()
        self.assertEqual(lines[0], "查到了，已经修好")  # 话题内不带 #id 标题
        self.assertEqual(lines[-1], "🤖 gpt-6-astra  🧠 medium  📁 proj  ⚡ 15%  📅 40%")

    def test_herdr_pane_id_used_not_codex_session_id_env(self):
        """环境里有一个错误的 CODEX_SESSION_ID，仍按 HERDR_PANE_ID 命中 pane。"""
        rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1"),
                             _user("hi"), _assistant("hi back")])
        self.run_hook({"session_id": "totally-different-session", "turn_id": "T1",
                        "transcript_path": rollout, "last_assistant_message": "hi back"})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][2], 18)

    def test_no_task_match_silent_exit0_stdout_empty(self):
        """台账未命中：真跑子进程，断言 stdout 恒空、exit 0。"""
        with tempfile.TemporaryDirectory() as td:
            tasks_file = Path(td) / "tasks.json"
            rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1"),
                                 _user("hi"), _assistant("hi back")])
            env = dict(os.environ)
            env["TOWER_TASKS_FILE"] = str(tasks_file)
            env["TOWER_TG_PUSH_LOG"] = str(Path(td) / "push.log")
            env["TOWER_TG_PUSH_SEEN"] = str(Path(td) / "seen.json")
            env.pop("HERDR_PANE_ID", None)
            payload = json.dumps({"session_id": "s-none", "turn_id": "T1",
                                   "transcript_path": rollout, "last_assistant_message": "好了"})
            result = subprocess.run([sys.executable, str(SCRIPT), "--runtime", "codex"],
                                     input=payload, capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")

    def test_dedup_same_session_turn_not_pushed_twice(self):
        rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1"),
                             _user("hi"), _assistant("hi back")])
        payload = {"session_id": "s1", "turn_id": "T1", "transcript_path": rollout,
                   "last_assistant_message": "好了"}
        self.run_hook(payload)
        self.run_hook(payload)
        self.assertEqual(len(self.sent), 1)

    def test_body_falls_back_to_rollout_assistant_text_when_empty(self):
        rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1"),
                             _user("hi"), _assistant("从 rollout 里取的正文")])
        self.run_hook({"session_id": "s1", "turn_id": "T1", "transcript_path": rollout,
                        "last_assistant_message": ""})
        self.assertEqual(len(self.sent), 1)
        self.assertIn("从 rollout 里取的正文", self.sent[0][3])

    def test_empty_body_no_send(self):
        rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1")])
        self.run_hook({"session_id": "s1", "turn_id": "T1", "transcript_path": rollout,
                        "last_assistant_message": "   "})
        self.assertEqual(self.sent, [])


class TestCodexPushMode(Base):
    def setUp(self):
        super().setUp()
        self._patch_env("TOWER_TG_PUSH_MODE", "triggered")

    def test_steered_tg_message_in_current_turn_pushed(self):
        """Codex 忙时收到话题消息 steer 进当前轮(不像 Claude 排到下一轮)：本轮范围
        内出现 [TG # 前缀的用户文本就该放行。"""
        rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1"),
                             _user("正常需求"), _user("[TG #1] 插一句"),
                             _assistant("都处理了")])
        self.run_hook({"session_id": "s1", "turn_id": "T1", "transcript_path": rollout,
                        "last_assistant_message": "都处理了"})
        self.assertEqual(len(self.sent), 1)

    def test_ordinary_turn_without_trigger_not_pushed(self):
        rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1"),
                             _user("正常需求"), _assistant("日常进度")])
        self.run_hook({"session_id": "s1", "turn_id": "T1", "transcript_path": rollout,
                        "last_assistant_message": "日常进度"})
        self.assertEqual(self.sent, [])

    def test_done_marker_pushed_without_tg_trigger(self):
        rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1"),
                             _user("正常需求"), _assistant("改完了")])
        self.run_hook({"session_id": "s1", "turn_id": "T1", "transcript_path": rollout,
                        "last_assistant_message": "改完了\nDONE 已修好"})
        self.assertEqual(len(self.sent), 1)


class TestCodexReplyTarget(Base):
    def setUp(self):
        super().setUp()
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self._patch_env("TOWER_TG_INBOX_DIR", td.name)

    def test_reply_target_from_inbox(self):
        common.inbox_append("w34:pC1", 888, ts=100.0)
        rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1"),
                             _user("[TG #1] 停一下", ts="1970-01-01T00:01:35.000Z"),
                             _assistant("好的，已停")])
        self.run_hook({"session_id": "s1", "turn_id": "T1", "transcript_path": rollout,
                        "last_assistant_message": "好的，已停"})
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.reply_targets[-1], 888)
        self.assertIsNone(common.inbox_consume("w34:pC1", max_ts=10_000.0))

    def test_non_tg_turn_no_reply(self):
        common.inbox_append("w34:pC1", 888, ts=100.0)
        rollout = _rollout([SESSION_META, _task_started("T1"), _turn_context("T1"),
                             _user("接着做吧"), _assistant("日常进度")])
        self.run_hook({"session_id": "s1", "turn_id": "T1", "transcript_path": rollout,
                        "last_assistant_message": "日常进度"})
        self.assertEqual(len(self.sent), 1)
        self.assertIsNone(self.reply_targets[-1])


class TestTurnScope(unittest.TestCase):
    """本轮范围定位(_turn_start_index)与真实用户文本过滤(_user_input_text)。"""

    def test_environment_block_not_counted_as_user_text(self):
        records = [SESSION_META, _task_started("T1"), _turn_context("T1"),
                   _user("<environment_context>foo</environment_context>"),
                   _user("真实请求")]
        got = codex.current_turn_user_texts(records, "T1")
        self.assertEqual([t for _, t in got], ["真实请求"])

    def test_turn_id_not_found_falls_back_to_last_task_started(self):
        records = [SESSION_META, _task_started("T1"), _turn_context("T1"), _user("第一轮"),
                   _task_started("T2"), _turn_context("T2"), _user("第二轮")]
        got = codex.current_turn_user_texts(records, "no-such-turn")
        self.assertEqual([t for _, t in got], ["第二轮"])


if __name__ == "__main__":
    unittest.main()
