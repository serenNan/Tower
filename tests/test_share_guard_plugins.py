"""沙箱守卫：Pi、OpenCode 插件冒烟（node 跑插件，模拟事件，走真 hook.py）。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node", path="/opt/homebrew/bin:/usr/local/bin:/usr/bin"), "没有 node")
class PluginTest(unittest.TestCase):
    def test_pi_and_opencode(self):
        t = Path(tempfile.mkdtemp())
        (t / "proj").mkdir()
        (t / "proj" / "ok.txt").write_text("ok")
        env = {**os.environ, "HERDR_PANE_ID": "", "TOWER_SHARE_GUARD_DIR": str(t / "guard"), "TOWER_SHARE_WORK": str(t / "work"),
               "TOWER_SRT_CLI": str(t / "no-srt.js"), "PROJ": str(t / "proj")}
        node = shutil.which("node", path="/opt/homebrew/bin:/usr/local/bin:/usr/bin")
        r = subprocess.run([node, "--experimental-strip-types", "--no-warnings", str(ROOT / "tests/share_guard_plugins.mjs"), str(ROOT)],
                           capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        o = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(o["pi_input"]["action"], "transform")
        self.assertTrue(o["pi_read_out"]["block"])
        self.assertIsNone(o["pi_read_in"])
        self.assertTrue(o["pi_bash"]["block"])  # 测试里没装沙箱运行器：命令一律拒绝，不裸跑
        self.assertEqual(o["pi_bash_cmd"], "ls")
        self.assertTrue(o["pi_web"]["block"])
        self.assertTrue(o["pi_still"]["block"])  # 主人插话：访客那轮没结束仍受限
        self.assertIsNone(o["pi_after"])  # 本轮结束后恢复
        self.assertTrue(o["oc_ctx"])
        self.assertTrue(o["oc_shell"])  # 会话页认得这个壳，不当成用户说的话显示
        self.assertIn("err", o["oc_read_out"])
        self.assertTrue(o["oc_read_in"]["ok"])
        self.assertIn("err", o["oc_bash"])
        self.assertIn("err", o["oc_webfetch"])
        self.assertTrue(o["oc_after"]["ok"])


if __name__ == "__main__":
    unittest.main()
