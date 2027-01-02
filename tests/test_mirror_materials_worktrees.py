"""worktree 页面选择、来源、反向会话及刷新链接。"""
import json
import os
import shutil
import time
from unittest import mock

from tests.test_mirror_materials import Base
import tower_app.features.web.home.mirror_docs_index as dix
import tower_app.features.web.home.mirror_links as links
import tower_plugins.docs.mirror_live as live
import tower_app.features.web.chat.mirror_materials as mat


class TestWorktreeMaterials(Base):
    def setUp(self):
        super().setUp()
        self.wt = self.d / "repo/.claude/worktrees/topic"
        self.wh = self.wt / ".local/handoff"
        self.wh.mkdir(parents=True)
        self.wtask = {**self.task, "repo": str(self.wt), "pane": "w1:p7", "state": "open"}
        dix._cache.clear()

    def test_own_pages_win_over_newer_main_and_sibling(self):
        self.page("#7 方案.html", age=10)
        own = self.page("#7 方案.html", age=100, where=self.wh)
        other = self.d / "repo/.claude/worktrees/other/.local/handoff"
        other.mkdir(parents=True)
        self.page("#7 别的会话.html", age=1, where=other)
        ds = mat.for_pane("#7 x", self.wtask)
        self.assertEqual([d["key"] for d in ds], ["tower/@worktree/topic/#7 方案.html"])
        self.assertEqual(ds[0]["source"], "worktree topic")
        self.assertEqual(dix.doc_url(self.wtask), mat.info(own)["url"])
        self.assertEqual(len({d["key"] for d in map(mat.info, mat.flat_files())}), 3)

    def test_fallback_excludes_old_number_reuse_and_deleted_worktree(self):
        clock = self.enterContext(mock.patch.object(mat.time, "monotonic", return_value=100))
        self.page("#7 主仓库.html")
        self.page("#7 复用前.html", age=7200, where=self.wh)
        self.assertEqual([d["title"] for d in mat.for_task(self.wtask)], ["主仓库"])
        self.page("#7 本线.html", where=self.wh)
        clock.return_value += 3.1
        self.assertEqual([d["title"] for d in mat.for_task(self.wtask)], ["本线"])
        shutil.rmtree(self.wt)
        clock.return_value += 3.1
        self.assertEqual([d["title"] for d in mat.for_task(self.wtask)], ["主仓库"])
        self.assertEqual(len(mat.flat_files()), 1)

    def test_cwd_in_worktree_overrides_main_ledger(self):
        self.page("#7 主仓库.html")
        self.page("#7 本线.html", where=self.wh)
        nested = self.wt / "src"
        nested.mkdir()
        original = dict(self.task)
        ds = mat.for_pane("#7 x", self.task, cwd=str(nested))
        self.assertEqual([d["source"] for d in ds], ["worktree topic"])
        self.assertEqual(self.task, original)

    def test_reverse_link_only_matches_own_worktree_and_main_fallback(self):
        own = self.page("#7 本线.html", where=self.wh)
        main = self.page("#7 主仓库.html")
        (self.d / "tasks.json").write_text(json.dumps({"tasks": [self.wtask]}))
        self.assertEqual(links.chat_url(str(own)), "/s/w1%3Ap7")
        self.assertEqual(links.chat_url(str(main)), "/s/w1%3Ap7")
        other = self.d / "repo/.claude/worktrees/other/.local/handoff"
        other.mkdir(parents=True)
        sibling = self.page("#7 本线.html", where=other)
        self.assertIsNone(links.chat_url(str(sibling)))

    def test_reverse_link_uses_live_cwd_and_closed_tasks_are_ignored(self):
        own = self.page("#7 本线.html", where=self.wh)
        task = {**self.task, "pane": "w1:p7", "state": "open"}
        ledger = self.d / "tasks.json"
        ledger.write_text(json.dumps({"tasks": [task]}))
        groups = [("Tower", [dict(id="w1:p7", cwd=str(self.wt / "src"))])]
        self.assertEqual(links.chat_url(str(own), groups), "/s/w1%3Ap7")
        task["state"] = "closed"
        ledger.write_text(json.dumps({"tasks": [task]}))
        self.assertIsNone(links.chat_url(str(own), groups))

    def test_cwd_changes_do_not_reuse_other_worktree_cached_url(self):
        self.page("#7 本线.html", where=self.wh)
        other = self.d / "repo/.claude/worktrees/other/.local/handoff"
        other.mkdir(parents=True)
        self.page("#7 另一份.html", where=other)
        a = dix.doc_url(mat.context_task(self.task, str(self.wt)), now=100)
        b = dix.doc_url(mat.context_task(self.task, str(other.parent.parent)), now=101)
        self.assertNotEqual(a, b)

    def test_probe_latest_stays_in_same_source(self):
        old = self.page("#7 旧.html", age=100, where=self.wh)
        new = self.page("#7 新.html", age=20, where=self.wh)
        self.page("#7 主仓库.html", age=1)
        self.assertEqual(live.latest_url("tower", str(old)), mat.info(new)["url"])
        plain = self.page("无编号.html", where=self.wh)
        self.assertEqual(live.latest_url("tower", str(plain)), mat.info(plain)["url"])

    def test_archive_probe_does_not_follow_other_archive_file(self):
        archive = self.wh / "归档"
        archive.mkdir()
        old = self.page("#7 旧.html", age=100, where=archive)
        self.page("#7 新.html", age=1, where=archive)
        self.assertEqual(live.latest_url("tower", str(old)), mat.info(old)["url"])

    def test_worktree_directory_symlink_cannot_alias_sibling_source(self):
        page = self.page("#7 本线.html", where=self.wh)
        alias = self.wt.parent / "alias"
        alias.symlink_to(self.wt, target_is_directory=True)
        self.assertIsNone(mat.docs.locate("tower", "@worktree/alias/" + page.name))

    def test_configured_repository_alias_and_canonical_task_both_match(self):
        self.page("#7 主仓库.html")
        self.page("#7 本线.html", where=self.wh)
        alias = self.d / "alias"
        alias.symlink_to(self.h.parent.parent, target_is_directory=True)
        roots = json.dumps({"tower": str(alias / ".local/handoff")})
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": roots}):
            files = mat.flat_files()
            canonical = {**self.wtask, "repo": str(self.wt.resolve())}
            self.assertEqual([d["title"] for d in mat.for_task(canonical, files)], ["本线"])
            task = {**self.wtask, "repo": str(alias / ".claude/worktrees/topic")}
            self.assertEqual([d["title"] for d in mat.for_task(task, files)], ["本线"])

    def test_flat_files_uses_bounded_scan(self):
        with mock.patch.object(mat.docs, "safe_scan", return_value=None) as scan:
            self.assertEqual(mat.flat_files(), [])
            scan.assert_called_once_with("tower", self.h, wait=mat.SCAN_WAIT)
