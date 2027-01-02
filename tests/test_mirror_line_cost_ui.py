"""mirror_line_cost_ui 单测：左栏行 / 会话页的「启动时长 · 金额」文字、24h/48h 分档、未计价小注、挂字段。"""
import os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_line_cost as lc  # noqa: E402
import tower_plugins.quota.mirror_line_cost_ui as ui  # noqa: E402

NOW = 1795200000.0
H = 3600


def data(age=21 * H, cost=34.4, unpriced=(), by=None, line_age=30 * H, at=NOW - 300):
    return {"age": age, "line_age": line_age, "cost": cost, "by_agent": by or {"claude": 34.4},
            "unpriced": list(unpriced), "at": at, "start": NOW - age if age is not None else None}


class Fmt(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(ui.fmt(data(age=3 * H), NOW)[1], 0)
        self.assertEqual(ui.fmt(data(age=24 * H), NOW)[1], 1)
        self.assertEqual(ui.fmt(data(age=47 * H + 3599), NOW)[1], 1)
        self.assertEqual(ui.fmt(data(age=48 * H), NOW)[1], 2)

    def test_text(self):
        self.assertEqual(ui.fmt(data(), NOW)[0], "21h · ≈$34")
        self.assertEqual(ui.fmt(data(age=35 * 60, cost=3.46), NOW)[0], "35m · ≈$3.5")
        self.assertEqual(ui.fmt(data(age=None), NOW)[0], "— · ≈$34")

    def test_unpriced_note(self):
        self.assertEqual(ui.fmt(data(cost=0.0, by={}, unpriced=["pi"]), NOW)[0], "21h · 未计价")
        self.assertEqual(ui.fmt(data(unpriced=["pi"]), NOW)[0], "21h · ≈$34 +未计价")
        self.assertEqual(ui.fmt(data(cost=None, by={}, unpriced=["pi"]), NOW)[0], "21h · 未计价")

    def test_cost_missing_shows_dash(self):
        self.assertEqual(ui.fmt(data(cost=None, by={}), NOW)[0], "21h · ≈$—")

    def test_tooltip_has_details(self):
        t = ui.fmt(data(by={"claude": 20.0, "codex": 14.4}, unpriced=["pi"]), NOW)[2]
        for s in ("本会话启动", "整线开线", "估算，非订阅实扣", "claude $20", "codex $14.4", "未计价：pi", "5 分钟前"):
            self.assertIn(s, t)

    def test_css_position_and_colors(self):
        self.assertIn(".lc.w1{color:var(--wait)}", ui.CSS)
        self.assertIn(".lc.w2{color:var(--old)}", ui.CSS)
        self.assertNotIn("row-bottom", ui.CSS)  # 左栏行内小字已撤，样式只留台账页用

    def test_html_escapes_and_empty(self):
        self.assertEqual(ui.span({}, NOW), "")
        h = ui.span({"line_cost": data(age=25 * H)}, NOW)
        self.assertIn('class="lc w1"', h)
        self.assertIn("25h", h)


class Annotate(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        p = mock.patch.dict(os.environ, {"TOWER_LINE_COST": str(Path(t.name) / "x.json"), "TOWER_LOG_DIR": t.name})
        p.start()
        self.addCleanup(p.stop)
        lc.reset()
        self.addCleanup(lc.reset)

    def groups(self):
        ident = ["5", "2026-11-19T11:52"]
        lead = dict(id="w1:p1", sid="sid-lead", agent="claude", line_root="w1:p1", line_ident=ident)
        ex = dict(id="w1:p2", sid="sid-ex", agent="pi", line_root="w1:p1", line_ident=ident)
        hub = dict(id="w1:p9", sid="sid-hub", agent="claude", line_root="w1:p9", line_ident=["", ""])
        return [("w1", [lead, ex, hub])]

    def test_attach_register_and_start(self):
        g = self.groups()
        with mock.patch.object(lc, "start_of", return_value=NOW - 5 * H):
            ui.annotate(g, NOW)
        lead, ex, hub = g[0][1]
        self.assertEqual(lead["line_cost"]["age"], 5 * H)
        self.assertEqual(ex["line_cost"], lead["line_cost"])  # 执行者同享整线数据
        self.assertNotIn("line_cost", hub)  # 常驻台不是台账线
        self.assertEqual(set(lc._lines["5@2026-11-19T11:52"]["sids"]), {"sid-lead", "sid-ex"})
        self.assertEqual(lc._lines["5@2026-11-19T11:52"]["sids"]["sid-ex"], "pi")
        self.assertAlmostEqual(lead["line_cost"]["line_age"], NOW - time.mktime(time.strptime("2026-11-19T11:52", "%Y-%m-%dT%H:%M")), 1)

    def test_no_start_gives_none_age(self):
        g = self.groups()
        with mock.patch.object(lc, "start_of", return_value=None):
            ui.annotate(g, NOW)
        self.assertIsNone(g[0][1][0]["line_cost"]["age"])

    def test_new_generation_resets_age_keeps_cost_sids(self):
        g = self.groups()
        with mock.patch.object(lc, "start_of", return_value=NOW - 30 * H):
            ui.annotate(g, NOW)
        g[0][1][0]["sid"] = "sid-lead-2"  # 换代：组长会话换了
        with mock.patch.object(lc, "start_of", return_value=NOW - 60):
            ui.annotate(g, NOW + 10)
        self.assertEqual(g[0][1][0]["line_cost"]["age"], 60 + 10)
        self.assertIn("sid-lead", lc._lines["5@2026-11-19T11:52"]["sids"])


if __name__ == "__main__":
    unittest.main()


class Pieces(unittest.TestCase):
    def test_age_and_cost_split_with_level(self):
        a, c, lvl, tip = ui.pieces(data(age=49 * H, cost=71.2), NOW)
        self.assertEqual((a, c, lvl), ("49h", "≈$71", 2))
        self.assertIn("累计", tip)
        self.assertEqual(ui.pieces(data(age=5 * H, cost=3.21), NOW)[:3], ("5h", "≈$3.2", 0))

    def test_unpriced_and_missing(self):
        self.assertEqual(ui.pieces(data(cost=None, unpriced=["pi"]), NOW)[1], "未计价")
        self.assertEqual(ui.pieces(data(cost=None), NOW)[1], "≈$—")
        self.assertEqual(ui.pieces(data(age=None), NOW)[0], "—")


class Of(unittest.TestCase):
    """台账页/tasks list 用：只读 line-cost.json，按 id@created 取。"""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path = Path(t.name) / "lc.json"
        p = mock.patch.dict(os.environ, {"TOWER_LINE_COST": str(self.path), "TOWER_LOG_DIR": t.name})
        p.start()
        self.addCleanup(p.stop)
        lc.reset()

    def write(self, **e):
        import json
        ent = {"sids": {"s1": "claude"}, "seen": NOW - 60, "cost": 12.0, "by_agent": {"claude": 12.0},
               "start": NOW - 26 * H, "name": "#5 x"}
        ent.update(e)
        self.path.write_text(json.dumps({"at": NOW - 120, "lines": {"5@2026-11-10T10:00": ent}}))

    def test_of_reads_cache(self):
        self.write()
        d = ui.of(5, "2026-11-10T10:00", NOW)
        self.assertEqual((round(d["age"] / H), d["cost"]), (26, 12.0))
        self.assertIsNotNone(d["line_age"])
        self.assertIsNone(ui.of(6, "2026-11-10T10:00", NOW))  # 没采到的线：None，调用方省略

    def test_of_missing_file_or_not_recently_seen(self):
        self.assertIsNone(ui.of(5, "2026-11-10T10:00", NOW))
        self.write(seen=NOW - 2 * H)  # 超 1 小时没在看板出现（停放/已关）：不显示
        self.assertIsNone(ui.of(5, "2026-11-10T10:00", NOW))

    def test_of_stale_cost_hidden_but_age_kept(self):
        import json
        self.write()
        j = json.loads(self.path.read_text())
        j["at"] = NOW - 3 * H
        self.path.write_text(json.dumps(j))
        d = ui.of(5, "2026-11-10T10:00", NOW)
        self.assertIsNone(d["cost"])
        self.assertTrue(d["age"])
