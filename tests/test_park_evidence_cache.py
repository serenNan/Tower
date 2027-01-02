"""停放资格证据：记录没变时不重复解析尾部；记录一变、或子会话目录有新动静，结论立刻跟上。"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import tower_app.features.sessions.session_evidence as ev


def line(**row):
    return json.dumps(row) + "\n"


USE = line(type="assistant", parentUuid=None, message={"role": "assistant", "content": [
    {"type": "tool_use", "id": "t1", "name": "Bash", "input": {}}]})
DONE = line(type="user", parentUuid="x", message={"role": "user", "content": [
    {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]})


class EvidenceCacheTest(unittest.TestCase):
    def setUp(self):
        ev._SUMMARY.clear()
        self.addCleanup(ev._SUMMARY.clear)
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="park-ev-")))
        self.path = self.dir / "s1.jsonl"
        self.path.write_text(USE + DONE)

    def check(self):
        return ev.check({"transcript": str(self.path), "runtime": "claude"}, park_at=None)

    def test_unchanged_record_is_parsed_once(self):
        with mock.patch.object(ev, "_rows", wraps=ev._rows) as rows:
            self.assertEqual(self.check()["verdict"], "ok")
            self.assertEqual(self.check()["verdict"], "ok")
        self.assertEqual(rows.call_count, 1)

    def test_appended_record_is_reparsed(self):
        self.assertEqual(self.check()["verdict"], "ok")
        with open(self.path, "a") as f:
            f.write(line(type="assistant", parentUuid="y", message={"role": "assistant", "content": [
                {"type": "tool_use", "id": "t2", "name": "Bash", "input": {}}]}))
        got = self.check()
        self.assertEqual((got["verdict"], got["pending_calls"]), ("refuse", 1))

    def test_fresh_subagent_still_blocks_with_cached_record(self):
        self.assertEqual(self.check()["verdict"], "ok")
        sub = self.dir / "s1" / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-a.jsonl").write_text("{}\n")
        os.utime(sub / "agent-a.jsonl", (time.time(), time.time()))
        got = self.check()
        self.assertEqual((got["verdict"], got["background"]), ("refuse", True))


if __name__ == "__main__":
    unittest.main()
