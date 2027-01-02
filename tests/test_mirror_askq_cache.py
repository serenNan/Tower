"""未答题缓存按 transcript 版本复用，屏幕仍独立决定等确认。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.test_mirror_approve import ASK, QS
from tests import test_mirror_sessions  # 初始化 scripts 导入路径
import tower_app.features.web.chat.mirror_askq as askq
import tower_app.features.web.core.mirror_approve as ap


class TestPendingCache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "session.jsonl"
        self.pane = {"id": "w1:p1", "agent": "claude"}
        patch = mock.patch.object(askq.tr, "transcript_path", return_value=str(self.path))
        patch.start()
        self.addCleanup(patch.stop)
        self.write()

    def write(self, *blocks):
        self.path.write_text("\n".join(json.dumps({"message": {"content": [b]}}) for b in blocks))

    def use(self, qid="t1"):
        return {"type": "tool_use", "id": qid, "name": "AskUserQuestion", "input": {"questions": QS}}

    def test_hit_both_interfaces_and_isolate_mutation(self):
        self.write(self.use())
        with mock.patch.object(askq.tr, "_tail_lines", wraps=askq.tr._tail_lines) as read:
            got = askq.pending(self.pane)
            got[0]["options"][0]["label"] = "污染"
            self.assertEqual(askq.pending(self.pane, with_id=True), ("t1", QS))
            self.assertEqual(askq.pending(self.pane), QS)
        self.assertEqual(read.call_count, 1)

    def test_none_is_cached(self):
        with mock.patch.object(askq.tr, "_tail_lines", wraps=askq.tr._tail_lines) as read:
            self.assertIsNone(askq.pending(self.pane))
            self.assertIsNone(askq.pending(self.pane, with_id=True))
        self.assertEqual(read.call_count, 1)

    def test_size_and_mtime_invalidate(self):
        self.write(self.use())
        with mock.patch.object(askq.tr, "_tail_lines", wraps=askq.tr._tail_lines) as read:
            self.assertEqual(askq.pending(self.pane, with_id=True)[0], "t1")
            stamp = self.path.stat().st_mtime_ns
            self.write(self.use("t2"))
            os.utime(self.path, ns=(stamp + 1_000_000, stamp + 1_000_000))
            self.assertEqual(askq.pending(self.pane, with_id=True)[0], "t2")
            self.write(self.use("t2"), {"type": "tool_result", "tool_use_id": "t2"})
            self.assertIsNone(askq.pending(self.pane))
        self.assertEqual(read.call_count, 3)

    def test_read_failure_does_not_stick(self):
        self.write(self.use())
        with mock.patch.object(askq.tr, "_tail_lines", side_effect=OSError("busy")):
            self.assertIsNone(askq.pending(self.pane))
        self.assertEqual(askq.pending(self.pane), QS)
        self.path.unlink()
        self.assertIsNone(askq.pending(self.pane))

    def test_changed_during_read_is_not_cached(self):
        self.write(self.use())
        original = askq.tr._tail_lines

        def changing(path):
            lines = original(path)
            self.write()
            return lines

        with mock.patch.object(askq.tr, "_tail_lines", side_effect=changing):
            askq.pending(self.pane)
        self.assertIsNone(askq.pending(self.pane))

    def test_cache_has_capacity_bound(self):
        with mock.patch.object(askq.tr, "_tail_lines", wraps=askq.tr._tail_lines) as read:
            first = self.path
            for i in range(askq._LIMIT + 2):
                self.path = first.with_name(f"{i}.jsonl")
                self.write(self.use())
                with mock.patch.object(askq.tr, "transcript_path", return_value=str(self.path)):
                    askq.pending(self.pane)
            with mock.patch.object(askq.tr, "transcript_path", return_value=str(first.with_name("0.jsonl"))):
                askq.pending(self.pane)
        self.assertEqual(read.call_count, askq._LIMIT + 3)
        self.assertGreaterEqual(askq._LIMIT, 100)  # 少于同时开着的会话数，每轮都会把所有记录重读一遍

    def test_screen_changes_without_transcript_change(self):
        self.write(self.use())
        with mock.patch.object(askq.tr, "_tail_lines", wraps=askq.tr._tail_lines) as read, \
                mock.patch.object(ap, "read_screen", side_effect=[ASK, "已继续执行\n❯ "]) as screen:
            self.assertTrue(ap.waiting_ask(self.pane))
            self.assertFalse(ap.waiting_ask(self.pane))
        self.assertEqual((read.call_count, screen.call_count), (1, 2))

    def test_codex_never_reads_claude_transcript(self):
        with mock.patch.object(askq.tr, "_tail_lines") as read:
            self.assertIsNone(askq.pending({"agent": "codex"}))
        read.assert_not_called()
