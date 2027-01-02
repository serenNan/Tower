"""讲解页首页「今天」+「往期」：今天 0 点边界、旧页改动进今天、往期按日分组排序、扫描失败不挂页；前端首页/往期视图用 node 跑真 JS。"""
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

WT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WT))
sys.path.insert(0, str(WT / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_materials as mat  # noqa: E402
import tower_plugins.docs.mirror_docs_js as docs_js  # noqa: E402
import tower_plugins.docs.mirror_docs_view as view  # noqa: E402

NOW = datetime.datetime(2026, 12, 15, 15, 0).timestamp()
MID = datetime.datetime(2026, 12, 15, 0, 0).timestamp()


def at(y, mo, d, h=12, mi=0):
    return datetime.datetime(y, mo, d, h, mi).timestamp()


class TestRecent(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.root = self.d / "docs"  # 路径里不含 .local/handoff，不受 60 天筛选影响
        self.root.mkdir()
        p = mock.patch.dict(os.environ, {"TOWER_MIRROR_ROOTS": json.dumps({"tower": str(self.root)}),
                                         "TOWER_DOCS_SEEN": str(self.d / "seen.json"),
                                         "TOWER_TASKS_FILE": str(self.d / "tasks.json")})
        p.start()
        self.addCleanup(p.stop)
        mat._FLAT_CACHE.clear()
        view._REC.clear()
        self.addCleanup(mat._FLAT_CACHE.clear)
        self.addCleanup(view._REC.clear)

    def page(self, name, mt):
        f = self.root / name
        f.write_text(f"<h1>{name}</h1>", encoding="utf-8")
        os.utime(f, (mt, mt))
        return f

    def recent(self):
        mat._FLAT_CACHE.clear()
        view._REC.clear()
        return view._recent({}, NOW)

    def titles(self, ds):
        return [d["title"] for d in ds]

    def test_midnight_boundary(self):
        self.page("昨晚.html", MID - 60)  # 23:59 昨天
        self.page("零点.html", MID)
        self.page("刚过零点.html", MID + 60)
        today, days = self.recent()
        self.assertEqual(self.titles(today), ["刚过零点", "零点"])
        self.assertEqual([(g["day"], self.titles(g["docs"])) for g in days], [("2026-12-14", ["昨晚"])])

    def test_old_page_touched_today_moves_to_today(self):
        f = self.page("旧页.html", at(2026, 11, 1))
        _, days = self.recent()
        self.assertEqual([g["day"] for g in days], ["2026-11-01"])
        os.utime(f, (NOW - 3600, NOW - 3600))
        today, days = self.recent()
        self.assertEqual(self.titles(today), ["旧页"])
        self.assertEqual(days, [])  # 同一份只出现在一处

    def test_days_sorted_desc_and_within_group_desc(self):
        self.page("a.html", at(2026, 12, 14, 9))
        self.page("b.html", at(2026, 12, 14, 18))
        self.page("c.html", at(2026, 12, 10, 8))
        self.page("d.html", at(2025, 12, 31, 8))
        self.page("e.html", at(2026, 12, 14, 12))
        today, days = self.recent()
        self.assertEqual(today, [])
        self.assertEqual([g["day"] for g in days], ["2026-12-14", "2026-12-10", "2025-12-31"])
        self.assertEqual(self.titles(days[0]["docs"]), ["b", "e", "a"])

    def test_days_capped(self):
        for i in range(5):
            self.page(f"p{i}.html", at(2026, 12, 1, 1 + i))
        with mock.patch.object(view, "DAYS_CAP", 3):
            _, days = self.recent()
        self.assertEqual(sum(len(g["docs"]) for g in days), 3)

    def test_scan_error_keeps_zone_alive_and_logs(self):
        self.page("x.html", NOW - 60)
        with mock.patch.object(view.mat, "flat_files", side_effect=OSError("scan boom")), \
                mock.patch.object(view, "_log_fail") as lf:
            self.assertEqual(view._recent({}, NOW), ([], []))
            z = view.zone_data()
        lf.assert_called()
        self.assertEqual((z["today"], z["days"]), ([], []))
        self.assertIn("pinned", z)
        self.assertIn("cab", z)

    def test_empty_scan_keeps_zone_alive_without_log(self):
        with mock.patch.object(view.mat, "flat_files", return_value=mat.Catalog()), \
                mock.patch.object(view, "_log_fail") as lf:
            z = view.zone_data()
        lf.assert_not_called()
        self.assertEqual((z["today"], z["days"]), ([], []))

    def test_log_fail_writes_file_and_throttles(self):
        import tower_app.features.web.core.log_rotate as log_rotate
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        view._LOGGED["at"] = 0.0
        self.addCleanup(view._LOGGED.update, at=0.0)
        with mock.patch.object(log_rotate, "log_dir", return_value=d):
            for _ in range(3):
                try:
                    raise OSError("scan boom")
                except OSError as e:
                    view._log_fail(e)
        lines = (d / "docs-recent.log").read_text().splitlines()
        self.assertEqual(len(lines), 1)              # 60 秒内只记一条
        self.assertIn("error=OSError", lines[0])
        self.assertIn("scan boom", lines[0])

    def test_cache_within_ttl_skips_rescan_and_does_not_mutate(self):
        self.page("a.html", at(2026, 12, 14))
        mat._FLAT_CACHE.clear()
        with mock.patch.object(view.mat, "flat_files", wraps=mat.flat_files) as ff:
            first = view._recent({}, NOW)
            self.assertEqual(first[1][0]["docs"][0]["unread"], True)
            second = view._recent({"tower/a.html": {"mt": 9e12}}, NOW + 30)  # 换 seen 只影响拷贝，不污染缓存
            self.assertEqual(ff.call_count, 1)
        self.assertEqual(self.titles(second[1][0]["docs"]), ["a"])
        cached = next(iter(view._REC.values()))[1]
        self.assertNotIn("unread", cached[0])

    def test_cache_expires_after_ttl_and_across_midnight(self):
        self.page("a.html", at(2026, 12, 14))
        with mock.patch.object(view.mat, "flat_files", wraps=mat.flat_files) as ff, mock.patch.object(view.time, "monotonic") as mono:
            mono.return_value = 1000.0
            view._recent({}, NOW)
            mono.return_value = 1000.0 + view.REC_TTL + 1
            view._recent({}, NOW)
            self.assertEqual(ff.call_count, 2)  # 超时重扫
            mono.return_value = 1000.0 + view.REC_TTL + 2
            view._recent({}, NOW + 86400)  # 跨零点（次日）即使没超时也重扫
            self.assertEqual(ff.call_count, 3)

    def test_failed_scan_not_cached(self):
        self.page("a.html", at(2026, 12, 14))
        with mock.patch.object(view.mat, "flat_files", side_effect=OSError("boom")), mock.patch.object(view, "_log_fail"):
            self.assertEqual(view._recent({}, NOW), ([], []))
        self.assertEqual(view._REC, {})
        mat._FLAT_CACHE.clear()
        with mock.patch.object(view.mat, "flat_files", return_value=mat.Catalog()):
            self.assertEqual(view._recent({}, NOW), ([], []))
        self.assertEqual(view._REC, {})
        mat._FLAT_CACHE.clear()
        self.assertEqual(len(view._recent({}, NOW)[1]), 1)  # 恢复后立刻能扫到

    def test_data_passes_its_files_so_no_second_scan(self):
        self.page("a.html", at(2026, 12, 14))
        mat._FLAT_CACHE.clear()
        files = mat.flat_files()
        with mock.patch.object(view.mat, "flat_files", side_effect=AssertionError("不该再扫")):
            self.assertEqual(len(view._recent({}, NOW, files)[1]), 1)

    def test_zone_data_carries_today_and_days(self):
        self.page("很久以前.html", at(2020, 1, 2))
        self.page("刚改的.html", time.time() - 5)  # 跨午夜跑时 5 秒前可能是昨天，下面按日期判
        mat._FLAT_CACHE.clear()
        view._REC.clear()
        z = view.zone_data()
        self.assertEqual(z["days"][-1]["day"], "2020-01-02")
        self.assertEqual(sum(len(g["docs"]) for g in z["days"]) + len(z["today"]), 2)


NODE = shutil.which("node")


def run_js(data, expr):
    src = "var D=" + docs_js.JS.split("var D=", 1)[1].split("function sheet(", 1)[0]
    setup = ('var location={search:""},document={getElementById:function(){return{textContent:' + json.dumps(json.dumps(data, ensure_ascii=False))
             + '}}},matchMedia=function(){return{matches:false}};')
    r = subprocess.run(["node", "-e", setup + src + "console.log(JSON.stringify(" + expr + "))"], capture_output=True, text=True, timeout=20)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def doc(key, title, mt=1):
    return dict(key=key, url="/f/" + key, title=title, kind="", mt=mt, old=False, unread=False, source="", done=False, num="", desc="")


@unittest.skipUnless(NODE, "没装 node")
class TestFrontend(unittest.TestCase):
    def data(self, **kw):
        base = dict(now=NOW, annot_cli="", nrun=0, live=[], done=[], none=[], hist=dict(closed=[], plain=[]), arch=[], cab=[], pinned=[], today=[], days=[])
        base.update(kw)
        return base

    def test_home_has_today_section_between_pinned_and_daily_and_archive_button(self):
        d = self.data(today=[doc("tower/t.html", "今日方案", NOW)],
                      cab=[dict(col="daily", name="日报", n=1, bad=False, files=[doc("daily/1.html", "12.15 日报")])])
        h = run_js(d, "list()")
        self.assertIn('placeholder="筛选指定文件、今天或日报"', h)
        self.assertIn("今天<span>1 份</span>", h)
        self.assertIn("今日方案", h)
        self.assertLess(h.index("指定文件"), h.index("今天<span>"))
        self.assertLess(h.index("今天<span>"), h.index("日报<"))
        self.assertIn('data-a="days"', h)
        self.assertIn("往期 ›", h)

    def test_home_empty_today_and_filter(self):
        d = self.data(today=[doc("tower/t.html", "今日方案", NOW)])
        self.assertIn("今天还没有新的讲解页", run_js(self.data(), "list()"))
        out = run_js(d, '(function(){st.lq="今日";var a=list();st.lq="不存在";return{a:a,b:list()}})()')
        self.assertIn("今日方案", out["a"])
        self.assertIn("没有匹配的", out["b"])

    def test_days_view_groups_titles_and_search(self):
        d = self.data(days=[dict(day="2026-12-14", docs=[doc("tower/a.html", "甲"), doc("tower/b.html", "乙")]),
                            dict(day="2025-12-31", docs=[doc("tower/c.html", "丙")])])
        out = run_js(d, '(function(){st.v="days";var a=left();st.q="丙";return{a:a,b:hg(),pool:!!findDoc("tower/c.html")}})()')
        self.assertIn("往期", out["a"])
        self.assertIn("12-14 · 2 份", out["a"])  # 今年省略年份
        self.assertIn("2025-12-31 · 1 份", out["a"])  # 跨年写全
        self.assertIn("丙", out["b"])
        self.assertNotIn("甲", out["b"])
        self.assertTrue(out["pool"])

    def test_pools_include_today_and_old_pages_and_click_wiring(self):
        d = self.data(today=[doc("tower/t.html", "今日方案")], days=[dict(day="2026-12-14", docs=[doc("tower/a.html", "甲")])])
        self.assertEqual(run_js(d, '[!!findDoc("tower/t.html"),!!findDoc("tower/a.html")]'), [True, True])
        self.assertIn('a==="days"', docs_js.JS)
        self.assertIn('st.v==="days"?days()', docs_js.JS)

    def test_missing_today_days_fields_do_not_break(self):
        d = self.data()
        del d["today"], d["days"]
        self.assertIn("今天还没有新的讲解页", run_js(d, "list()"))
        self.assertIn("还没有往期", run_js(d, '(function(){st.v="days";return left()})()'))


if __name__ == "__main__":
    unittest.main()
