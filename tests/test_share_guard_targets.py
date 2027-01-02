"""沙箱守卫：各程序的安装、检查、卸载（临时主目录，不碰真配置）。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_plugins.share.guard import install, session, targets


class TargetsTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        (self.home / ".config" / "opencode").mkdir(parents=True)
        (self.home / ".config" / "opencode" / "opencode.json").write_text(json.dumps({"plugin": ["/x/other.js"], "model": "m"}))
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "hooks.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]}}))
        (self.home / ".gemini" / "config").mkdir(parents=True)
        (self.home / ".gemini" / "config" / "hooks.json").write_text(json.dumps({"clawd": {"Stop": []}}))
        p = mock.patch.object(Path, "home", return_value=self.home)
        p.start()
        self.addCleanup(p.stop)

    def test_install_check_remove_roundtrip(self):
        for name, (inst, check, rm) in targets.TARGETS.items():
            self.assertTrue(check(), name)
            self.assertTrue(inst(), name)
            self.assertIsNone(check(), name)
            self.assertFalse(inst(), name)  # 幂等
        oc = json.loads((self.home / ".config/opencode/opencode.json").read_text())
        self.assertEqual((oc["plugin"][0], oc["model"]), ("/x/other.js", "m"))
        cx = json.loads((self.home / ".codex/hooks.json").read_text())["hooks"]
        self.assertIn("--agent codex", cx["PreToolUse"][0]["hooks"][0]["command"])
        self.assertIn("Stop", cx)
        ag = json.loads((self.home / ".gemini/config/hooks.json").read_text())
        self.assertIn("clawd", ag)
        self.assertTrue(os.path.islink(self.home / ".pi/agent/extensions/tower-share-guard.ts"))
        self.assertTrue(list((self.home / ".codex").glob("hooks.json.bak-share-guard-*")))
        for name, (inst, check, rm) in targets.TARGETS.items():
            self.assertTrue(rm(), name)
            self.assertTrue(check(), name)
        self.assertIn("clawd", json.loads((self.home / ".gemini/config/hooks.json").read_text()))

    def test_unreadable_config_left_alone(self):
        f = self.home / ".config/opencode/opencode.json"
        f.write_text('{ // 注释\n "plugin": [] }')
        with self.assertRaises(targets.Unreadable):
            targets.opencode_install()
        self.assertIn("注释", f.read_text())
        self.assertTrue(targets.opencode_check())

    def test_moved_hook_not_ready(self):
        targets.codex_install()
        with mock.patch.object(targets, "_hook", return_value="/gone/hook.py"):
            self.assertTrue(targets.codex_check())
            self.assertTrue(targets.codex_install())  # 换成新路径，旧的去掉
        cx = json.loads((self.home / ".codex/hooks.json").read_text())["hooks"]["PreToolUse"]
        self.assertEqual(len(cx), 1)

    def test_ready_per_agent(self):
        with mock.patch.object(install.srt_cfg, "srt_cli", return_value=Path(__file__)), \
                mock.patch.object(install.srt_cfg, "node_bin", return_value="/bin/sh"):
            self.assertIn("没装", install.ready("pi"))
            targets.pi_install()
            self.assertIsNone(install.ready("pi"))
            self.assertIn("不支持", install.ready("gemini"))


class LaunchTest(unittest.TestCase):
    def test_launch_commands(self):
        self.assertIn("--session-id S", session.launch_cmd("pi", "/bin/pi", "t1", "S", "x"))
        self.assertIn("--dangerously-skip-permissions", session.launch_cmd("agy", "/bin/agy", "t1", "S", "x"))
        for a in ("claude", "pi", "opencode", "agy", "codex"):
            self.assertIn("TOWER_SHARE_GUARD_STICKY=t1", session.launch_cmd(a, f"/bin/{a}", "t1", "S", "x"))


if __name__ == "__main__":
    unittest.main()
