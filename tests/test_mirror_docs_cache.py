"""缓存根解析而不缓存文件解析，目录变成逃逸符号链接后最多三秒失效。"""
import os
import unittest
from unittest import mock

from tests import test_mirror_docs_worktrees as worktrees


class TestDocsRootCache(unittest.TestCase):
    setUp = worktrees.TestWorktreeDocs.setUp

    def test_info_reuses_root_realpaths_but_checks_each_file(self):
        import tower_app.features.web.chat.mirror_materials as mat
        docs = mat.docs
        path = self.handoff / self.name
        mat.info(path)
        with mock.patch.object(docs.os.path, "realpath", wraps=os.path.realpath) as real:
            for _ in range(3):
                self.assertIsNotNone(mat.info(path))
        paths = [os.fspath(call.args[0]) for call in real.call_args_list]
        roots = {str(self.root), str(self.repo), str(self.tree), str(self.wt), str(self.handoff)}
        self.assertFalse(roots.intersection(paths), paths)
        self.assertIn(str(path), paths)

    def test_cached_worktree_root_cannot_allow_new_symlink_escape(self):
        import tower_app.features.web.core.mirror_docs as docs
        outside = self.repo.parent / "outside"
        outside.mkdir()
        (outside / self.name).write_text("secret")
        rel = "@worktree/feature/" + self.name
        with mock.patch.object(docs.time, "monotonic", return_value=100) as clock:
            self.assertIsNotNone(docs.locate("tower", rel))
            self.handoff.rename(self.handoff.with_name("old"))
            self.handoff.symlink_to(outside, target_is_directory=True)
            clock.return_value = 103.1
            self.assertIsNone(docs.locate("tower", rel))
            self.assertIsNone(docs.split(self.handoff / self.name))

    def test_expiry_rechecks_root_realpaths(self):
        import tower_app.features.web.core.mirror_docs as docs
        rel = "@worktree/feature/" + self.name
        with mock.patch.object(docs.time, "monotonic", return_value=100) as clock:
            self.assertIsNotNone(docs.locate("tower", rel))
            with mock.patch.object(docs.os.path, "realpath", wraps=os.path.realpath) as real:
                clock.return_value = 103.1
                self.assertIsNotNone(docs.locate("tower", rel))
                paths = {os.fspath(call.args[0]) for call in real.call_args_list}
                self.assertIn(str(self.handoff), paths)
                self.assertIn(str(self.tree), paths)

    def test_file_symlink_escape_is_rejected_even_with_warm_roots(self):
        import tower_app.features.web.core.mirror_docs as docs
        path = self.handoff / self.name
        rel = "@worktree/feature/" + self.name
        self.assertIsNotNone(docs.locate("tower", rel))
        outside = self.repo.parent / "secret.html"
        outside.write_text("secret")
        path.unlink()
        path.symlink_to(outside)
        self.assertIsNone(docs.locate("tower", rel))
        self.assertIsNone(docs.split(path))
