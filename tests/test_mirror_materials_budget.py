"""讲解页目录与元数据共用有限等待，单次快照跨会话复用。"""
import threading
from unittest import mock

from tests.test_mirror_materials import Base, mat


class TestMaterialBudget(Base):
    def setUp(self):
        super().setUp()
        self.page("#7 方案.html")
        self.enterContext(mock.patch.object(mat, "SCAN_WAIT", 0.03, create=True))

    def check_blocked(self, target, method):
        entered, release = threading.Event(), threading.Event()
        workers = []

        def blocked(*args, **kwargs):
            entered.set()
            release.wait(5)
            return None

        def start_worker(**kwargs):
            worker = threading.Thread(**kwargs)
            workers.append(worker)
            worker.join = mock.Mock(wraps=worker.join)
            return worker

        with mock.patch.object(mat, 'threading', Thread=start_worker), \
                mock.patch.object(target, method, side_effect=blocked) as operation, \
                mock.patch.object(mat, '_COLLECT_STUCK', {}), \
                mock.patch.object(mat, 'time', wraps=mat.time) as clock:
            clock.monotonic.return_value = 100
            try:
                self.assertEqual(mat.for_task(self.task), [])
                self.assertTrue(entered.wait(2))
                clock.monotonic.return_value += mat.CACHE_TTL + 1
                self.assertEqual(mat.flat_files(), [])
                self.assertEqual(len(workers), 1)
                workers[0].join.assert_called_once_with(mat.SCAN_WAIT)
                operation.assert_called_once()
                self.assertTrue(workers[0].is_alive())
            finally:
                release.set()
                for worker in workers:
                    worker.join(2)
                    self.assertFalse(worker.is_alive())

    def test_for_task_cannot_block_on_synchronous_listing(self):
        self.check_blocked(mat.docs, 'safe_scan')

    def test_metadata_hang_has_one_wait_and_no_repeated_worker(self):
        with mock.patch.object(mat.docs, 'safe_scan', return_value=[('#7 方案.html', 0)]):
            self.check_blocked(mat, 'info')

    def test_snapshot_reused_without_file_io_and_results_are_copied(self):
        files = mat.flat_files()
        with mock.patch.object(mat, "info", side_effect=AssertionError("不能重读")), \
                mock.patch.object(mat.os, "listdir", side_effect=AssertionError("不能重列")):
            first = mat.for_pane("#7 x", self.task, files, {})
            first[0]["unread"] = False
            second = mat.for_pane("#7 x", self.task, files, {})
            self.assertTrue(second[0]["unread"])
            self.assertNotIn("unread", files.metadata[files[0]])

    def test_personal_worktree_prefers_own_source_then_main(self):
        clock = self.enterContext(mock.patch.object(mat.time, "monotonic", return_value=100))
        repo = self.h.parent.parent
        own = repo / ".claude/worktrees/own/.local/handoff"
        sibling = repo / ".claude/worktrees/sibling/.local/handoff"
        own.mkdir(parents=True)
        sibling.mkdir(parents=True)
        self.page("个人调研 主仓库.html")
        page = self.page("个人调研 本线.html", where=own, age=300)
        self.page("个人调研 兄弟.html", where=sibling, age=10)
        cwd = str(own.parent.parent / "src")
        self.assertEqual([d["title"] for d in mat.for_pane("个人调研", None, cwd=cwd)], ["个人调研 本线"])
        page.unlink()
        clock.return_value += 3.1
        self.assertEqual([d["title"] for d in mat.for_pane("个人调研", None, cwd=cwd)], ["个人调研 主仓库"])
