"""pi 扩展 todo-nudge.ts 的行为：用 node 加载扩展（先剥 TS 的 import type），mock pi 的 on/ctx，
断言「第 3 次工具结果附提醒、每轮一次、input 清零、structuredContent 不被丢、出错静默」。
脚本入口指向仓库里的 todo_nudge.py（TOWER_TODO_NUDGE_DIR 指临时目录）。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
EXT = REPO / "skills/central-hub/pi-extension/todo-nudge.ts"
SCRIPT = REPO / "skills/central-hub/scripts/todo_nudge.py"

HARNESS = r"""
const handlers = {};
const pi = { on: (name, fn) => { (handlers[name] ||= []).push(fn); } };
const mod = await import(process.env.EXT_PATH);
mod.default(pi);
const ctx = { sessionManager: { getSessionId: () => "sess-1" } };
const call = (name, ev, c = ctx) => handlers[name][0](ev, c);
const out = [];
const text = (r) => JSON.stringify(r === undefined ? null : r);
out.push(text(await call("tool_result", { toolName: "read", content: [] })));
out.push(text(await call("tool_result", { toolName: "bash", content: [], structuredContent: { k: 2 } })));
out.push(text(await call("tool_result", { toolName: "bash", content: [], structuredContent: { k: 3 } })));
out.push(text(await call("tool_result", { toolName: "bash", content: [], structuredContent: { k: 4 } })));
await call("input", { source: "interactive", text: "hi" });
out.push(text(await call("tool_result", { toolName: "bash", content: [] })));
out.push(text(await call("tool_result", { toolName: "bash", content: [] })));
out.push(text(await call("tool_result", { toolName: "bash", content: [] })));
out.push(text(await call("tool_result", { content: [] })));
out.push(text(await call("tool_result", { toolName: "bash", content: [] }, undefined)));
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "需要 node 跑 pi 扩展")
class TestTodoNudgeExtension(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name)
        self.ext = self.dir / "todo-nudge.mjs"
        self.ext.write_text(EXT.read_text(encoding="utf-8"), encoding="utf-8")
        self.harness = self.dir / "run.mjs"
        self.harness.write_text(HARNESS, encoding="utf-8")

    def run_harness(self, script=SCRIPT):
        env = dict(os.environ, EXT_PATH=str(self.ext), TOWER_TODO_NUDGE_DIR=str(self.dir / "state"),
                   TOWER_TODO_NUDGE_SCRIPT=str(script), TOWER_PYTHON=shutil.which("python3") or "python3")
        r = subprocess.run(["node", str(self.harness)], capture_output=True, text=True,
                           env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        return [json.loads(x) for x in json.loads(r.stdout)]

    def test_nudges_on_third_call_only(self):
        out = self.run_harness()
        self.assertIsNone(out[0])
        self.assertIsNone(out[1])
        self.assertIn("todo_write", out[2]["content"][-1]["text"])
        self.assertEqual(len(out[2]["content"]), 1)  # 原结果没有 content，只多出这一句
        self.assertIsNone(out[3])  # 每轮一次

    def test_structured_content_kept(self):
        self.assertEqual(self.run_harness()[2]["structuredContent"], {"k": 3})

    def test_input_clears_turn(self):
        out = self.run_harness()
        self.assertIsNone(out[4])
        self.assertIsNone(out[5])
        self.assertIn("todo_write", out[6]["content"][-1]["text"])  # 新的一轮重新数到 3

    def test_missing_tool_name_and_ctx_silent(self):
        out = self.run_harness()
        self.assertIsNone(out[7])
        self.assertIsNone(out[8])

    def test_script_failure_silent(self):
        self.assertEqual(self.run_harness(script=Path("/nonexistent/todo_nudge.py")), [None] * 9)


class TestExtensionWiring(unittest.TestCase):
    def test_hooks_and_script_path(self):
        src = EXT.read_text(encoding="utf-8")
        self.assertIn('pi.on("tool_result"', src)
        self.assertIn('pi.on("input"', src)
        self.assertIn('"scripts", "todo_nudge.py"', src)

    def test_imports_node_builtins_only(self):
        src = EXT.read_text(encoding="utf-8")
        self.assertNotIn("@earendil-works", src)


if __name__ == "__main__":
    unittest.main()
