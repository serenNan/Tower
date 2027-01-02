"""tg_patch_topics.sh --check 的单测：只测新加的 Codex hooks.json 覆盖，不碰真实
~/.codex/、不真跑 patch/revert（那部分动真实 server.ts，风险留给人工验证）。"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills/central-hub/scripts/tg_patch_topics.sh"

V3_SERVER_TS = """import { execFileSync } from 'child_process'
// tower-tg-topics v3
  mcp.notification({
"""


class TestCodexHookCheck(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.plugin_dir = Path(self.td.name) / "plugin"
        self.plugin_dir.mkdir()
        (self.plugin_dir / "server.ts").write_text(V3_SERVER_TS, encoding="utf-8")
        self.hooks_path = Path(self.td.name) / "hooks.json"

    def _run_check(self):
        env = dict(os.environ)
        env["TOWER_CODEX_HOOKS"] = str(self.hooks_path)
        return subprocess.run(["bash", str(SCRIPT), "--check", str(self.plugin_dir)],
                               capture_output=True, text=True, env=env)

    def test_missing_hooks_file_fails_check(self):
        result = self._run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"codex hook: missing ({self.hooks_path})", result.stdout)

    def test_hooks_file_without_stop_entry_fails_check(self):
        self.hooks_path.write_text(json.dumps({"PreToolUse": []}), encoding="utf-8")
        result = self._run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("codex hook: missing", result.stdout)

    def test_stop_entry_with_codex_runtime_command_passes_check(self):
        self.hooks_path.write_text(json.dumps({
            "Stop": [{"command": "python3 /x/tg_topic_push.py --runtime codex"}]
        }), encoding="utf-8")
        result = self._run_check()
        self.assertEqual(result.returncode, 0)
        self.assertIn("codex hook: ok", result.stdout)

    def test_stop_entry_without_runtime_codex_fails_check(self):
        self.hooks_path.write_text(json.dumps({
            "Stop": [{"command": "python3 /x/some_other_hook.py"}]
        }), encoding="utf-8")
        result = self._run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("codex hook: missing", result.stdout)

    def test_nested_hooks_stop_key_also_recognized(self):
        self.hooks_path.write_text(json.dumps({
            "hooks": {"Stop": [{"hooks": [{"type": "command",
                       "command": "python3 /x/tg_topic_push.py --runtime codex"}]}]}
        }), encoding="utf-8")
        result = self._run_check()
        self.assertEqual(result.returncode, 0)
        self.assertIn("codex hook: ok", result.stdout)

    def test_corrupt_hooks_file_fails_check(self):
        self.hooks_path.write_text("{not json", encoding="utf-8")
        result = self._run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("codex hook: missing", result.stdout)

    def test_check_still_reports_server_ts_patch_status(self):
        """新加的 codex 检查不影响原有 server.ts 标记检查那一行照常输出。"""
        self.hooks_path.write_text(json.dumps({
            "Stop": [{"command": "python3 /x/tg_topic_push.py --runtime codex"}]
        }), encoding="utf-8")
        result = self._run_check()
        self.assertIn(f"patched: {self.plugin_dir}/server.ts", result.stdout)


if __name__ == "__main__":
    unittest.main()
