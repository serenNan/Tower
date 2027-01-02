"""认不出后台命令时：停放照样可点，但先把话说清楚，由用户决定。"""
import json
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

import tower_plugins.parking.mirror_park_button as button
import tower_plugins.parking.park_batch as batch
import tower_app.features.sessions.session_evidence as ev
import tower_plugins.parking.park_hub as hub
import tower_plugins.parking.park_initiate as initiate
import tower_plugins.parking.park_service as service

NOTE = "看不出"


def codex_rows(age):
    at = datetime.fromtimestamp(time.time() - age, timezone.utc).isoformat().replace("+00:00", "Z")

    def row(**payload):
        return {"timestamp": at, "type": "response_item", "payload": payload}
    return [row(type="function_call", name="exec_command", call_id="c1", arguments=json.dumps({"cmd": "npm run dev"})),
            row(type="function_call_output", call_id="c1",
                output="Chunk ID: a1\nWall time: 1.0 seconds\nProcess running with session ID 42\nOutput:\n")]


PI = [{"type": "session"}, {"type": "message", "message": {"role": "user", "content": "hi"}}]
CLAUDE = [{"type": "user", "parentUuid": None, "message": {"role": "user", "content": "hi"}}]


class NoticeTest(unittest.TestCase):
    def eligible(self, rows, runtime):
        ev._SUMMARY.clear()
        self.addCleanup(ev._SUMMARY.clear)
        path = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="park-un-"))) / "s1.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return service.eligible({"pane": "w1:p1", "transcript": str(path), "runtime": runtime})

    def test_unlisted_tool_can_park_but_says_so(self):
        got = self.eligible(PI, "pi")
        self.assertTrue(got["eligible"])
        self.assertIn(NOTE, got["notice"])

    def test_codex_command_gone_silent(self):
        got = self.eligible(codex_rows(3600), "codex")
        self.assertTrue(got["eligible"])
        self.assertIn("1 条后台命令", got["notice"])

    def test_still_running_is_refused_not_asked(self):
        got = self.eligible(codex_rows(60), "codex")
        self.assertFalse(got["eligible"])
        self.assertNotIn("notice", got)

    def test_nothing_to_say_when_the_record_is_clear(self):
        self.assertEqual(self.eligible(CLAUDE, "claude")["notice"], "")
        self.assertEqual(self.eligible(codex_rows(60)[:0] + [{"type": "session_meta", "payload": {}}], "codex")["notice"], "")


    def test_cached_record_still_turns_silent_with_time(self):
        self.assertFalse(self.eligible(codex_rows(60), "codex")["eligible"])
        path = next(iter(ev._SUMMARY))
        with mock.patch.object(ev, "_rows", side_effect=AssertionError("应走缓存")), \
                mock.patch.object(ev.time, "time", return_value=time.time() + 3600):
            self.assertIn(NOTE, ev.check({"transcript": path, "runtime": "codex"})["notice"])


class ConfirmTest(unittest.TestCase):
    """确认那一刻才冒出来的提示：没看过就先退回去。"""

    def start(self, notice, **kw):
        info = {"record": {}, "task": {}, "notice": notice}
        with mock.patch.object(initiate, "check", return_value=(202, info)), \
                mock.patch.object(initiate, "ensure_space", side_effect=RuntimeError("往下走了")), \
                mock.patch("tower_plugins.parking.park_hub.resolve", side_effect=RuntimeError("往下走了")):
            return initiate.start("w1:p1", **kw)

    def test_unseen_note_is_sent_back(self):
        code, got = self.start("看不出")
        self.assertEqual((code, got["notice"]), (409, "看不出"))

    def test_goes_on_when_seen_or_nothing_to_say(self):
        for kw in ({"notice": "看不出", "seen": True}, {"notice": ""}):
            with self.assertRaisesRegex(RuntimeError, "往下走了"):
                self.start(**kw)

    def test_body(self):
        self.assertTrue(hub.park_body({"confirm": True, "seen": True})[0])
        for bad in (False, None, 1, "x"):
            self.assertEqual(hub.park_body({"confirm": True, "seen": bad})[0], False, bad)


class DialogTest(unittest.TestCase):
    def test_note_only_when_unknown(self):
        self.assertNotIn("pk-note", button.dialog({"eligible": True, "notice": ""}))
        got = button.dialog({"eligible": True, "notice": "看不出<b>"})
        self.assertIn("看不出&lt;b&gt;", got)
        self.assertIn("确认停放", got)


class BatchTest(unittest.TestCase):
    ROW = {"id": "5", "title": "甲", "pane": "w1:p5", "ok": True, "reason": "", "notice": "看不出"}

    def apply(self, **kw):
        with mock.patch.object(batch, "ledger_tasks", return_value=[]), \
                mock.patch.object(batch.park_initiate, "start", return_value=(202, {"park_id": "pk"})) as start:
            return batch.apply([self.ROW], "work", None, **kw)[0], start

    def test_preview_tells_and_apply_waits_for_the_user(self):
        self.assertIn("要先问用户：看不出", batch.line(self.ROW))
        row, start = self.apply()
        start.assert_not_called()
        self.assertIn("不能停：看不出", batch.line(row))

    def test_goes_ahead_once_the_user_agreed(self):
        row, start = self.apply(unknown_ok=True)
        start.assert_called_once()
        self.assertIn("已发起 pk", batch.line(row))

    def test_check_passes_the_note_on(self):
        with mock.patch.object(batch.park_initiate, "check", return_value=(202, {"notice": "看不出"})):
            row = batch.verdict({"id": 5, "title": "甲", "hub": "work"}, "w1:p5")
        self.assertEqual((row["ok"], row["notice"]), (True, "看不出"))


if __name__ == "__main__":
    unittest.main()
