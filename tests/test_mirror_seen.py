"""mirror_seen 单测：读过记录原子写、加锁、未读判断。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.docs.mirror_seen as sn  # noqa: E402


class TestSeen(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.f = Path(t.name) / "sub" / "seen.json"
        p = mock.patch.dict(os.environ, {"TOWER_DOCS_SEEN": str(self.f)})
        p.start()
        self.addCleanup(p.stop)

    def test_mark_and_unread(self):
        sn.mark("dock/#8 a.html", 100)
        self.assertEqual(json.loads(self.f.read_text()), {"dock/#8 a.html": 100})
        s = sn.load()
        self.assertFalse(sn.unread("dock/#8 a.html", 99, s))
        self.assertTrue(sn.unread("dock/#8 a.html", 101, s))  # 修改时间晚于读过时间 = 没读
        self.assertTrue(sn.unread("dock/新.html", 1, s))  # 从没读过

    def test_atomic_no_tmp_left_and_lock_is_separate_file(self):
        sn.mark("a", 1)
        self.assertEqual(sorted(p.name for p in self.f.parent.iterdir()), ["seen.json", "seen.json.lock"])

    def test_concurrent_marks_all_land(self):
        ts = [threading.Thread(target=sn.mark, args=(f"k{i}", i)) for i in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(sn.load()), 20)

    def test_broken_file_or_unwritable_dir_is_harmless(self):
        self.f.parent.mkdir(parents=True)
        self.f.write_text("{坏的")
        self.assertEqual(sn.load(), {})
        sn.mark("a", 1)
        self.assertEqual(sn.load(), {"a": 1})
        with mock.patch.object(sn.os, "replace", side_effect=OSError):
            sn.mark("b", 2)  # 不抛

    def test_cap(self):
        with mock.patch.object(sn, "KEEP", 3):
            for i in range(6):
                sn.mark(f"k{i}", i + 1)
        self.assertEqual(set(sn.load()), {"k3", "k4", "k5"})


if __name__ == "__main__":
    unittest.main()
