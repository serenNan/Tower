"""todo_nudge.py 的单测：TOWER_TODO_NUDGE_DIR 指向临时目录隔离，不碰真实 $TMPDIR 状态。"""
import importlib.util
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/live_progress/todo_nudge.py"

_spec = importlib.util.spec_from_file_location("todo_nudge", SCRIPT)
nudge = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nudge)

MSG = "本轮已多步操作"


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name)
        patch = mock.patch.dict(os.environ, {"TOWER_TODO_NUDGE_DIR": str(self.dir)})
        patch.start()
        self.addCleanup(patch.stop)

    def run_hook(self, event="tool", tool="Bash", host="claude", session="s1", stdin=""):
        argv = ["--host", host, "--event", event, "--session", session]
        if tool is not None:
            argv += ["--tool", tool]
        buf = io.StringIO()
        with mock.patch.object(nudge.sys, "stdin", io.StringIO(stdin)), redirect_stdout(buf):
            code = nudge.main(argv)
        return code, buf.getvalue().strip()

    def state(self, session="s1"):
        path = self.dir / f"{session}.json"
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


class TestTrigger(Base):
    def test_first_two_calls_silent(self):
        self.assertEqual(self.run_hook(tool="Read"), (0, ""))
        self.assertEqual(self.run_hook(tool="Edit"), (0, ""))
        self.assertEqual(self.state()["count"], 2)

    def test_third_call_emits_once(self):
        self.run_hook(tool="Read")
        self.run_hook(tool="Edit")
        code, out = self.run_hook(tool="Bash")
        self.assertEqual(code, 0)
        self.assertIn(MSG, out)
        self.assertEqual(self.state()["warned"], True)

    def test_only_once_per_turn(self):
        for _ in range(2):
            self.run_hook()
        self.run_hook()
        self.assertEqual(self.run_hook(tool="Bash"), (0, ""))
        self.assertEqual(self.run_hook(tool="Bash"), (0, ""))
        self.assertEqual(self.state()["count"], 5)

    def test_wrote_todo_never_warns(self):
        self.run_hook(tool="Read")
        self.run_hook(tool="mcp__tower_todo__todo_write")
        for _ in range(3):
            self.assertEqual(self.run_hook(tool="Bash"), (0, ""))
        self.assertEqual(self.state()["wrote"], True)

    def test_wrote_before_third_call_no_warn(self):
        self.run_hook(tool="mcp__tower_todo__todo_write")
        self.run_hook(tool="Read")
        self.assertEqual(self.run_hook(tool="Bash"), (0, ""))
        self.assertEqual(self.state()["count"], 2)

    def test_builtin_todowrite_counts(self):
        self.run_hook(tool="Read")
        self.run_hook(tool="TodoWrite")
        self.assertEqual(self.run_hook(tool="Bash"), (0, ""))


class TestTurnReset(Base):
    def test_prompt_clears_counter(self):
        self.run_hook()
        self.run_hook()
        self.assertEqual(self.run_hook(event="prompt", tool=None), (0, ""))
        self.assertEqual(self.state()["count"], 0)
        self.assertEqual(self.run_hook(tool="Read"), (0, ""))
        self.assertEqual(self.run_hook(tool="Read"), (0, ""))
        _, out = self.run_hook(tool="Read")  # 新的一轮重新数到 3
        self.assertIn(MSG, out)

    def test_prompt_clears_warned_and_wrote(self):
        for _ in range(3):
            self.run_hook(tool="mcp__tower_todo__todo_write" if _ == 0 else "Bash")
        self.run_hook(event="prompt", tool=None)
        state = self.state()
        self.assertEqual((state["wrote"], state["warned"], state["count"]), (False, False, 0))

    def test_stale_state_starts_fresh(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "s1.json").write_text(json.dumps({"count": 9, "wrote": True, "warned": True,
                                                      "ts": 1}), encoding="utf-8")
        self.assertEqual(self.run_hook(tool="Read"), (0, ""))
        self.assertEqual(self.state()["count"], 1)

    def test_sessions_are_independent(self):
        for _ in range(3):
            self.run_hook(tool="Read", session="a")
        self.assertEqual(self.run_hook(tool="Read", session="b"), (0, ""))
        self.assertEqual(self.state("b")["count"], 1)


