"""ctx_nudge.py 的单测：mock 掉 ctx.py 子进程调用，TOWER_CTX_NUDGE_FILE 指向临时文件隔离，
不碰真实 .local/ctx-nudge.json。"""
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/central-hub/scripts/ctx_nudge.py"

_spec = importlib.util.spec_from_file_location("ctx_nudge", SCRIPT)
nudge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nudge)


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.state_path = Path(td.name) / "ctx-nudge.json"
        old = os.environ.get("TOWER_CTX_NUDGE_FILE")
        os.environ["TOWER_CTX_NUDGE_FILE"] = str(self.state_path)
        self.addCleanup(lambda: (os.environ.pop("TOWER_CTX_NUDGE_FILE", None) if old is None
                                  else os.environ.__setitem__("TOWER_CTX_NUDGE_FILE", old)))

    def run_with_pct(self, pct, session="s1", rc=0):
        payload = json.dumps({"transcript_path": "/fake/t.jsonl", "session_id": session})
        line = f"_上下文已用 {pct}% · 周额度已用 40%_\n" if pct is not None else ""

        def fake_run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, rc, line, "")

        buf = io.StringIO()
        with mock.patch.object(nudge.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(nudge.sys, "stdin", io.StringIO(payload)), redirect_stdout(buf):
            nudge.main()
        out = buf.getvalue().strip()
        return json.loads(out) if out else None

    def state(self):
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except Exception:
            return {}


class TestThreshold(Base):
    def test_below_threshold_no_output(self):
        self.assertIsNone(self.run_with_pct(10))
        self.assertEqual(self.state(), {})

    def test_at_threshold_emits(self):
        r = self.run_with_pct(15)
        self.assertIn("上下文已用 15%", r["hookSpecificOutput"]["additionalContext"])
        self.assertIn("/compact", r["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.state(), {"s1": 15})

    def test_ctx_fetch_failure_no_output(self):
        self.assertIsNone(self.run_with_pct(None, rc=1))
        self.assertEqual(self.state(), {})


class TestThrottle(Base):
    def test_same_tier_only_once(self):
        self.assertIsNotNone(self.run_with_pct(16))
        self.assertIsNone(self.run_with_pct(18))
        self.assertEqual(self.state(), {"s1": 15})

    def test_next_tier_emits_again(self):
        self.assertIsNotNone(self.run_with_pct(16))
        r = self.run_with_pct(21)
        self.assertIsNotNone(r)
        self.assertEqual(self.state(), {"s1": 20})

    def test_jump_across_tiers_only_once(self):
        r = self.run_with_pct(27)
        self.assertIsNotNone(r)
        self.assertEqual(self.state(), {"s1": 25})
        self.assertIsNone(self.run_with_pct(29))


class TestPerSession(Base):
    def test_sessions_are_independent(self):
        self.assertIsNotNone(self.run_with_pct(16, session="a"))
        self.assertIsNotNone(self.run_with_pct(16, session="b"))
        self.assertEqual(self.state(), {"a": 15, "b": 15})


class TestFailOpen(unittest.TestCase):
    def test_bad_json_stdin_silent(self):
        buf = io.StringIO()
        with mock.patch.object(nudge.sys, "stdin", io.StringIO("not json")), redirect_stdout(buf):
            nudge.main()
        self.assertEqual(buf.getvalue(), "")

    def test_subprocess_exception_fail_open(self):
        payload = json.dumps({"transcript_path": "/fake/t.jsonl", "session_id": "s1"})
        buf = io.StringIO()

        def boom(cmd, **kw):
            raise OSError("boom")

        with mock.patch.object(nudge.subprocess, "run", side_effect=boom), \
             mock.patch.object(nudge.sys, "stdin", io.StringIO(payload)), redirect_stdout(buf):
            nudge.main()
        self.assertEqual(buf.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
