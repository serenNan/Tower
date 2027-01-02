import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
import json
import tower_app.features.web.chat.mirror_activity as ac  # noqa: E402


def asst(*blocks):
    return json.dumps({"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}})


def tool(name, **inp):
    return asst({"type": "tool_use", "name": name, "input": inp})


class TestActivity(unittest.TestCase):
    def test_claude_tools(self):
        cases = [(tool("Bash", command="npm test"), ("正在执行命令", "npm test")), (tool("Read", file_path="/a/b.py"), ("正在读文件", "/a/b.py")),
                 (tool("Edit", file_path="b.py"), ("正在编辑", "b.py")), (tool("Write", file_path="c.py"), ("正在编辑", "c.py")),
                 (tool("Grep", pattern="foo", path="."), ("正在搜索", "foo")), (tool("Glob", pattern="*.py"), ("正在搜索", "*.py")),
                 (tool("WebFetch", url="u"), ("正在调用 WebFetch", ""))]
        for ln, want in cases:
            r = ac.last_step([ln])
            self.assertEqual((r["k"], r["v"]), want)

    def test_command_cut_oneline_masked(self):
        r = ac.last_step([tool("Bash", command="echo " + "x" * 200 + "\n password=hunter2")])
        self.assertEqual(len(r["v"]), ac.CUT)
        r = ac.last_step([tool("Bash", command="curl -H 'Authorization: Bearer abcdefghijklmn'\nls")])
        self.assertNotIn("abcdefghijklmn", r["v"])
        self.assertNotIn("\n", r["v"])

    def test_thinking(self):
        self.assertEqual(ac.last_step([tool("Bash", command="x"), json.dumps({"type": "user", "message": {"content": [{"type": "tool_result"}]}})])["k"], "思考中…")
        self.assertEqual(ac.last_step([asst({"type": "text", "text": "好"})])["k"], "思考中…")
        self.assertEqual(ac.last_step([tool("Bash", command="x"), asst({"type": "thinking", "thinking": "…"})])["k"], "思考中…")

    def test_skips_noise(self):
        self.assertEqual(ac.last_step([tool("Read", file_path="a"), "坏行", json.dumps({"type": "system"}), json.dumps({"type": "last-prompt"})])["k"], "正在读文件")
        self.assertIsNone(ac.last_step([]))
        self.assertIsNone(ac.last_step(["x", json.dumps({"type": "system"})]))

    def test_codex(self):
        call = lambda n, a: json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": n, "arguments": json.dumps(a)}})
        r = ac.last_step([call("shell", {"command": ["bash", "-lc", "ls"]})])
        self.assertEqual((r["k"], r["v"]), ("正在执行命令", "bash -lc ls"))
        self.assertEqual(ac.last_step([call("exec_command", {"cmd": "pytest"})])["v"], "pytest")
        self.assertEqual(ac.last_step([call("apply_patch", {"input": "*** Begin"})])["k"], "正在编辑")
        out = json.dumps({"type": "response_item", "payload": {"type": "function_call_output"}})
        self.assertEqual(ac.last_step([call("shell", {}), out])["k"], "思考中…")


if __name__ == "__main__":
    unittest.main()
