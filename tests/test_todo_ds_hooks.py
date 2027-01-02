"""ds 模式的两处钩子：board_status Stop hook 末尾脱钩拉起写手（默认 self 不拉起、不拖慢），todo_nudge 在 ds 模式静默。"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock
from tower_plugins.live_progress import draft_kick

SD = Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SD / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


bs, nudge = load("board_status"), load("todo_nudge")


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        env = {"TOWER_LOCAL_ENV": str(self.tmp / "tower.env"), "TOWER_BOARD_STATUS_DIR": str(self.tmp / "bs"),
               "TOWER_TODO_NUDGE_DIR": str(self.tmp / "nudge")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        for k in ("TOWER_TODO_WRITER", "TOWER_TODO_DS_SESSIONS"):
            os.environ.pop(k, None)
        self.tp = self.tmp / "t.jsonl"
        self.tp.write_text(json.dumps({"type": "assistant", "message": {"id": "m", "model": "x", "content": [{"type": "text", "text": "好"}]}}) + "\n")
        self.event = io.StringIO(json.dumps({"session_id": "sid9", "transcript_path": str(self.tp), "cwd": "/x"}))


class TestKick(Env):
    def hook(self):
        with mock.patch.object(bs.sys, "stdin", self.event), mock.patch.object(draft_kick.subprocess, "Popen") as popen:
            t = time.time()
            bs.hook()
            return popen, time.time() - t

    def test_default_self_spawns_nothing(self):
        popen, _ = self.hook()
        popen.assert_not_called()

    def test_ds_mode_spawns_detached_writer_with_sid_and_transcript(self):
        with mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": "ds"}):
            popen, _ = self.hook()
        args, kw = popen.call_args
        self.assertEqual(args[0][1:3], ["-m", "tower_plugins.live_progress.draft_run"])
        self.assertEqual(args[0][3:], ["sid9", str(self.tp)])
        self.assertTrue(kw["start_new_session"])
        self.assertIn("skills/central-hub/scripts", kw["env"]["PYTHONPATH"])
        self.assertEqual(kw["cwd"], str(Path(bs.__file__).resolve().parents[3]))

    def test_per_session_override_only_that_session(self):
        (self.tmp / "todo-ds-sessions.txt").write_text("sid9\n", encoding="utf-8")
        popen, _ = self.hook()
        popen.assert_called_once()
        self.event = io.StringIO(json.dumps({"session_id": "other", "transcript_path": str(self.tp)}))
        popen, _ = self.hook()
        popen.assert_not_called()

    def test_spawn_failure_never_breaks_hook(self):
        with mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": "ds"}), \
                mock.patch.object(bs.sys, "stdin", self.event), mock.patch.object(draft_kick.subprocess, "Popen", side_effect=OSError("boom")):
            bs.hook()  # 不抛即可
        self.assertTrue((self.tmp / "bs" / "sid9.json").exists())  # 原有状态落盘照常


class TestNudge(Env):
    def run_nudge(self, n=3):
        out = io.StringIO()
        for _ in range(n):
            with redirect_stdout(out):
                nudge.main(["--event", "tool", "--host", "text", "--session", "sid9", "--tool", "Bash"])
        return out.getvalue()

    def test_self_mode_still_nudges(self):
        self.assertIn("本轮已多步操作", self.run_nudge())

    def test_ds_mode_is_silent(self):
        with mock.patch.dict(os.environ, {"TOWER_TODO_WRITER": "ds"}):
            self.assertEqual(self.run_nudge(5), "")

    def test_per_session_ds_silent_others_not(self):
        (self.tmp / "todo-ds-sessions.txt").write_text("sid9\n", encoding="utf-8")
        self.assertEqual(self.run_nudge(5), "")
        out = io.StringIO()
        for _ in range(3):
            with redirect_stdout(out):
                nudge.main(["--event", "tool", "--host", "text", "--session", "sid-other", "--tool", "Bash"])
        self.assertIn("本轮已多步操作", out.getvalue())


if __name__ == "__main__":
    unittest.main()
