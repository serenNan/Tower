"""worktree 讲解页的虚拟路径、安全边界和共享扫描预算。"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_docs as docs


class TestWorktreeDocs(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.repo = Path(self.tmp) / "repo"
        self.root = self.repo / ".local/handoff"
        self.root.mkdir(parents=True)
        self.tree = self.repo / ".claude/worktrees"
        self.wt = self.tree / "feature"
        self.handoff = self.wt / ".local/handoff"
        self.handoff.mkdir(parents=True)
        self.name = "#7 同名 方案.html"
        (self.root / self.name).write_text("main")
        (self.handoff / self.name).write_text("worktree")
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.root)})}))
        docs._STUCK.clear()
        self.addCleanup(docs._STUCK.clear)

    def test_sources_and_distinct_round_trip(self):
        self.assertEqual(list(docs.source_roots("tower")), [("", self.root), ("@worktree/feature/", self.handoff)])
        main = docs.split(self.root / self.name)
        wt = docs.split(self.handoff / self.name)
        self.assertEqual(main, ("tower", self.name))
        self.assertEqual(wt, ("tower", "@worktree/feature/" + self.name))
        self.assertEqual(docs.locate(*wt), str((self.handoff / self.name).resolve()))
        self.assertIn("%40worktree/feature/", docs.to_url(self.handoff / self.name))

    def test_scan_one_layer_and_deleted_source_disappears(self):
        nested = self.wt / ".claude/worktrees/nested/.local/handoff"
        nested.mkdir(parents=True)
        (nested / "nested.html").write_text("x")
        self.assertEqual({r for r, _ in docs.safe_scan("tower", self.root)},
                         {self.name, "@worktree/feature/" + self.name})
        (self.handoff / self.name).unlink()
        self.handoff.rmdir()
        self.assertEqual({r for r, _ in docs.safe_scan("tower", self.root)}, {self.name})
        self.assertIsNone(docs.locate("tower", "@worktree/feature/" + self.name))

    def test_no_sources_for_non_flat_or_arbitrary_roots(self):
        self.assertEqual(list(docs.source_roots("kehu", self.root)), [("", self.root)])
        self.assertEqual(list(docs.source_roots("tower", Path(self.tmp))), [("", Path(self.tmp))])

    def test_traversal_and_symlink_escape_rejected(self):
        outside = Path(self.tmp) / "outside"
        outside.mkdir()
        (outside / "page.html").write_text("secret")
        for name in ("escape", "escape-local", "escape-handoff"):
            wt = self.tree / name
            if name == "escape":
                wt.symlink_to(outside, target_is_directory=True)
            else:
                wt.mkdir()
                if name == "escape-local":
                    (wt / ".local").symlink_to(outside, target_is_directory=True)
                else:
                    (wt / ".local").mkdir()
                    (wt / ".local/handoff").symlink_to(outside, target_is_directory=True)
            self.assertIsNone(docs.locate("tower", f"@worktree/{name}/page.html"))
        (self.handoff / "link.html").symlink_to(outside / "page.html")
        for rel in ("@worktree/feature/link.html", "@worktree/../page.html", "@worktree/feature/../../page.html"):
            self.assertIsNone(docs.locate("tower", rel))
        self.assertNotIn("@worktree/feature/link.html", {r for r, _ in docs.safe_scan("tower", self.root)})

    def test_shared_count_limit_and_single_wait_for_stuck_worktree(self):
        second = self.tree / "second/.local/handoff"
        second.mkdir(parents=True)
        (second / "extra.html").write_text("x")
        with mock.patch.object(docs, "SCAN_LIMIT", 1):
            self.assertEqual(len(docs.safe_scan("tower", self.root)), 1)
        with mock.patch.object(docs, "SCAN_LIMIT", 2):
            self.assertEqual(len(docs.safe_scan("tower", self.root)), 2)
        event = threading.Event()
        original = docs._scan
        def scan(root, recursive):
            if Path(root) == self.handoff:
                event.wait(2)
            return original(root, recursive)
        with mock.patch.object(docs, "_scan", side_effect=scan):
            start = time.monotonic()
            self.assertIsNone(docs.safe_scan("tower", self.root, wait=0.03))
            self.assertIsNone(docs.safe_scan("tower", self.root, wait=0.03))
            self.assertLess(time.monotonic() - start, 0.3)
            event.set()

    def test_worktree_count_limit_and_root_stat_inside_thread(self):
        second = self.tree / "second/.local/handoff"
        second.mkdir(parents=True)
        (second / "extra.html").write_text("x")
        with mock.patch.object(docs, "WORKTREE_LIMIT", 1):
            self.assertEqual(len(list(docs.source_roots("tower"))), 2)
        event = threading.Event()
        def is_dir(path):
            event.wait(2)
            return True
        with mock.patch.object(Path, "is_dir", is_dir):
            start = time.monotonic()
            self.assertIsNone(docs.safe_scan("tower", self.root, wait=0.03))
            self.assertLess(time.monotonic() - start, 0.3)
            event.set()

    def test_split_rejects_symlink_into_another_allowed_source(self):
        sibling = self.tree / "sibling/.local/handoff"
        sibling.mkdir(parents=True)
        page = sibling / "other.html"
        page.write_text("other")
        link = self.handoff / "alias.html"
        link.symlink_to(page)
        self.assertIsNone(docs.split(link))
        self.assertIsNone(docs.to_url(link))
        self.assertIsNone(docs.locate("tower", "@worktree/feature/alias.html"))

    def test_scan_budget_counts_non_html_entries(self):
        with mock.patch.object(docs, "SCAN_LIMIT", 2), mock.patch.object(docs.os, "scandir") as scan:
            class Entry:
                name = "ignored.txt"
                def is_dir(self, **kwargs):
                    return False
            entries = [Entry() for _ in range(20)]
            scan.return_value.__enter__.return_value = iter(entries)
            scan.return_value.__exit__.return_value = False
            self.assertEqual(docs._scan(self.root, False), [])
            # 计数在枚举时消耗；不允许为了找 html 把所有条目读完。
            self.assertEqual(len(list(scan.return_value.__enter__.return_value)), 18)


if __name__ == "__main__":
    unittest.main()
