"""上游信息：每份快照只查一次；没配上游查出 None 也记住，不在每次打开面板时重跑 Git。"""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.git_changes.mirror_git_upstream as up


class AttachOnceTest(unittest.TestCase):
    def test_missing_upstream_is_read_once_per_snapshot(self):
        listed = {"files": []}
        with mock.patch.object(up, "read", return_value=None) as read:
            up.attach(listed, "/r")
            up.attach(listed, "/r")
        self.assertEqual(read.call_count, 1)
        self.assertIn("upstream", listed)
        self.assertIsNone(listed["upstream"])

    def test_new_snapshot_reads_again(self):
        with mock.patch.object(up, "read", return_value={"name": "origin/main", "ahead": 1, "behind": 0}) as read:
            up.attach({}, "/r")
            self.assertEqual(up.attach({}, "/r")["upstream"]["ahead"], 1)
        self.assertEqual(read.call_count, 2)


if __name__ == "__main__":
    unittest.main()
