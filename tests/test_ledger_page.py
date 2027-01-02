"""台账页 /ledger：真实台账数据渲染、空态诚实、坏台账不抛栈、列页面不触发 sync。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_plugins.hub.web_ledger.mirror_ledger_data as data
import tower_plugins.hub.web_ledger.mirror_ledger_page as page

LEDGER = {"next_id": 6, "id_schema_version": 2, "tasks": [
    {"id": 3, "title": "在跑的线", "state": "running", "brief": "做台账页", "problem": "", "pane": "w3J:pT3",
     "created": "2026-11-15T10:00", "updated": "2026-11-15T11:00", "hub": "work", "space": "w3J",
     "opened_by": "issue-desk", "requested_by": "customer"},
    {"id": 1, "title": "已关的线", "state": "closed", "brief": "", "problem": "", "pane": "w3J:pX1",
     "created": "2026-11-14T10:00", "updated": "2026-11-14T12:00", "hub": "work", "space": "w3J"},
    {"id": "B", "title": "字母号线", "state": "awaiting", "brief": "", "problem": "有单据问题", "pane": "",
     "created": "2026-11-15T09:00", "updated": "2026-11-15T09:30", "hub": "personal", "space": "w3J"},
]}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "tasks.json")
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(LEDGER, f, ensure_ascii=False)
        p = mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": self.path, "TOWER_PREVIEW": "1"})
        p.start()
        self.addCleanup(p.stop)


class TestData(Base):
    def test_reads_ledger_rows_in_order(self):
        rows = data.rows()
        self.assertEqual([r["id"] for r in rows], [3, "B", 1])  # 未关闭在前，数字号先于字母号，已关闭最后

    def test_idea_hub_shows_as_personal_hub(self):
        """旧登记值 idea-hub 显示为「个人总管」；直接存旧中文名也归到现行名。"""
        self.assertEqual(data.source_label("idea-hub"), "个人总管")
        self.assertEqual(data.source_label("想法总管"), "个人总管")

    def test_open_source_labels(self):
        """未登记显示未登记；两值相同不重复；客户提出但问题台开线写明两方。"""
        self.assertEqual(data.open_source({}), "")
        self.assertEqual(data.open_source({"opened_by": "问题台", "requested_by": ""}), "问题台")
        self.assertEqual(data.open_source({"opened_by": "问题台", "requested_by": "问题台"}), "问题台")
        self.assertEqual(data.open_source({"opened_by": "问题台", "requested_by": "客户"}), "客户提出 · 问题台开线")
        # 只有提出方、开线方缺失：不许补猜开线方
        self.assertEqual(data.open_source({"requested_by": "客户"}), "客户提出 · 开线方未登记")
        self.assertEqual(data.open_source({"requested_by": "工作总管"}), "工作总管提出")
        self.assertEqual(data.source_label("bogus"), "")  # 不认识的值不猜
        self.assertEqual(data.source_label(None), "")

    def test_rows_carry_open_source(self):
        by_id = {r["id"]: r for r in data.rows()}
        self.assertEqual(by_id[3]["opened_by"], "问题台")
        self.assertEqual(by_id[3]["requested_by"], "客户")
        self.assertEqual(by_id["B"]["opened_by"], "")  # 老记录没登记

    def test_unfilled_description_is_empty(self):
        by_id = {r["id"]: r for r in data.rows()}
        self.assertEqual(by_id[3]["note"], "做台账页")
        self.assertEqual(by_id["B"]["note"], "有单据问题")
        self.assertEqual(by_id[1]["note"], "")

    def test_bad_ledger_returns_error_not_raise(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        got = data.load()
        self.assertFalse(got["ok"])
        self.assertTrue(got["error"])

    def test_missing_ledger_returns_error_not_raise(self):
        os.remove(self.path)
        self.assertFalse(data.load()["ok"])

    def test_page_render_does_not_call_sync(self):
        import tower_app.tasks as tasks
        with mock.patch.object(tasks, "sync", side_effect=AssertionError("列页面不许 sync")) as sync:
            html, ctype = page.get("/ledger", "tok")
        self.assertFalse(sync.called)
        self.assertIn("text/html", ctype)


class TestPage(Base):
    def test_rows_carry_title_note_state_and_session_link(self):
        html, _ = page.get("/ledger", "tok")
        self.assertIn("在跑的线", html)
        self.assertIn("做台账页", html)
        self.assertIn("/s/w3J%3ApT3", html)
        self.assertIn("#3", html)

    def test_page_shows_open_source_once(self):
        html, _ = page.get("/ledger", "tok")
        self.assertIn("客户提出 · 问题台开线", html)   # opened_by/requested_by 两方不同
        self.assertIn("开线来源：未登记", html)         # 老记录没有登记，不猜

    def test_readonly_id_and_no_new_task_button(self):
        html, _ = page.get("/ledger", "tok")
        self.assertNotIn("新建任务", html)
        self.assertIn('data-row-id="3"', html)      # 编号只读，标题纯展示（改名入口已下线）
        self.assertNotIn("data-title-id", html)

    def test_note_prefers_problem_over_brief(self):
        """任务说明读 problem（做什么/完成标准/范围）；旧记录没填 problem 才回落到 brief。"""
        rows = {str(r["id"]): r for r in data.rows()}
        self.assertEqual(rows["B"]["note"], "有单据问题")
        self.assertEqual(rows["3"]["note"], "做台账页")

    def test_empty_note_placeholder(self):
        html, _ = page.get("/ledger?view=closed", "tok")
        self.assertIn("未填", html)

    def test_broken_ledger_shows_error(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("nope")
        html, _ = page.get("/ledger", "tok")
        self.assertIn("台账读不到", html)

    def test_feed_returns_json_fragment(self):
        body, ctype = page.get("/ledger/m", "tok")
        self.assertIn("application/json", ctype)
        self.assertIn("在跑的线", json.loads(body)["html"])

    def test_page_uses_nav_and_theme(self):
        import tower_app.features.web.core.mirror_nav as nav
        html, _ = page.get("/ledger", "tok")
        self.assertIn('<nav class="tn', html)
        self.assertIn(nav.visible_tabs()[0][1], html)


if __name__ == "__main__":
    unittest.main()


class TestLineCostColumns(Base):
    """台账页每条在线的线显示「启动」「消费」两项；缓存没有就整项省略。"""

    def write_cache(self, age_h, cost=71.2):
        now = __import__("time").time()
        key = "3@2026-11-15T10:00"
        j = {"at": now - 60, "lines": {key: {"sids": {"s": "claude"}, "seen": now - 30, "cost": cost,
                                              "by_agent": {"claude": cost}, "start": now - age_h * 3600, "name": "#3"}}}
        p = os.path.join(self.dir.name, "lc.json")
        with open(p, "w") as f:
            json.dump(j, f)
        m = mock.patch.dict(os.environ, {"TOWER_LINE_COST": p, "TOWER_LOG_DIR": self.dir.name})
        m.start()
        self.addCleanup(m.stop)

    def test_shows_age_and_cost_with_level(self):
        self.write_cache(30)
        out = page.body()
        self.assertIn("启动 30h", out)
        self.assertIn("消费 ≈$71", out)
        self.assertIn('class="lg-lc w1"', out)  # ≥24h 琥珀

    def test_over_48h_red_and_no_cache_omits(self):
        self.write_cache(50)
        self.assertIn('class="lg-lc w2"', page.body())
        m = mock.patch.dict(os.environ, {"TOWER_LINE_COST": os.path.join(self.dir.name, "none.json")})
        m.start()
        self.addCleanup(m.stop)
        self.assertNotIn("lg-lc", page.body())

    def test_closed_rows_have_no_cost(self):
        self.write_cache(30)
        self.assertNotIn("lg-lc", page.body(view="closed"))

    def test_css_has_colors(self):
        self.assertIn(".lg-lc.w1{color:var(--wait)}", page.CSS)
        self.assertIn(".lg-lc.w2{color:var(--old)}", page.CSS)
