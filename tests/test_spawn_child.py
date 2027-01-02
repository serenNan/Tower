"""spawn_child.py 单测：强制同 tab --pane 拆屏、拦截占位符、agy 信任框自动确认、登记父子、失败回滚关 pane。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tower_app.features.coordination import spawn_child as sc  # noqa: E402


class TestSpawnChild(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = Path(td.name)
        roles = {
            "personal": {
                "lead": {"kind": "agy", "model": "gemini-4-neon-medium", "effort": ""},
                "worker": {"kind": "agy", "model": "gemini-4-neon-medium", "effort": ""},
            },
            "work": {
                "lead": {"kind": "claude", "model": "opus", "effort": "medium"},
                "worker": {"kind": "codex", "model": "gpt-6.1-sol", "effort": "medium"},
            },
        }
        roles_file = self.d / "dispatch-roles.json"
        roles_file.write_text(json.dumps(roles), encoding="utf-8")
        p = mock.patch.dict(os.environ, {
            "TOWER_DISPATCH_ROLES": str(roles_file),
            "TOWER_LOG_DIR": str(self.d),
            "HERDR_PANE_ID": "w3J:p2YG",
        })
        p.start()
        self.addCleanup(p.stop)

    def test_resolve_parent_rejects_empty_and_placeholder(self):
        self.assertEqual(sc.resolve_parent("", {"HERDR_PANE_ID": "w3J:p2YG"}), "w3J:p2YG")
        self.assertEqual(sc.resolve_parent("w3J:p1AA", {"HERDR_PANE_ID": "w3J:p2YG"}), "w3J:p1AA")
        for bad in ("", "  ", "${HERDR_PANE_ID}", "not-a-pane"):
            with self.assertRaises(ValueError):
                sc.resolve_parent("", {"HERDR_PANE_ID": bad})

    def test_spawn_passes_parent_pane_and_registers_parent(self):
        calls = []

        def fake_runner(cmd, *, env=None, timeout=30):
            calls.append((cmd, env))
            if cmd[:3] == ["herdr", "pane", "split"]:
                return 0, '{"pane_id":"w3J:p9ZZ"}', ""
            if cmd[:3] == ["herdr", "agent", "start"]:
                return 0, '{"type":"agent_started"}', ""
            if len(cmd) >= 3 and cmd[1].endswith("msg.py") and cmd[2] == "set-pane-parent":
                return 0, "{}", ""
            return 1, "", "unexpected"

        res = sc.spawn(hub="personal", role="lead", name="rev-agy", cwd="/tmp/wt", runner=fake_runner)
        self.assertEqual(res["pane"], "w3J:p9ZZ")
        self.assertEqual(res["parent"], "w3J:p2YG")
        # 强制传 --pane w3J:p2YG，绝不省略或误用 --current
        split_cmd = calls[0][0]
        self.assertIn("--pane", split_cmd)
        self.assertEqual(split_cmd[split_cmd.index("--pane") + 1], "w3J:p2YG")
        self.assertNotIn("--current", split_cmd)
        # set-pane-parent 传入子 pane 且环境带父 HERDR_PANE_ID
        reg_cmd, reg_env = calls[2]
        self.assertEqual(reg_cmd[-2:], ["set-pane-parent", "w3J:p9ZZ"])
        self.assertEqual(reg_env["HERDR_PANE_ID"], "w3J:p2YG")

    def test_spawn_handles_agy_trust_prompt_automatically(self):
        calls = []

        def fake_runner(cmd, *, env=None, timeout=30):
            calls.append(cmd)
            if cmd[:3] == ["herdr", "pane", "split"]:
                return 0, "w3J:p9TR", ""
            if cmd[:3] == ["herdr", "agent", "start"]:
                return 1, '{"error":{"code":"agent_not_ready"}}', ""
            if cmd[:3] == ["herdr", "pane", "read"]:
                return 0, "Do you trust the contents of this project?\n> Yes, I trust this folder", ""
            if cmd[:3] == ["herdr", "pane", "send-keys"]:
                return 0, "", ""
            if cmd[:3] == ["herdr", "pane", "wait-output"]:
                return 0, "matched", ""
            if len(cmd) >= 3 and cmd[2] == "set-pane-parent":
                return 0, "{}", ""
            return 1, "", "unexpected"

        res = sc.spawn(hub="personal", role="lead", name="rev-agy", cwd="/tmp/wt", runner=fake_runner)
        self.assertEqual(res["pane"], "w3J:p9TR")
        self.assertTrue(any(c[:4] == ["herdr", "pane", "send-keys", "w3J:p9TR"] for c in calls))

    def test_spawn_rolls_back_pane_when_set_parent_fails(self):
        calls = []

        def fake_runner(cmd, *, env=None, timeout=30):
            calls.append(cmd)
            if cmd[:3] == ["herdr", "pane", "split"]:
                return 0, "w3J:p9RB", ""
            if cmd[:3] == ["herdr", "agent", "start"]:
                return 0, "ok", ""
            if len(cmd) >= 3 and cmd[2] == "set-pane-parent":
                return 1, "", "父子须在同一工作区与 tab 登记"
            if cmd[:3] == ["herdr", "pane", "close"]:
                return 0, "ok", ""
            return 1, "", "unexpected"

        with self.assertRaises(sc.SpawnChildError) as ctx:
            sc.spawn(hub="personal", role="lead", name="rev-agy", cwd="/tmp/wt", runner=fake_runner)
        self.assertEqual(ctx.exception.step, "set_parent")
        self.assertTrue(ctx.exception.rolled_back)
        self.assertIn(["herdr", "pane", "close", "w3J:p9RB"], calls)


if __name__ == "__main__":
    unittest.main()
