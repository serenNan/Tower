"""会话状态补刷：真写临时目录里的状态文件，herdr 全 mock。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.status_refresh as sr


def said(text):
    return json.dumps({"type": "assistant", "timestamp": "2026-12-22T12:00:00.000Z",
                       "message": {"id": text, "content": [{"type": "text", "text": text}]}}, ensure_ascii=False) + "\n"


class TickTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        self.tp = root / "projects" / "proj" / "sid-1.jsonl"
        self.tp.parent.mkdir(parents=True)
        self.state = root / "status" / "sid-1.json"
        self.panes = [{"pane_id": "w1:p1", "cwd": "/x", "agent_session": {"value": "sid-1"}}, {"pane_id": "w1:p2"}]
        for p in (mock.patch.dict(os.environ, {"TOWER_BOARD_STATUS_DIR": str(root / "status"), "CLAUDE_PROJECTS_DIR": str(root / "projects")}),
                  mock.patch.object(sr.pb, "_herdr", side_effect=self.herdr)):
            p.start()
            self.addCleanup(p.stop)
        self.calls = []

    def herdr(self, *args):
        self.calls.append(args)
        return json.dumps({"result": {"panes": self.panes}}) if self.panes is not None else None

    def test_mid_turn_text_reaches_status_without_hook(self):
        self.tp.write_text(said("先看看\nAWAITING: 批方案"))
        sr.tick()
        self.assertEqual(json.loads(self.state.read_text())["awaiting"], "批方案")
        with open(self.tp, "a") as f:  # 用户回了话、这一轮还没结束：旧的「在等」要跟着消掉
            f.write(said("收到，开工"))
        sr.tick()
        st = json.loads(self.state.read_text())
        self.assertEqual((st["awaiting"], st["last_line"]), ("", "收到，开工"))

    def test_only_lists_panes_and_never_reads_screens(self):
        self.tp.write_text(said("好"))
        sr.tick()
        self.assertEqual(self.calls, [("pane", "list")])

    def test_unchanged_transcript_does_not_rewrite_status(self):
        self.tp.write_text(said("好"))
        sr.tick()
        before = self.state.stat().st_mtime_ns
        sr.tick()
        self.assertEqual(self.state.stat().st_mtime_ns, before)

    def test_herdr_down_is_a_no_op(self):
        self.panes = None
        sr.tick()
        self.assertFalse(self.state.exists())


class LoopTests(unittest.TestCase):
    def test_error_is_logged_and_loop_continues(self):
        naps = mock.Mock(side_effect=[None, KeyboardInterrupt])
        with mock.patch.object(sr, "tick", side_effect=[RuntimeError("boom"), None]) as tick, \
                mock.patch.object(sr.time, "sleep", naps), mock.patch.object(sr.sys, "stderr") as err:
            with self.assertRaises(KeyboardInterrupt):
                sr._loop()
        self.assertEqual(tick.call_count, 2)
        self.assertIn("boom", "".join(c.args[0] for c in err.write.call_args_list))

    def test_start_once(self):
        with mock.patch.object(sr, "_thread", None), mock.patch.object(sr.threading, "Thread") as thread:
            sr.start()
            sr.start()
        thread.assert_called_once()


if __name__ == "__main__":
    unittest.main()
