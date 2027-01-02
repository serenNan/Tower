"""ctx_codex.py 的单测：用 fixture rollout + 临时假 jsonl 跑，不碰真实 Codex 会话。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_app import ctx
from tower_app.features.sessions import ctx_codex

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "codex_rollout.jsonl"


def _jsonl(records):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
    for r in records:
        f.write(json.dumps(r) + "\n")
    f.close()
    return f.name


class TestIsRollout(unittest.TestCase):
    def test_codex_rollout_true(self):
        self.assertTrue(ctx_codex.is_rollout(str(FIXTURE)))

    def test_claude_transcript_false(self):
        p = _jsonl([{"type": "user", "message": {"role": "user", "content": "hi"}}])
        self.addCleanup(os.unlink, p)
        self.assertFalse(ctx_codex.is_rollout(p))

    def test_missing_file_false(self):
        self.assertFalse(ctx_codex.is_rollout("/no/such/file.jsonl"))

    def test_none_path_false(self):
        self.assertFalse(ctx_codex.is_rollout(None))


class TestCodexStatus(unittest.TestCase):
    def test_full_line_from_fixture(self):
        got = ctx_codex.codex_status(str(FIXTURE), "/Users/x/Projects/Tower")
        self.assertEqual(got, "🤖 gpt-6-astra  🧠 medium  📁 Tower  ⚡ 44%  📅 15%")

    def test_window_change_shifts_percent(self):
        """window 取自 rollout 本身,不写死:换一组数字结果跟着变。"""
        records = [
            {"type": "session_meta", "payload": {"id": "t1"}},
            {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "T1"}},
            {"type": "turn_context", "payload": {"turn_id": "T1", "model": "m1", "effort": "low"}},
            {"type": "event_msg", "payload": {"type": "token_count",
                "info": {"last_token_usage": {"total_tokens": 20000},
                         "model_context_window": 100000},
                "rate_limits": {"primary": {"used_percent": 5.0}}}},
        ]
        p = _jsonl(records)
        self.addCleanup(os.unlink, p)
        got = ctx_codex.codex_status(p, "/x/proj")
        # (20000-12000)/(100000-12000) = 8000/88000 = 9.09% -> 9%
        self.assertIn("⚡ 9%", got)

        records[-1]["payload"]["info"]["model_context_window"] = 50000
        p2 = _jsonl(records)
        self.addCleanup(os.unlink, p2)
        got2 = ctx_codex.codex_status(p2, "/x/proj")
        # (20000-12000)/(50000-12000) = 8000/38000 = 21.05% -> 21%
        self.assertIn("⚡ 21%", got2)
        self.assertNotEqual(got, got2)

    def test_missing_token_count_omits_ctx_and_quota(self):
        records = [
            {"type": "session_meta", "payload": {"id": "t1"}},
            {"type": "event_msg", "payload": {"type": "task_started", "turn_id": "T1"}},
            {"type": "turn_context", "payload": {"turn_id": "T1", "model": "m1", "effort": "low"}},
        ]
        p = _jsonl(records)
        self.addCleanup(os.unlink, p)
        got = ctx_codex.codex_status(p, "/x/proj")
        self.assertEqual(got, "🤖 m1  🧠 low  📁 proj")

    def test_missing_effort_omits_that_segment(self):
        records = [
            {"type": "session_meta", "payload": {"id": "t1"}},
            {"type": "turn_context", "payload": {"turn_id": "T1", "model": "m1"}},
        ]
        p = _jsonl(records)
        self.addCleanup(os.unlink, p)
        got = ctx_codex.codex_status(p, None)
        self.assertEqual(got, "🤖 m1")

    def test_all_missing_returns_empty(self):
        p = _jsonl([{"type": "session_meta", "payload": {"id": "t1"}}])
        self.addCleanup(os.unlink, p)
        self.assertEqual(ctx_codex.codex_status(p, None), "")

    def test_never_raises_on_bad_file(self):
        self.assertEqual(ctx_codex.codex_status("/no/such/file.jsonl", None), "")

    def test_low_left_red_dot(self):
        records = [
            {"type": "session_meta", "payload": {"id": "t1"}},
            {"type": "turn_context", "payload": {"turn_id": "T1", "model": "m1", "effort": "low"}},
            {"type": "event_msg", "payload": {"type": "token_count",
                "info": {"last_token_usage": {"total_tokens": 240000},
                         "model_context_window": 258400},
                "rate_limits": {"primary": {"used_percent": 10.0}}}},
        ]
        p = _jsonl(records)
        self.addCleanup(os.unlink, p)
        got = ctx_codex.codex_status(p, "/x")
        self.assertTrue(got.startswith("🔴 "))


class TestStatusLineDispatch(unittest.TestCase):
    def test_rollout_dispatches_to_codex_status(self):
        got = ctx.status_line(str(FIXTURE), "/Users/x/Projects/Tower")
        self.assertEqual(got, "🤖 gpt-6-astra  🧠 medium  📁 Tower  ⚡ 44%  📅 15%")

    def test_none_path_not_treated_as_rollout(self):
        with mock.patch.object(ctx, "_effort", return_value=None):
            got = ctx.status_line(None, "/Users/x/Projects/Tower", pid=1)
        # 没有 transcript 时走 Claude 分支(不抛异常),只剩 folder 段
        self.assertEqual(got, "📁 Tower")


if __name__ == "__main__":
    unittest.main()
