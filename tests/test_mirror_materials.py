"""mirror_materials / mirror_docs_view 单测：一条线的讲解页怎么找、类型标签、子题标题、pane 名兜底、读过状态、目录数据。"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.docs.mirror_docs_view as dv  # noqa: E402
import tower_app.features.web.chat.mirror_materials as mat  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.h = self.d / "repo" / ".local" / "handoff"
        self.h.mkdir(parents=True)
        (self.d / "kehu").mkdir()
        env = {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.h), "kehu": str(self.d / "kehu")}),
               "TOWER_DOCS_SEEN": str(self.d / "seen.json"), "TOWER_TASKS_FILE": str(self.d / "tasks.json"),
               "TOWER_BOARD_STATUS_DIR": str(self.d / "nostatus")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.task = {"id": 7, "repo": str(self.d / "repo"), "created": time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - 3600))}

    def page(self, name, age=60, where=None, body="x"):
        f = (where or self.h) / name
        f.write_text(body)
        os.utime(f, (time.time() - age, time.time() - age))
        return f


class TestMaterials(Base):
    def test_kind_and_title(self):
        self.assertEqual(mat.kind("#14 货描 修改方案②.html"), "修改方案")  # 「修改方案」先于「方案」
        self.assertEqual(mat.kind("#7 确认稿.html"), "确认稿")
        self.assertEqual(mat.kind("#7 方案D.html"), "方案")
        self.assertEqual(mat.kind("#7 随便.html"), "")
        self.assertEqual(mat.title("#7 NGP 备注 · 修改方案.html"), "修改方案")  # 优先显示「 · 」后的子题
        self.assertEqual(mat.title("#7 无子题的页.html"), "无子题的页")
        self.assertEqual(mat.title("#7 a · b · 子题.html"), "子题")

    def test_for_task_rules(self):
        self.page("#7 新 · 方案.html", 60)
        self.page("#7 旧方案.html", 600)
        self.page("#70 别的线.html", 60)
        self.page("#7线.html", 60)
        self.page("#7 编号复用前.html", 7200)  # 早于 created
        ds = mat.for_pane("#7 x", self.task)
        self.assertEqual([d["title"] for d in ds], ["方案", "旧方案"])  # 最新在前
        self.assertEqual(ds[0]["url"], "/f/tower/%237%20%E6%96%B0%20%C2%B7%20%E6%96%B9%E6%A1%88.html")
        self.assertTrue(all(d["unread"] for d in ds))

    def test_handoff_snapshot_follows_new_deleted_and_modified_pages(self):
        clock = self.enterContext(mock.patch.object(mat.time, "monotonic", return_value=100))
        self.page("#7 甲.html", 60)
        self.assertEqual([d["title"] for d in mat.for_task(self.task)], ["甲"])
        f = self.page("#7 乙.html", 30)
        clock.return_value += 3.1  # 快照 TTL 后才重新读取文件及元数据。
        self.assertEqual(sorted(d["title"] for d in mat.for_task(self.task)), ["乙", "甲"])
        os.utime(f, (time.time() - 7200, time.time() - 7200))
        clock.return_value += 3.1
        self.assertEqual([d["title"] for d in mat.for_task(self.task)], ["甲"])
        f.unlink()
        clock.return_value += 3.1
        self.assertEqual([d["title"] for d in mat.for_task(self.task)], ["甲"])
        self.assertEqual(mat.for_task({**self.task, "repo": str(self.d / "nope")}), [])

    def test_pane_name_fallback_without_task(self):
        self.page("#8 iPad 看板 讲解页目录方案C2.html")
        self.page("#9 别的会话.html")
        self.page("看板总结.html")
        for name in ("ipad 看板", "iPad 看板", "IPAD 看板"):  # 大小写不敏感，去掉 #N 前缀后以 pane 名开头
            self.assertEqual([d["title"] for d in mat.for_pane(name, None)], ["iPad 看板 讲解页目录方案C2".rsplit(" · ", 1)[-1]], name)
        self.assertEqual(mat.for_pane("#8 iPad 看板", None), [])  # 名字带 #N 且台账没有：不兜底
        self.assertEqual(mat.for_pane("看", None), [])  # 太短不匹配
        self.assertEqual([d["title"] for d in mat.for_pane("看板", None)], ["看板总结"])

    def test_seen_flips_unread(self):
        clock = self.enterContext(mock.patch.object(mat.time, "monotonic", return_value=100))
        f = self.page("#7 方案.html", 60)
        self.assertTrue(mat.for_pane("#7 x", self.task)[0]["unread"])
        import tower_plugins.docs.mirror_seen as mirror_seen
        mirror_seen.mark("tower/#7 方案.html", time.time())
        self.assertFalse(mat.for_pane("#7 x", self.task)[0]["unread"])
        os.utime(f, (time.time() + 10, time.time() + 10))  # 读过之后又改了
        clock.return_value += 3.1
        self.assertTrue(mat.for_pane("#7 x", self.task)[0]["unread"])

    def test_outside_roots_skipped(self):
        self.page("#7 方案.html")
        with mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": "/nonexistent"})}):
            self.assertEqual(mat.for_task(self.task), [])

    def test_company_and_worktree(self):
        self.assertIsNone(mat.company({"id": 1}))
        self.assertIsNone(mat.worktree({"repo": "/a/b"}))
        wt = self.d / "repo" / ".claude" / "worktrees" / "feat-x"
        (wt).mkdir(parents=True)
        gd = self.d / "gitdir"
        gd.mkdir()
        (gd / "HEAD").write_text("ref: refs/heads/worktree-feat-x\n")
        (wt / ".git").write_text(f"gitdir: {gd}\n")
        self.assertEqual(mat.worktree({"repo": str(wt)}), {"path": str(wt), "branch": "worktree-feat-x"})
        self.assertEqual(mat.branch("/不是/worktree"), "")

    def test_reader_url(self):
        self.assertEqual(mat.reader_url("w1:p2", "/s/w1%3Ap2"), "/docs/r?pane=w1%3Ap2&from=%2Fs%2Fw1%253Ap2")

    def test_empty_repo_falls_back_to_pane_cwd(self):
        self.page("#7 空repo兜底.html", 60)
        task_no_repo = {**self.task, "repo": ""}
        self.assertEqual(mat.for_pane("#7 x", task_no_repo, cwd=None), [])
        ds = mat.for_pane("#7 x", task_no_repo, cwd=str(self.d / "repo"))
        self.assertEqual([d["title"] for d in ds], ["空repo兜底"])
        # 已有 repo 时不被普通主仓 cwd 覆盖
        self.assertEqual(mat.context_task(self.task, "/other/cwd")["repo"], str(self.d / "repo"))


class TestDocsView(Base):
    def test_replaced_by_old_marker(self):
        ds = dv._mark_replaced([{"title": "货描 方案", "old": False}, {"title": "货描 方案（旧版）", "old": True}, {"title": "另一份", "old": False}])
        self.assertEqual([d["rep"] for d in ds], ["货描 方案（旧版）", "", ""])

    def test_desc_meta_then_h1(self):
        self.page("#7 a.html", body='<meta name="description" content="只改一行措辞"><h1>标题</h1>')
        self.page("#7 b.html", body="<h1>只有 <b>标题</b></h1>")
        self.assertEqual(dv.desc("tower", "#7 a.html"), "只改一行措辞")
        self.assertEqual(dv.desc("tower", "#7 b.html"), "只有 标题")
        self.assertEqual(dv.desc("tower", "../x.html"), "")

    def test_done_marker_moves_page_out_of_live_list(self):
        done = self.page("#25 已交付.html", body="<title>已交付</title><!-- status: done -->")
        live = self.page("#25 还在做.html", body="<title>还在做</title>")
        self.assertTrue(mat.info(str(done))["done"])
        self.assertFalse(mat.info(str(live))["done"])

    def test_data_sections(self):
        self.page("#7 方案.html")
        self.page("#9 已关闭的线.html", 5000)
        self.page("没编号的页.html", 100)
        self.page("问卷.html", where=self.d / "kehu")
        (self.h / "归档").mkdir()
        self.page("会话看板 · 旧方案.html", 50, where=self.h / "归档")
        panes = {"result": {"panes": [
            {"pane_id": "w1:p1", "workspace_id": "w1", "label": "#7 x", "agent_status": "idle", "agent_session": {"value": "s1"}, "agent": "claude"},
            {"pane_id": "w1:p2", "workspace_id": "w1", "label": "#9 没页的线", "agent_status": "idle", "agent_session": {"value": "s2"}, "agent": "claude"}]}}
        spaces = {"result": {"workspaces": [{"workspace_id": "w1", "label": "一", "number": 1}]}}
        (self.d / "tasks.json").write_text(json.dumps({"tasks": [{**self.task, "pane": "w1:p1", "awaiting": "用户批方案"}]}))
        with mock.patch.object(dv.sess.pb, "_herdr", lambda *a: json.dumps(panes if a[0] == "pane" else spaces)), \
                mock.patch.object(dv.sess, "transcript_path", lambda p: None), mock.patch.object(dv, "transcript_path", lambda p: None):
            d = dv.data()
        self.assertEqual([s["name"] for s in d["live"]], ["#7 x"])  # 有讲解页的会话按编号列
        self.assertEqual(d["none"], ["#9 没页的线"])
        self.assertEqual([x["title"] for x in d["hist"]["closed"]], ["已关闭的线"])
        self.assertEqual([x["title"] for x in d["hist"]["plain"]], ["没编号的页"])
        self.assertEqual([(c["col"], c["n"]) for c in d["cab"]], [("kehu", 1)])  # 没配置的栏目不出
        self.assertEqual([(x["title"], x["key"]) for x in d["arch"]], [("旧方案", "tower/归档/会话看板 · 旧方案.html")])  # 归档单列，不进历史和各线
        self.assertNotIn("旧方案", json.dumps(d["hist"], ensure_ascii=False))

    def test_page_embeds_json_safely(self):
        self.page("#7 <b>&x.html")
        body, ctype = dv.get("/docs", "TOK")
        self.assertNotIn("<b>", body.split('id="dd">', 1)[1].split("</script>", 1)[0])  # 数据块里的 < 都转成 \\u003c，不会提前闭合 script
        self.assertIn('data-csrf="TOK"', body)
        self.assertEqual(dv.get("/docs/m", "TOK")[1], "application/json")


if __name__ == "__main__":
    unittest.main()
