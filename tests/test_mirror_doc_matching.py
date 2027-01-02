"""同号讲解页按创建时间筛选，列表、面板和最新链接保持一致。"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.mirror_docs_index as dix
import tower_plugins.docs.mirror_docs_view as view
import tower_app.features.web.chat.mirror_materials as mat
import tower_app.features.web.chat.mirror_panel as panel
import tower_app.features.web.home.stage_bar as stage_bar


class TestDocMatching(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.handoff = self.repo / ".local/handoff"
        self.handoff.mkdir(parents=True)
        self.born = time.mktime(time.strptime("2026-10-22T12:00", "%Y-%m-%dT%H:%M"))
        self.task = dict(id=5, pane="w1:p5", repo=str(self.repo), created="2026-10-22T12:00", state="running")
        tasks = self.tasks = self.repo / "tasks.json"
        tasks.write_text(json.dumps({"tasks": [dict(self.task, state="closed", created="2026-10-20T12:00"), self.task]}))
        env = {"TOWER_TASKS_FILE": str(tasks), "TOWER_DOCS_SEEN": str(self.repo / "seen.json"),
               "TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.handoff)})}
        patch = mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        dix._cache.clear()
        self.enterContext(mock.patch.object(stage_bar, "DOC_DAYS", 36500))  # 用例写死日期，别随真实时间过期
        import tower_plugins.docs.mirror_doc_authors as _authors
        self.enterContext(mock.patch.object(_authors, "pane_for", return_value=None))

    def page(self, name, offset):
        p = self.handoff / name
        p.write_text("<h1>测试</h1>")
        os.utime(p, (self.born + offset,) * 2)
        return str(p)

    def test_creation_grace_and_shared_consumers(self):
        self.page("#5 旧任务.html", -3600)
        self.page("#5 容差外.html", -181)
        edge = self.page("#5 容差边界.html", -180)
        grace = self.page("#5 开线前方案.html", -60)
        self.page("#50 其他编号.html", 60)
        self.page("#5无空格.html", 60)
        task = dix.by_pane()["w1:p5"]
        expected = {edge, grace}
        ds = mat.for_pane("#5 测试", task)
        self.assertEqual([d["title"] for d in ds], ["开线前方案", "容差边界"])
        self.assertEqual(set(stage_bar.doc_paths(task)), expected)
        self.assertEqual(stage_bar.doc(task), grace)
        self.assertEqual(dix.doc_url(task), ds[0]["url"])
        self.assertEqual([d["key"] for d in view._line(
            dict(id="w1:p5", name="#5 测试", tier=2, state="idle", resident=False, company="", wait=0, mine=[], aw=""),
            task, mat.flat_files(), {})["docs"]], [d["key"] for d in ds])
        rendered = panel.render(dict(name="#5 测试"), task)[0]
        self.assertIn("开线前方案", rendered)
        self.assertNotIn("旧任务", rendered)
        self.assertNotIn("容差外", rendered)

    def test_legacy_created_and_worktree(self):
        old = self.page("#5 历史页.html", -86400)
        for created in (None, "", "bad timestamp"):
            with self.subTest(created=created):
                task = dict(self.task, created=created, repo=str(self.repo / ".claude/worktrees/test"))
                self.assertEqual(stage_bar.doc_paths(task), [old])
                self.assertEqual([d["title"] for d in mat.for_task(task)], ["历史页"])
        self.assertEqual(stage_bar.doc_paths(dict(self.task, repo="")), [])
        self.assertEqual(stage_bar.doc_paths(dict(self.task, id=None)), [])

    def real_tasks(self):
        rows = [
            ("公邮自动收马士基确认件", "10-13T10:36", "10-13T17:20", "closed"),
            ("洪方壬方 MSC 截单接入", "10-13T16:46", "10-20T20:29", "running"),
            ("公邮自动收马士基确认件", "10-13T17:33", "10-13T22:36", "closed"),
            ("10.13 日报", "10-13T22:50", "10-14T18:01", "closed"),
            ("270000002 重打误报单证监控离线", "10-15T09:17", "10-15T18:22", "closed"),
            ("飞书告警加工单链接", "10-16T09:53", "10-16T11:44", "closed"),
            ("地方 MSK 官网截单规则摸底", "10-16T11:48", "10-16T16:39", "closed"),
            ("270000007 #235CITY 被折行断开", "10-17T00:53", "10-17T11:47", "closed"),
            ("己方东胜平台 HAR 核对", "10-17T12:36", "10-20T12:02", "closed"),
        ]
        tasks = [dict(self.task, title=title, created="2026-" + born, updated="2026-" + end,
                      state=state, pane=f"w1:p{i}") for i, (title, born, end, state) in enumerate(rows)]
        self.task = tasks[1]
        self.tasks.write_text(json.dumps({"tasks": tasks}))
        return tasks

    def dated_page(self, name, date, body=""):
        p = self.page("#5 " + name + ".html", 0)
        Path(p).write_text(body or f"<title>#5 {name}</title>")
        mt = time.mktime(time.strptime("2026-" + date, "%Y-%m-%dT%H:%M:%S"))
        os.utime(p, (mt,) * 2)
        return p

    def test_real_reused_number_assigns_each_page_to_its_task(self):
        tasks = self.real_tasks()
        keep = self.dated_page("177ABCDEF00001V 洪方壬方 MSC 截单接入 · 收发通写入方案", "10-20T16:34:15")
        pages = [
            ("公邮怎么认确认件", "10-13T19:44:15", 2),
            ("270000002 重打误报单证监控离线", "10-15T11:29:31", 4),
            ("飞书告警加工单链接", "10-16T10:17:18", 5),
            ("地方 MSK 官网截单规则摸底", "10-16T14:27:28", 6),
            ("270000007 #235CITY 被折行断开", "10-17T11:42:50", 7),
            ("己方东胜平台 HAR 核对", "10-17T12:53:47", 8),
            ("己方东胜平台 HAR 核对 · 补录 HAR 分析", "10-19T11:32:14", 8),
            ("己方东胜平台 HAR 核对 · 样本对照", "10-19T18:15:10", 8),
            ("己方东胜平台 HAR 核对 · 问卷", "10-19T18:21:25", 8),
            ("己方东胜平台 HAR 核对 · 接入方案", "10-19T18:21:32", 8),
            ("己方东胜平台 HAR 核对 · 录入目标选择方案", "10-19T20:10:34", 8),
        ]
        owners = [(self.dated_page(name, date), tasks[index]) for name, date, index in pages]
        self.assertEqual(stage_bar.doc_paths(self.task), [keep])
        for path, owner in owners:
            self.assertIn(path, stage_bar.doc_paths(owner))
        ds = mat.for_pane("#5 洪方壬方 MSC 截单接入", self.task)
        self.assertEqual([d["title"] for d in ds], ["收发通写入方案"])
        self.assertEqual(dix.doc_url(self.task), ds[0]["url"])
        self.assertNotIn("己方", panel.render(dict(name="#5 洪方壬方 MSC 截单接入"), self.task)[0])

    def test_title_and_order_number_beat_later_candidate(self):
        tasks = self.real_tasks()
        title = self.dated_page("洪方壬方 MSC 截单接入 · 方案", "10-19T20:00:00")
        order = self.dated_page("270000007 方案", "10-17T11:45:00")
        keyword = self.dated_page("核查", "10-19T20:00:00", "<title>洪方壬方 · 说明</title>")
        later = dict(tasks[7], title="后来的一条线", created="2026-10-17T11:43", state="running")
        self.tasks.write_text(json.dumps({"tasks": tasks + [later]}))
        self.assertEqual(set(stage_bar.doc_paths(self.task)), {title, keyword})
        self.assertIn(order, stage_bar.doc_paths(tasks[7]))

    def test_closed_end_grace_and_ledger_changes(self):
        tasks = self.real_tasks()
        edge = self.dated_page("无归属提示甲", "10-16T11:47:00")
        outside = self.dated_page("无归属提示乙", "10-16T11:47:01")
        self.assertEqual(stage_bar.doc_paths(tasks[5]), [edge])
        self.assertIn(outside, stage_bar.doc_paths(self.task))
        next_line = dict(self.task, title="后来任务", created="2026-10-16T11:46", state="running")
        self.tasks.write_text(json.dumps({"tasks": tasks + [next_line]}))
        self.assertNotIn(outside, stage_bar.doc_paths(self.task))
        self.assertIn(outside, stage_bar.doc_paths(next_line))

    def test_company_keyword_beats_shared_generic_words(self):
        self.real_tasks()
        page = self.dated_page("洪方壬方 官网截单方案", "10-16T14:00:00")
        self.assertEqual(stage_bar.doc_paths(self.task), [page])

    def test_html_title_cache_follows_file_changes(self):
        tasks = self.real_tasks()
        page = self.dated_page("方案", "10-19T20:00:00", "<title>洪方壬方 方案</title>")
        self.assertEqual(stage_bar.doc_paths(self.task), [page])
        mt = os.path.getmtime(page)
        Path(page).write_text("<title>己方东胜平台 HAR 核对</title>")
        os.utime(page, (mt + 1,) * 2)
        self.assertEqual(stage_bar.doc_paths(self.task), [])
        self.assertEqual(stage_bar.doc_paths(tasks[8]), [page])

    def test_other_repo_and_dynamic_tasks_path(self):
        tasks = self.real_tasks()
        page = self.dated_page("无归属提示", "10-16T14:00:00")
        self.assertNotIn(page, stage_bar.doc_paths(self.task))
        other = dict(tasks[6], repo=str(self.repo / "other"))
        alternate = self.repo / "alternate.json"
        alternate.write_text(json.dumps({"tasks": [self.task, other]}))
        with mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": str(alternate)}):
            self.assertEqual(stage_bar.doc_paths(self.task), [page])

    def worktree(self):
        folder = self.repo / ".claude/worktrees/own/.local/handoff"
        folder.mkdir(parents=True)
        return folder

    def test_worktree_source_and_ownership_use_cached_catalog(self):
        tasks = self.real_tasks()
        folder = self.worktree()
        main = self.dated_page("洪方壬方 MSC · 主仓库方案", "10-19T20:00:00")
        keep = self.dated_page("洪方壬方 MSC · 本线方案", "10-19T19:00:00")
        wrong = self.dated_page("己方东胜平台 HAR 核对 · 方案", "10-19T20:00:00")
        keep = str(Path(keep).rename(folder / Path(keep).name))
        Path(wrong).rename(folder / Path(wrong).name)
        task = mat.context_task(self.task, str(folder.parent.parent))
        files = mat.flat_files()
        with mock.patch.object(mat.docs, "safe_scan", side_effect=AssertionError("不得重新扫描")), \
                mock.patch.object(stage_bar.os, "listdir", side_effect=AssertionError("不得绕过快照")), \
                mock.patch.object(mat, "info", side_effect=AssertionError("不得重取元数据")):
            ds = mat.for_task(task, files)
            self.assertEqual([d["rel"] for d in ds], ["@worktree/own/" + Path(keep).name])
            self.assertEqual(dix.doc_url(task, files=files), ds[0]["url"])
            self.assertIs(mat.flat_files(), files)
        self.assertEqual(stage_bar.doc_paths(task), [keep])
        self.assertNotEqual(mat.info(main)["url"], ds[0]["url"])

    def test_foreign_worktree_page_does_not_block_main_fallback(self):
        self.real_tasks()
        folder = self.worktree()
        keep = self.dated_page("洪方壬方 MSC · 主仓库方案", "10-19T20:00:00")
        wrong = self.dated_page("己方东胜平台 HAR 核对 · 方案", "10-19T20:00:00")
        Path(wrong).rename(folder / Path(wrong).name)
        task = mat.context_task(self.task, str(folder.parent.parent))
        self.assertEqual(stage_bar.doc_paths(task), [keep])
        self.assertEqual([d["url"] for d in mat.for_task(task)], [mat.info(keep)["url"]])

    def test_timeout_snapshot_keeps_title_without_request_thread_reads(self):
        self.real_tasks()
        path = self.dated_page("方案", "10-19T20:00:00", "<title>洪方壬方 MSC</title>")
        with mock.patch.object(mat.time, "monotonic", return_value=100) as clock:
            files = mat.flat_files()
            Path(path).write_text("<title>己方东胜平台 HAR 核对</title>")
            stage_bar._TITLES.clear()
            clock.return_value += mat.CACHE_TTL + 0.1
            with mock.patch.object(mat, "_collect", return_value=None), \
                    mock.patch("builtins.open", side_effect=AssertionError("不得在请求线程读标题")):
                fallback = mat.flat_files()
                self.assertEqual([d["rel"] for d in mat.for_task(self.task, fallback)], [Path(path).name])
                self.assertEqual(fallback.metadata[str(Path(path).resolve())], files.metadata[str(Path(path).resolve())])

    def test_ownership_follows_expired_catalog_title_metadata(self):
        self.real_tasks()
        path = self.dated_page("方案", "10-19T20:00:00", "<title>洪方壬方 MSC</title>")
        with mock.patch.object(mat.time, "monotonic", return_value=100) as clock:
            self.assertEqual(len(mat.for_task(self.task)), 1)
            mt = os.path.getmtime(path)
            Path(path).write_text("<title>己方东胜平台 HAR 核对</title>")
            os.utime(path, (mt + 1,) * 2)
            clock.return_value += mat.CACHE_TTL + 0.1
            self.assertEqual(mat.for_task(self.task), [])


if __name__ == "__main__":
    unittest.main()
