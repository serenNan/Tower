"""停放、交接插件开关与旧路径转接：重开不误伤在途作业、只剩缓存文件夹也不崩、关着不发起。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests.test_mirror_server  # noqa: F401 先把脚本目录放进搜索路径
from tower_app.features.web.core import mirror_plugins
from tower_app.features.web.core import mirror_ledger_views as views
from tower_plugins.parking import hooks

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ("auto_park", "park_start", "park_receipt_cli", "handover_cli")


class Restart(unittest.TestCase):
    def test_reopening_in_the_same_process_leaves_live_jobs_alone(self):
        with mock.patch.object(hooks, "_recovered", False), \
                mock.patch.object(hooks.park_service, "recover", return_value=2) as recover:
            self.assertEqual(hooks.start(), 2)
            self.assertEqual(hooks.start(), 0)
        recover.assert_called_once()


class Shims(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def run_script(self, script, *args, off=()):
        flags = self.tmp / "features.json"
        flags.write_text(json.dumps({name: False for name in off}))
        return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "TOWER_FEATURES_FILE": str(flags)})

    def test_leftover_cache_folder_counts_as_removed(self):
        there = self.tmp / "repo/skills/central-hub/scripts"
        there.mkdir(parents=True)
        for plugin in ("parking", "handover"):
            (self.tmp / "repo/tower_plugins" / plugin / "__pycache__").mkdir(parents=True)
        os.symlink(ROOT / "tower_app", self.tmp / "repo/tower_app")
        for name in SCRIPTS:
            shutil.copy(ROOT / f"skills/central-hub/scripts/{name}.py", there)
            got = self.run_script(there / f"{name}.py", "--help")
            self.assertNotIn("Traceback", got.stderr, name)
            self.assertEqual(got.returncode, 1 if name == "park_start" else 0, name)  # 要人看结果的得说没做

    def test_start_is_refused_while_the_plugin_is_off(self):
        folder = ROOT / "skills/central-hub/scripts"
        got = self.run_script(folder / "park_start.py", "0", off=["parking"])
        self.assertEqual((got.returncode, got.stdout), (1, ""))
        self.assertIn("没打开", got.stderr)
        got = self.run_script(folder / "auto_park.py", off=["parking"])
        self.assertEqual((got.returncode, got.stdout, got.stderr), (0, "", ""))


class LedgerTab(unittest.TestCase):
    def test_parked_tab_goes_away_with_the_plugin(self):
        with mock.patch.object(mirror_plugins, "has", return_value=False):
            self.assertNotIn("已停放", views.tabs("/ledger"))
            self.assertIn("已停放", views.tabs("/ledger?view=parked"))
        with mock.patch.object(mirror_plugins, "has", return_value=True):
            self.assertIn("已停放", views.tabs("/ledger"))


class Order(unittest.TestCase):
    def test_ranked_parts_come_first(self):
        with mock.patch.object(mirror_plugins, "ask_all", return_value=[("a", "A"), ("b", (40, "B")), ("c", "")]):
            self.assertEqual(mirror_plugins.joined("x"), "BA")


if __name__ == "__main__":
    unittest.main()
