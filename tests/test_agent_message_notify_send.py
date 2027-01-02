"""agent_message_notify_send：不 import tower_app，转调 agent_message_cli send；对外 stdin/stdout/退出码不变。"""
import ast
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from tower_plugins.messages import notify_send  # noqa: E402

SCRIPT = Path(notify_send.__file__)

PAYLOAD = {"session_id": " ses_a ", "to": "-weird", "text": "-x 内容", "idempotency_key": "k1", "repo": str(REPO)}


def run(payload, completed=None):
    out = io.StringIO()
    with patch.object(notify_send.subprocess, "run", return_value=completed) as sub, \
            patch.object(sys, "stdout", out):
        code = notify_send.main(stdin=io.StringIO(json.dumps(payload)))
    return code, out.getvalue(), sub


class TestNotifySend(unittest.TestCase):
    def test_不import_tower_app且sys_path只有入口统一那一行(self):
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                self.assertFalse((node.module or "").startswith("tower_app"))
            if isinstance(node, ast.Import):
                self.assertFalse(any(a.name.startswith("tower_app") for a in node.names))
        self.assertEqual(SCRIPT.read_text(encoding="utf-8").count("sys.path"), 1)  # 只有入口统一的仓库根那一行

    def test_转调cli并原样输出消息json(self):
        done = subprocess.CompletedProcess([], 0, stdout='{\n  "id": "m1"\n}\n', stderr="")
        code, out, sub = run(PAYLOAD, done)
        self.assertEqual((code, json.loads(out)), (0, {"id": "m1"}))
        cmd = sub.call_args.args[0]
        self.assertEqual(cmd[1:], ["-m", "tower_app.agent_message_cli", "--session", "ses_a",
                                   "send", "--key=k1", "--", "-weird", "-x 内容"])
        self.assertEqual(sub.call_args.kwargs["cwd"], str(REPO))

    def test_cli失败时输出error并返回1(self):
        done = subprocess.CompletedProcess([], 2, stdout="", stderr="错误：收件人不存在\n")
        code, out, _ = run(PAYLOAD, done)
        self.assertEqual((code, json.loads(out)), (1, {"error": "收件人不存在"}))   # 与旧代码 str(error) 一致，无「错误：」前缀

    def test_cli未捕获异常时取stderr最后一个非空行(self):
        tb = "Traceback (most recent call last):\n  File \"x.py\", line 1, in <module>\nValueError: 坏了\n\n"
        code, out, _ = run(PAYLOAD, subprocess.CompletedProcess([], 1, stdout="", stderr=tb))
        self.assertEqual((code, json.loads(out)), (1, {"error": "ValueError: 坏了"}))

    def test_key以横线开头也作为选项值传递(self):
        done = subprocess.CompletedProcess([], 0, stdout='{"id": "m"}', stderr="")
        _, _, sub = run({**PAYLOAD, "idempotency_key": "-k-1"}, done)
        cmd = sub.call_args.args[0]
        self.assertIn("--key=-k-1", cmd)
        self.assertNotIn("-k-1", cmd[:cmd.index("--key=-k-1")])

    def test_超时也输出error并返回1(self):
        out = io.StringIO()
        with patch.object(notify_send.subprocess, "run",
                          side_effect=subprocess.TimeoutExpired("x", 25)), patch.object(sys, "stdout", out):
            code = notify_send.main(stdin=io.StringIO(json.dumps(PAYLOAD)))
        self.assertEqual(code, 1)
        self.assertIn("error", json.loads(out.getvalue()))

    def test_坏输入直接返回1且不起子进程(self):
        for bad in ({}, {**PAYLOAD, "to": " "}, {**PAYLOAD, "idempotency_key": 5}):
            code, out, sub = run(bad)
            self.assertEqual((code, out), (1, ""))
            sub.assert_not_called()


if __name__ == "__main__":
    unittest.main()