class TestHosts(Base):
    def test_claude_json(self):
        for _ in range(2):
            self.run_hook()
        _, out = self.run_hook()
        data = json.loads(out)
        self.assertEqual(data["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn(MSG, data["hookSpecificOutput"]["additionalContext"])

    def test_pi_plain_text(self):
        for _ in range(2):
            self.run_hook(host="pi")
        _, out = self.run_hook(host="pi")
        self.assertIn(MSG, out)
        self.assertFalse(out.startswith("{"))

    def test_message_short(self):
        self.assertLessEqual(len(nudge.MSG), 40)

    def test_tool_from_stdin(self):
        for _ in range(2):
            self.run_hook(tool=None, stdin=json.dumps({"tool_name": "Bash"}))
        _, out = self.run_hook(tool=None, stdin=json.dumps({"session_id": "s1", "tool_name": "Bash"}))
        self.assertIn(MSG, out)


class TestFailOpen(Base):
    def test_bad_stdin_silent(self):
        self.assertEqual(self.run_hook(tool=None, stdin="not json"), (0, ""))

    def test_missing_session_silent(self):
        self.assertEqual(self.run_hook(tool=None, stdin="{}"), (0, ""))

    def test_path_traversal_id_ignored(self):
        code, out = self.run_hook(tool="Read", session="../../evil")
        self.assertEqual((code, out), (0, ""))
        self.assertFalse((self.dir.parent / "evil.json").exists())
        self.assertEqual(sorted(p.name for p in self.dir.glob("*.json")), [])

    def test_write_failure_silent(self):
        with mock.patch.object(nudge, "save", side_effect=OSError("boom")):
            self.assertEqual(self.run_hook(tool="Read"), (0, ""))
        with mock.patch.object(nudge, "save", side_effect=RuntimeError("boom")):
            self.assertEqual(self.run_hook(tool="Read"), (0, ""))


class TestBigPayload(Base):
    """9：超过读取上限的 payload 也要能从开头认出 session_id / 工具名，不能永久静默。"""

    def big(self, filler=1_500_000):
        head = json.dumps({"session_id": "s1", "tool_name": "Bash"})[:-1]
        return head + ', "tool_response": "' + "x" * filler + '"}'

    def test_oversized_payload_still_warns_on_third_call(self):
        payload = self.big()
        self.assertEqual(self.run_hook(tool=None, session="", stdin=payload), (0, ""))
        self.assertEqual(self.run_hook(tool=None, session="", stdin=payload), (0, ""))
        code, out = self.run_hook(tool=None, session="", stdin=payload)
        self.assertEqual(code, 0)
        self.assertIn(MSG, out)

    def test_oversized_payload_without_ids_is_silent(self):
        payload = "{" + '"x": "' + "y" * 1_500_000 + '"}'
        self.assertEqual(self.run_hook(tool=None, session="", stdin=payload), (0, ""))


class TestStateDirDefault(unittest.TestCase):
    """默认状态目录是固定的小目录，不碰 tempfile.gettempdir()（系统 TMPDIR 文件极多时探测很慢，会拖钩子超时）。"""

    def test_default_dir_is_fixed_and_never_probes_tempdir(self):
        env = {k: v for k, v in os.environ.items() if k != "TOWER_TODO_NUDGE_DIR"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("tempfile.gettempdir", side_effect=AssertionError("不该探测系统临时目录")):
            self.assertEqual(nudge.state_dir(), "/private/tmp/tower-nudge")

    def test_env_override_still_wins(self):
        with mock.patch.dict(os.environ, {"TOWER_TODO_NUDGE_DIR": "/x/y"}):
            self.assertEqual(nudge.state_dir(), "/x/y")


if __name__ == "__main__":
    unittest.main()
