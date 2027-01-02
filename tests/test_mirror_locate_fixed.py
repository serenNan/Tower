"""Claude 记录文件位置固定：文件还在就复用上次找到的路径（不每 2 秒全盘 glob）；文件没了立刻重找。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.core.mirror_locate as loc

SID = "0b0e1c2d-1111-2222-3333-444455556666"


class FixedTranscriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        env = {"TOWER_CLAUDE_PROJECTS": str(self.tmp)}
        self.enterContext(mock.patch.dict(os.environ, env))
        os.environ.pop("TOWER_TRANSCRIPT_TTL", None)
        self.enterContext(mock.patch.dict(loc._TP, clear=True))
        self.clock = self.enterContext(mock.patch.object(loc.time, "monotonic", return_value=100.0))
        self.path = self.tmp / "-Users-x-proj" / f"{SID}.jsonl"
        self.path.parent.mkdir()
        self.path.write_text("{}\n")
        self.pane = {"agent": "claude", "sid": SID}

    def test_existing_file_reused_past_short_ttl(self):
        self.assertEqual(loc.transcript_path(self.pane), str(self.path))
        self.clock.return_value = 130.0
        with mock.patch.object(loc.glob, "glob", side_effect=AssertionError("不该重扫")):
            self.assertEqual(loc.transcript_path(self.pane), str(self.path))

    def test_missing_file_rescans(self):
        loc.transcript_path(self.pane)
        self.path.unlink()
        self.assertIsNone(loc.transcript_path(self.pane))

    def test_codex_keeps_short_ttl(self):
        self.assertEqual(loc.ttl("codex"), loc.TTL)
        self.assertEqual(loc.ttl("claude"), loc.FIXED_TTL)
        with mock.patch.dict(os.environ, {"TOWER_TRANSCRIPT_TTL": "0"}):
            self.assertEqual(loc.ttl("claude"), 0.0)


if __name__ == "__main__":
    unittest.main()
