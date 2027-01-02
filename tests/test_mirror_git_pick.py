"""手选 worktree：按 sid 隔离、缺失/坏档当自动、原子写、环境变量覆盖；GET 不写。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.git_changes.mirror_git_pick as pick


class PickStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.enterContext(self.tmp)
        self.file = Path(self.tmp.name) / "pick.json"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_GIT_PICK": str(self.file)}))

    def test_env_overrides_path(self):
        self.assertEqual(pick.path(), self.file)

    def test_missing_file_means_auto(self):
        self.assertEqual(pick.load(), {})
        self.assertEqual(pick.get("s1"), "")

    def test_corrupt_file_means_auto(self):
        self.file.write_text("{not json", encoding="utf-8")
        self.assertEqual(pick.load(), {})
        self.assertEqual(pick.get("s1"), "")

    def test_non_absolute_values_are_dropped(self):
        self.file.write_text(json.dumps({"s1": "relative", "s2": "/wt/x", "s3": 5}), encoding="utf-8")
        self.assertEqual(pick.load(), {"s2": "/wt/x"})

    def test_sessions_are_isolated(self):
        pick.set("s1", "/wt/x")
        self.assertEqual(pick.get("s1"), "/wt/x")
        self.assertEqual(pick.get("s2"), "")

    def test_clear_removes_only_that_session(self):
        pick.set("s1", "/wt/x")
        pick.set("s2", "/wt/y")
        pick.set("s1", "")
        self.assertEqual(pick.load(), {"s2": "/wt/y"})

    def test_write_is_atomic_and_leaves_no_tmp(self):
        pick.set("s1", "/wt/x")
        self.assertEqual([p.name for p in self.file.parent.iterdir()], ["pick.json"])
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), {"s1": "/wt/x"})

    def test_empty_sid_writes_nothing(self):
        pick.set("", "/wt/x")
        self.assertFalse(self.file.exists())


if __name__ == "__main__":
    unittest.main()
