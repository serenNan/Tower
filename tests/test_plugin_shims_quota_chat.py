"""额度、微信、飞书、续登的旧命令入口：插件关着说清楚，文件夹只剩缓存也不崩，开着照常有输出。"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLIS = {"feishu_chat": "tower_app.features.coordination.feishu.cli", "wechat": "tower_app.features.coordination.wechat.cli",
        "quota": "tower_app.features.biz.quota.mirror_line_cost"}


class OldEntries(unittest.TestCase):
    def run_in(self, root, *args, features="{}"):
        file = Path(self.tmp) / "features.json"
        file.write_text(features)
        env = {**os.environ, "TOWER_FEATURES_FILE": str(file), "TOWER_LINE_COST": str(Path(self.tmp) / "none.json")}
        env.pop("PYTHONPATH", None)
        return subprocess.run([sys.executable, "-W", "ignore", *args], cwd=root, env=env, capture_output=True, text=True, timeout=60)

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())

    def test_closed_plugin_says_so(self):
        for one, mod in CLIS.items():
            got = self.run_in(REPO, "-m", mod, features='{"%s": false}' % one)
            self.assertIn("插件没打开", got.stdout + got.stderr, mod)
            self.assertNotIn("Traceback", got.stderr)

    def test_folder_with_only_cache_left(self):
        root = Path(self.tmp) / "repo"
        shutil.copytree(REPO / "tower_app", root / "tower_app", ignore=shutil.ignore_patterns("__pycache__"))
        for one in CLIS:
            (root / "tower_plugins" / one / "__pycache__").mkdir(parents=True)
        (root / "tower_plugins" / "__init__.py").touch()
        for mod in CLIS.values():
            got = self.run_in(root, "-m", mod)
            self.assertIn("插件没打开", got.stdout + got.stderr, mod)
            self.assertNotIn("Traceback", got.stderr)

    def test_line_cost_still_prints(self):
        got = self.run_in(REPO, "-m", CLIS["quota"], "24")
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertTrue(got.stdout.strip())


if __name__ == "__main__":
    unittest.main()
