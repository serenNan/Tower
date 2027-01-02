"""hub_handover.sh 的单测: 只读被测脚本,走 subprocess 真跑,--dry-run 保证不真调 herdr。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "tower_plugins/handover/hub_handover.sh"
PENDING = REPO / ".local/hub-pending.md"


def run(*args):
    return subprocess.run(["bash", str(SCRIPT), *args],
                           capture_output=True, text=True, check=False)


class TestRender(unittest.TestCase):
    def test_render_fills_template(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            closed = td / "closed.txt"
            pending_f = td / "pending.txt"
            running = td / "running.txt"
            closed.write_text("closed line1 & stuff | pipe\nline2 \\ backslash\n", encoding="utf-8")
            pending_f.write_text("pending A & B\n", encoding="utf-8")
            running.write_text("running X | Y\n", encoding="utf-8")
            out = td / "out.md"

            result = run("--render", "--closed", str(closed), "--pending", str(pending_f),
                          "--running", str(running), "--date", "2099-01-01", "--out", str(out))

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(out.exists())
            text = out.read_text(encoding="utf-8")
            for placeholder in ("{{DATE}}", "{{CLOSED}}", "{{PENDING}}", "{{RUNNING}}"):
                self.assertNotIn(placeholder, text)
            self.assertIn("closed line1 & stuff | pipe", text)
            self.assertIn("line2 \\ backslash", text)
            self.assertIn("pending A & B", text)
            self.assertIn("running X | Y", text)
            self.assertIn("2099-01-01", text)

    def test_render_missing_required_args_errors(self):
        with tempfile.TemporaryDirectory() as td:
            closed = Path(td) / "closed.txt"
            closed.write_text("x\n", encoding="utf-8")
            result = run("--render", "--closed", str(closed))
            self.assertEqual(result.returncode, 2)
            self.assertTrue("必须给" in result.stderr or "用法" in result.stderr)


class TestOldPane(unittest.TestCase):
    def test_missing_old_pane_errors(self):
        result = run("--dry-run")
        self.assertEqual(result.returncode, 2)

    def test_dry_run_prompt_mentions_read_and_handover_path(self):
        pending_before = PENDING.read_text(encoding="utf-8") if PENDING.exists() else None

        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            closed = td / "closed.txt"
            pending_f = td / "pending.txt"
            running = td / "running.txt"
            for f in (closed, pending_f, running):
                f.write_text("x\n", encoding="utf-8")
            handover = td / "handover.md"
            render_result = run("--render", "--closed", str(closed), "--pending", str(pending_f),
                                 "--running", str(running), "--out", str(handover))
            self.assertEqual(render_result.returncode, 0, render_result.stderr)

            result = run("--old-pane", "w2V:pTEST", "--workspace", "wTEST",
                         "--handover", str(handover), "--dry-run")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Read 全文", result.stdout)
            self.assertIn(str(handover), result.stdout)
            self.assertIn("herdr agent start", result.stdout)
            self.assertIn("--kind claude", result.stdout)
            self.assertIn('--model sonnet --effort medium -n "总管"', result.stdout)
            self.assertNotIn("--channels", result.stdout)
            self.assertNotIn("telegram@claude-plugins-official", result.stdout)

        pending_after = PENDING.read_text(encoding="utf-8") if PENDING.exists() else None
        self.assertEqual(pending_before, pending_after)

    def test_launch_command_without_telegram_uses_only_mock_herdr(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "tower_plugins/handover/hub_handover.sh"
            script.parent.mkdir(parents=True)
            shutil.copyfile(SCRIPT, script)
            (root / ".local").mkdir()
            (root / ".local/hub-pending.md").write_text("existing pending\n", encoding="utf-8")
            handover = root / "handover.md"
            handover.write_text("handover", encoding="utf-8")
            calls = root / "calls.jsonl"
            fake_bin = root / "bin"
            fake_bin.mkdir()
            stubs = {
                "herdr": """#!/usr/bin/env python3
import json, os, sys
with open(os.environ['TEST_HERDR_CALLS'], 'a') as output:
    output.write(json.dumps(sys.argv[1:]) + '\\n')
print(json.dumps({'result': {'root_pane': {'pane_id': 'wTEST:pNEW'}}}))
""",
                "jq": """#!/usr/bin/env python3
import json, sys
print(json.load(sys.stdin)['result']['root_pane']['pane_id'])
""",
                "sleep": "#!/bin/sh\nexit 0\n",
            }
            for name, content in stubs.items():
                stub = fake_bin / name
                stub.write_text(content, encoding="utf-8")
                stub.chmod(0o755)
            env = os.environ | {"PATH": f"{fake_bin}:{os.environ['PATH']}",
                                "TEST_HERDR_CALLS": str(calls)}
            result = subprocess.run(["bash", str(script), "--old-pane", "wTEST:pOLD",
                                     "--workspace", "wTEST", "--handover", str(handover)],
                                    env=env, capture_output=True, text=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            commands = [json.loads(line) for line in calls.read_text().splitlines()]
            launch = next(command for command in commands if command[:2] == ["agent", "start"])
            self.assertEqual(launch, ["agent", "start", "herdr-hub2", "--kind", "claude",
                                     "--pane", "wTEST:pNEW", "--",
                                     "--model", "sonnet", "--effort", "medium", "-n", "总管"])


if __name__ == "__main__":
    unittest.main()
