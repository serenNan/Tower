"""ds 写手在 Codex（auto_notify）、pi 轮末钩子里的触发：默认 self 不拉起，ds 才后台脱钩拉起，失败不影响钩子。"""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "skills/central-hub/scripts"))

import auto_notify  # noqa: E402
import board_status  # noqa: E402
from tower_plugins.live_progress import draft_kick  # noqa: E402
import tower_app.features.web.home.board_status_turn as turn  # noqa: E402
import tower_plugins.ai_pi.board as pi  # noqa: E402

SID = "01a1f402-772b-7654-a0ae-388641bb66ad"


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        env = {"TOWER_LOCAL_ENV": str(self.tmp / "tower.env"), "TOWER_BOARD_STATUS_DIR": str(self.tmp / "bs")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for k in ("TOWER_TODO_WRITER", "TOWER_TODO_DS_SESSIONS"):
            os.environ.pop(k, None)
        p = mock.patch.object(auto_notify, "LOG_PATH", self.tmp / "auto-notify.log")
        p.start()
        self.addCleanup(p.stop)

    def ds(self):
        return mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": "ds"})


class TestKickHelper(Env):
    def test_self_spawns_nothing_and_returns_false(self):
        with mock.patch.object(draft_kick.subprocess, "Popen") as popen:
            self.assertFalse(draft_kick.kick("s1", "/t.jsonl"))
        popen.assert_not_called()

    def test_ds_spawns_detached_draft_run(self):
        with self.ds(), mock.patch.object(draft_kick.subprocess, "Popen") as popen:
            self.assertTrue(draft_kick.kick("s1", "/t.jsonl"))
        args, kw = popen.call_args
        self.assertEqual(args[0][1:], ["-m", "tower_plugins.live_progress.draft_run", "s1", "/t.jsonl"])
        self.assertTrue(kw["start_new_session"])
        self.assertIn("skills/central-hub/scripts", kw["env"]["PYTHONPATH"])

    def test_missing_args_or_popen_error_returns_false(self):
        with self.ds(), mock.patch.object(draft_kick.subprocess, "Popen", side_effect=OSError("boom")) as popen:
            self.assertFalse(draft_kick.kick("s1", "/t.jsonl"))
            self.assertFalse(draft_kick.kick("", "/t.jsonl"))
            self.assertFalse(draft_kick.kick("s1", None))
        self.assertEqual(popen.call_count, 1)


class TestCodexHook(Env):
    def run_main(self, payload, argv=()):
        return auto_notify.main(list(argv), io.StringIO(json.dumps(payload)))

    CODEX = {"session_id": "ses_cx", "turn_id": "t1", "cwd": "/repo", "last_assistant_message": "普通收尾",
             "transcript_path": "/Users/x/.codex/sessions/2026/11/19/rollout-1.jsonl"}

    def test_ds_codex_kicks_once_with_transcript(self):
        with self.ds(), mock.patch.object(draft_kick.subprocess, "Popen") as popen:
            self.assertEqual(self.run_main(self.CODEX, ["--detach"]), 0)
        popen.assert_called_once()
        self.assertEqual(popen.call_args[0][0][3:], ["ses_cx", self.CODEX["transcript_path"]])

    def test_self_codex_spawns_nothing(self):
        with mock.patch.object(draft_kick.subprocess, "Popen") as popen:
            self.run_main(self.CODEX, ["--detach"])
        popen.assert_not_called()

    def test_claude_transcript_not_kicked_here(self):
        payload = {**self.CODEX, "transcript_path": "/Users/x/.claude/projects/p/s.jsonl"}
        with self.ds(), mock.patch.object(draft_kick.subprocess, "Popen") as popen:
            self.run_main(payload, ["--detach"])
        popen.assert_not_called()

    def test_kick_error_never_breaks_notify(self):
        payload = {**self.CODEX, "last_assistant_message": "做完\nNOTIFY: leader 好了"}
        with self.ds(), mock.patch.object(draft_kick, "kick", side_effect=RuntimeError("x")), mock.patch.object(auto_notify, "send") as send:
            self.assertEqual(self.run_main(payload), 0)
        send.assert_called_once()


class TestPiHook(Env):
    def run_pi(self, session_file):
        ev = json.dumps({"session_id": SID, "session_file": str(session_file), "cwd": "/x"})
        with mock.patch.object(pi.sys, "stdin", io.StringIO(ev)), mock.patch.object(turn.subprocess, "run"):
            pi.from_pi()

    def test_ds_pi_kicks_even_without_final_text(self):
        f = self.tmp / "pi.jsonl"
        f.write_text("", encoding="utf-8")
        with self.ds(), mock.patch.object(draft_kick.subprocess, "Popen") as popen:
            self.run_pi(f)
        popen.assert_called_once()
        self.assertEqual(popen.call_args[0][0][3:], [SID, str(f)])

    def test_self_pi_spawns_nothing_and_still_writes_status(self):
        f = self.tmp / "pi.jsonl"
        f.write_text(json.dumps({"type": "message", "message": {"role": "assistant", "content": [{"type": "text", "text": "好了"}]}}) + "\n", encoding="utf-8")
        with mock.patch.object(draft_kick.subprocess, "Popen") as popen:
            self.run_pi(f)
        popen.assert_not_called()
        self.assertTrue((self.tmp / "bs" / f"{SID}.json").exists())


class TestBoardStatusDelegates(Env):
    def test_claude_hook_still_kicks_via_helper(self):
        tp = self.tmp / "t.jsonl"
        tp.write_text("", encoding="utf-8")
        with self.ds(), mock.patch.object(draft_kick.subprocess, "Popen") as popen:
            board_status.kick_todo_writer("sid9", str(tp))
        popen.assert_called_once()


if __name__ == "__main__":
    unittest.main()
