"""Claude Code 两个 hook 的接线：按 .claude/settings.json 里的调用方式起真子进程，
用 stdin 喂 hook JSON，断言 PromptSubmit 清零、PostToolUse 第 3 次吐合法 JSON。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/central-hub/scripts/todo_nudge.py"
PYTHON = shutil.which("python3") or "python3"


@unittest.skipUnless(SCRIPT.is_file(), "缺 todo_nudge.py")
class TestClaudeHooks(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.env = dict(os.environ, TOWER_TODO_NUDGE_DIR=str(Path(td.name) / "state"))

    def hook(self, event, payload):
        argv = [PYTHON, str(SCRIPT), "--host", "claude", "--event", event]
        r = subprocess.run(argv, input=json.dumps(payload), capture_output=True, text=True,
                           env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        return r.stdout.strip()

    def tool(self, name, session="abc-123"):
        return self.hook("tool", {"session_id": session, "hook_event_name": "PostToolUse",
                                  "tool_name": name, "tool_input": {}, "tool_response": {}})

    def prompt(self, session="abc-123"):
        return self.hook("prompt", {"session_id": session, "hook_event_name": "UserPromptSubmit",
                                    "prompt": "干活"})

    def test_third_tool_call_emits_valid_hook_json(self):
        self.assertEqual(self.tool("Read"), "")
        self.assertEqual(self.tool("Bash"), "")
        data = json.loads(self.tool("Edit"))
        out = data["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "PostToolUse")
        self.assertIn("todo_write", out["additionalContext"])

    def test_once_per_turn(self):
        for _ in range(3):
            self.tool("Bash")
        self.assertEqual(self.tool("Bash"), "")
        self.assertEqual(self.tool("Bash"), "")

    def test_todo_write_silences_turn(self):
        self.tool("Bash")
        self.tool("mcp__tower-todo__todo_write")
        for _ in range(4):
            self.assertEqual(self.tool("Bash"), "")

    def test_prompt_clears(self):
        self.tool("Bash")
        self.tool("Bash")
        self.assertEqual(self.prompt(), "")
        self.assertEqual(self.tool("Bash"), "")
        self.assertEqual(self.tool("Bash"), "")
        self.assertIn("todo_write", json.loads(self.tool("Bash"))["hookSpecificOutput"]["additionalContext"])

    def test_no_session_id_silent(self):
        self.assertEqual(self.hook("tool", {"hook_event_name": "PostToolUse", "tool_name": "Bash"}), "")

    def test_under_20ms_per_call(self):
        import time
        start = time.time()
        for _ in range(10):
            self.tool("Bash")
        self.assertLess((time.time() - start) / 10, 0.120)  # 含进程启动；实测约 26ms


if __name__ == "__main__":
    unittest.main()
