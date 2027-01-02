"""轮摘要对 Codex 工具调用（custom_tool_call / function_call）和 pi toolCall 的支持。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_plugins.live_progress import draft_digest as dd  # noqa: E402


def codex_msg(role, text, ts):
    kind = "input_text" if role == "user" else "output_text"
    return json.dumps({"timestamp": ts, "type": "response_item",
                       "payload": {"type": "message", "role": role, "content": [{"type": kind, "text": text}]}}, ensure_ascii=False)


def codex_call(payload, ts="2026-11-19T10:00:05Z"):
    return json.dumps({"timestamp": ts, "type": "response_item", "payload": payload}, ensure_ascii=False)


class TestCodexTools(unittest.TestCase):
    def lines(self, *calls):
        return [codex_msg("user", "把按钮改成蓝色", "2026-11-19T10:00:00Z"), *calls,
                codex_msg("assistant", "改好了", "2026-11-19T10:00:30Z")]

    def test_custom_tool_call_exec_shows_cmd(self):
        call = codex_call({"type": "custom_tool_call", "name": "exec", "input": 'text(await tools.exec_command({cmd:"pytest tests/test_x.py -q","max_output_tokens":1000}))\n'})
        turn = dd.parse_turns(self.lines(call))[0]
        self.assertEqual(len(turn["tools"]), 1)
        self.assertIn("exec", turn["tools"][0])
        self.assertIn("pytest tests/test_x.py", turn["tools"][0])
        self.assertEqual(turn["reply"], "改好了")

    def test_function_call_arguments_json(self):
        call = codex_call({"type": "function_call", "name": "shell", "arguments": json.dumps({"command": ["bash", "-lc", "ls"], "path": "/a/b/c.py"})})
        tools = dd.parse_turns(self.lines(call))[0]["tools"]
        self.assertEqual(len(tools), 1)
        self.assertTrue(tools[0].startswith("shell"))
        self.assertIn("c.py", tools[0])

    def test_unparsable_arguments_still_counts_by_name(self):
        call = codex_call({"type": "function_call", "name": "apply_patch", "arguments": "not json"})
        self.assertEqual(dd.parse_turns(self.lines(call))[0]["tools"], ["apply_patch"])

    def test_todo_calls_and_calls_before_first_user_turn_are_skipped(self):
        todo = codex_call({"type": "function_call", "name": "mcp__tower-todo__todo_write", "arguments": "{}"})
        early = codex_call({"type": "function_call", "name": "shell", "arguments": "{}"})
        lines = [early, *self.lines(todo)]
        turns = dd.parse_turns(lines)
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0]["tools"], [])

    def test_digest_text_has_tools_line(self):
        call = codex_call({"type": "custom_tool_call", "name": "exec", "input": 'tools.exec_command({cmd:"git status"})'})
        turns = dd.parse_turns(self.lines(call))
        self.assertIn("exec git status", dd.build(turns, 0))


class TestPiTools(unittest.TestCase):
    def test_pi_tool_calls_become_tools(self):
        def msg(role, content, ts):
            return json.dumps({"type": "message", "timestamp": ts, "message": {"role": role, "content": content}}, ensure_ascii=False)
        lines = [msg("user", [{"type": "text", "text": "查一下日志"}], "2026-11-19T10:00:00Z"),
                 msg("assistant", [{"type": "toolCall", "id": "1", "name": "bash", "arguments": {"command": "tail -n 5 a.log"}},
                                   {"type": "text", "text": "看完了"}], "2026-11-19T10:00:09Z")]
        turn = dd.parse_turns(lines)[0]
        self.assertEqual(turn["tools"], ["Bash tail -n 5 a.log"])
        self.assertEqual(turn["reply"], "看完了")


if __name__ == "__main__":
    unittest.main()
