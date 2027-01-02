"""讲解页短 TTL：并发复用、参数隔离、超时保留各栏目上次快照。"""
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from tests.test_mirror_materials import Base, mat


class TestMaterialCache(Base):
    def setUp(self):
        super().setUp()
        self.page("#7 方案.html")

    def test_repeated_and_concurrent_calls_scan_once(self):
        barrier = threading.Barrier(4)
        def read(_):
            barrier.wait(timeout=2)
            return mat.flat_files()
        with mock.patch.object(mat.docs, "safe_scan", wraps=mat.docs.safe_scan) as scan:
            with ThreadPoolExecutor(max_workers=4) as pool:
                files = list(pool.map(read, range(4)))
            self.assertEqual(len(files[0]), 1)
            self.assertTrue(all(f is files[0] for f in files))
            self.assertIs(mat.flat_files(), files[0])
            self.assertEqual(scan.call_count, 1)

    def test_expiry_refreshes_files_and_metadata(self):
        with mock.patch.object(mat.time, "monotonic", return_value=100) as clock, \
                mock.patch.object(mat.docs, "safe_scan", wraps=mat.docs.safe_scan) as scan:
            first = mat.flat_files()
            page = self.page("#7 新方案.html")
            self.assertIs(mat.flat_files(), first)
            clock.return_value = 103.1
            fresh = mat.flat_files()
            self.assertEqual(len(fresh), 2)
            self.assertEqual(fresh.metadata[str(page.resolve())]["key"], "tower/#7 新方案.html")
            self.assertEqual(scan.call_count, 2)

    def test_root_and_wait_parameters_have_separate_snapshots(self):
        with mock.patch.object(mat.docs, "safe_scan", wraps=mat.docs.safe_scan) as scan:
            first = mat.flat_files(wait=1)
            self.assertIsNot(mat.flat_files(wait=2), first)
            other = self.d / "other"
            other.mkdir()
            self.page("other.html", where=other)
            with mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(other)})}):
                fresh = mat.flat_files(wait=1)
                self.assertEqual([d["title"] for d in fresh.metadata.values()], ["other"])
            self.assertIs(mat.flat_files(wait=1), first)
            self.assertEqual(scan.call_count, 3)

    def test_timeout_keeps_previous_snapshot_but_successful_empty_clears_it(self):
        with mock.patch.object(mat.time, "monotonic", return_value=100) as clock:
            first = mat.flat_files()
            clock.return_value = 103.1
            with mock.patch.object(mat.docs, "safe_scan", return_value=None):
                fallback = mat.flat_files()
            self.assertEqual(fallback, first)
            self.assertEqual(fallback.metadata, first.metadata)
            clock.return_value = 106.2
            with mock.patch.object(mat.docs, "safe_scan", return_value=[]):
                self.assertEqual(mat.flat_files(), [])

    def test_timeout_without_snapshot_is_empty(self):
        with mock.patch.object(mat.docs, "safe_scan", return_value=None):
            self.assertEqual(mat.flat_files(), [])

    def test_one_timed_out_column_does_not_hide_other_column_updates(self):
        dock = self.d / "dock"
        dock.mkdir()
        page = self.page("dock.html", where=dock)
        roots = json.dumps({"tower": str(self.h), "dock": str(dock)})
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": roots}), \
                mock.patch.object(mat.time, "monotonic", return_value=100) as clock:
            mat.flat_files()
            page.unlink()
            new = self.page("new.html", where=dock)
            clock.return_value = 103.1
            original = mat.docs.safe_scan
            def scan(col, root, **kw):
                return None if col == "tower" else original(col, root, **kw)
            with mock.patch.object(mat.docs, "safe_scan", side_effect=scan):
                files = mat.flat_files()
            self.assertEqual({d["key"] for d in files.metadata.values()},
                             {"tower/#7 方案.html", "dock/new.html"})
            self.assertIn(str(new.resolve()), files)

    def test_hung_metadata_keeps_snapshot_and_does_not_spawn_workers(self):
        with mock.patch.object(mat, "SCAN_WAIT", 0.02), \
                mock.patch.object(mat.time, "monotonic", return_value=100) as clock:
            first = mat.flat_files()
            mat._SCANNED.clear()  # 模拟页面有改动，info 必须真去读
            clock.return_value = 103.1
            release = threading.Event()
            original = mat.info
            def blocked(path):
                release.wait(2)
                return original(path)
            try:
                with mock.patch.object(mat, "info", side_effect=blocked) as info:
                    self.assertEqual(mat.flat_files(), first)
                    clock.return_value = 106.2
                    self.assertEqual(mat.flat_files(), first)
                    self.assertEqual(info.call_count, 1)
            finally:
                release.set()
                for thread in list(mat._COLLECT_STUCK.values()):
                    thread.join(1)
