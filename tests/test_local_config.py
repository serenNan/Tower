import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_app import local_config

ROOT = Path(__file__).resolve().parents[1]
SH = ROOT / "skills/central-hub/scripts/tower_env.sh"


class LocalConfigPy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "tower.env"
        patcher = mock.patch.dict(os.environ, {"TOWER_LOCAL_ENV": str(self.file)})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("DEMO_KEY", None)

    def test_file_parse_forms(self):
        self.file.write_text('# c\n\nDEMO_KEY="a b"\nexport OTHER=\'x\'\nBARE = y \nNOEQ\n', encoding="utf-8")
        self.assertEqual(local_config.get("DEMO_KEY"), "a b")
        self.assertEqual(local_config.get("OTHER"), "x")
        self.assertEqual(local_config.get("BARE"), "y")
        self.assertEqual(local_config.get("NOEQ"), "")

    def test_env_beats_file_and_empty_env_disables(self):
        self.file.write_text("DEMO_KEY=file\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"DEMO_KEY": "env"}):
            self.assertEqual(local_config.get("DEMO_KEY"), "env")
        with mock.patch.dict(os.environ, {"DEMO_KEY": ""}):
            self.assertEqual(local_config.get("DEMO_KEY"), "")
        self.assertEqual(local_config.get("DEMO_KEY"), "file")

    def test_missing_everything_is_empty_and_require_names_key_and_path(self):
        self.assertEqual(local_config.get("DEMO_KEY"), "")
        with self.assertRaises(local_config.ConfigMissing) as cm:
            local_config.require("DEMO_KEY")
        self.assertIn("DEMO_KEY", str(cm.exception))
        self.assertIn(str(self.file), str(cm.exception))

    def test_cache_by_mtime_and_size(self):
        self.file.write_text("DEMO_KEY=one\n", encoding="utf-8")
        self.assertEqual(local_config.get("DEMO_KEY"), "one")
        with mock.patch("builtins.open", side_effect=AssertionError("不该重读")):
            self.assertEqual(local_config.get("DEMO_KEY"), "one")
        self.file.write_text("DEMO_KEY=three\n", encoding="utf-8")  # 大小变了
        self.assertEqual(local_config.get("DEMO_KEY"), "three")

    def test_unreadable_file_is_treated_as_missing_not_crash(self):
        self.file.write_bytes(b"DEMO_KEY=\xff\xfe\n")
        self.assertEqual(local_config.get("DEMO_KEY"), "")
        self.file.unlink()
        self.file.mkdir()  # 路径是目录：open 抛 IsADirectoryError
        self.assertEqual(local_config.get("DEMO_KEY"), "")

    def test_cli_get_and_missing(self):
        self.file.write_text("DEMO_KEY=v1\n", encoding="utf-8")
        env = dict(os.environ)
        ok = subprocess.run([sys.executable, "-m", "tower_app.local_config", "get", "DEMO_KEY"],
                            cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual((ok.returncode, ok.stdout), (0, "v1\n"))
        miss = subprocess.run([sys.executable, "-m", "tower_app.local_config", "get", "NOPE_KEY"],
                              cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(miss.returncode, 3)
        self.assertIn("NOPE_KEY", miss.stderr)

    def test_default_path_inside_worktree_maps_to_main_repo(self):
        os.environ.pop("TOWER_LOCAL_ENV")
        p = local_config.env_file()
        self.assertEqual(p.name, "tower.env")
        self.assertEqual(p.parent.name, ".local")
        self.assertNotIn("/.claude/worktrees/", str(p))


def sh(script, **env):
    full = dict(os.environ, **env)
    return subprocess.run(["sh", "-c", f'TOWER_ROOT="{ROOT}"; . "{SH}"; {script}'],
                          env=full, capture_output=True, text=True)


class LocalConfigSh(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name) / "tower.env"
        self.file.write_text('# c\nDEMO_KEY="a b"\nexport OTHER=\'x\'\nBARE=y  \n', encoding="utf-8")

    def test_reads_forms(self):
        r = sh('printf "%s|%s|%s" "$(tower_cfg DEMO_KEY)" "$(tower_cfg OTHER)" "$(tower_cfg BARE)"',
               TOWER_LOCAL_ENV=str(self.file))
        self.assertEqual(r.stdout, "a b|x|y")

    def test_env_beats_file_and_empty_env_disables(self):
        r = sh('tower_cfg DEMO_KEY', TOWER_LOCAL_ENV=str(self.file), DEMO_KEY="env")
        self.assertEqual(r.stdout, "env")
        r = sh('tower_cfg DEMO_KEY', TOWER_LOCAL_ENV=str(self.file), DEMO_KEY="")
        self.assertEqual(r.stdout, "")

    def test_require_reports_key_and_path(self):
        r = sh('tower_cfg_require NOPE_KEY; echo "rc=$?"', TOWER_LOCAL_ENV=str(self.file))
        self.assertIn("rc=1", r.stdout)
        self.assertIn("NOPE_KEY", r.stderr)
        self.assertIn(str(self.file), r.stderr)

    def test_unreadable_or_non_utf8_file_is_missing_and_silent(self):
        bad = Path(self.tmp.name) / "bad.env"
        bad.write_bytes(b"DEMO_KEY=\xff\xfe\n")
        r = sh('tower_cfg DEMO_KEY; echo "rc=$?"', TOWER_LOCAL_ENV=str(bad))
        self.assertEqual((r.stdout, r.stderr), ("rc=0\n", ""))
        locked = Path(self.tmp.name) / "locked.env"
        locked.write_text("DEMO_KEY=v\n", encoding="utf-8")
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o600)
        if os.access(locked, os.R_OK):
            self.skipTest("以 root 或宽松权限运行，无法造出不可读文件")
        r = sh('tower_cfg DEMO_KEY; echo "rc=$?"', TOWER_LOCAL_ENV=str(locked))
        self.assertEqual((r.stdout, r.stderr), ("rc=0\n", ""))
        r = sh('tower_cfg_require DEMO_KEY; echo "rc=$?"', TOWER_LOCAL_ENV=str(locked))
        self.assertIn("rc=1", r.stdout)

    def test_missing_file_is_empty(self):
        r = sh('tower_cfg DEMO_KEY', TOWER_LOCAL_ENV=str(Path(self.tmp.name) / "none.env"))
        self.assertEqual((r.returncode, r.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
