"""mirror_session_usage + mirror_quota_usage_view 单测：按天落盘与回填、跨天只算范围内、线名对照、范围、排行合并、未登记会话取标题、渲染与转义。
文件全走临时目录（TOWER_SESSION_DAYS / TOWER_TASKS_FILE / TOWER_LINE_COST），HOME 用 mock，不碰真缓存、不跑 ccusage。"""
import json, os, sys, tempfile, time, unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_session_usage as su  # noqa: E402
import tower_plugins.quota.mirror_quota_usage_view as uv  # noqa: E402
import tower_plugins.quota.mirror_session_days as sd  # noqa: E402

NOW = datetime(2026, 12, 13, 12, 0).timestamp()
D0 = date(2026, 12, 13)


def iso(ts):
    return datetime.utcfromtimestamp(ts).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def row(sid, agent="claude", cost=1.0, toks=(10, 20, 30, 1000), ago_h=1, models=None):
    i, o, cw, cr = toks
    return {"period": sid, "agent": agent, "inputTokens": i, "outputTokens": o, "cacheCreationTokens": cw,
            "cacheReadTokens": cr, "totalTokens": sum(toks), "totalCost": cost,
            "metadata": {"lastActivity": iso(NOW - ago_h * 3600)},
            "modelBreakdowns": models if models is not None else [
                {"modelName": "claude-opus-5-5", "inputTokens": i, "outputTokens": o, "cacheCreationTokens": cw,
                 "cacheReadTokens": cr, "cost": cost}]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.days, self.tasks, self.lc = d / "days", d / "tasks.json", d / "lc.json"
        env = {"TOWER_SESSION_DAYS": str(self.days), "TOWER_TASKS_FILE": str(self.tasks), "TOWER_LINE_COST": str(self.lc)}
        p = mock.patch.dict(os.environ, env)
        p.start(), self.addCleanup(p.stop)
        self.home = d / "home"
        h = mock.patch.object(su.Path, "home", return_value=self.home)
        h.start(), self.addCleanup(h.stop)
        sd._cache.update(key=None, rows=[], at=0.0), su._names.update(key=None, map={}), su._proj.clear()
        su._where.update(at=0.0, map={})
        self.tasks.write_text(json.dumps({"tasks": [
            {"id": 4, "title": "乙方 · 问题单修复", "session": "s-cur", "hub": "work", "created": "2026-12-01T10:00"},
            {"id": "F", "title": "B站视频研究", "session": "s-f", "hub": "personal", "created": "2026-12-12T09:00"}]}))
        self.lc.write_text(json.dumps({"lines": {"4@2026-12-01T10:00": {"sids": {"s-old": "claude", "s-cur": "claude"},
                                                                       "name": "#4 乙方 · 问题单修复"}}}))


class TestDays(Base):
    def test_partial_model_cost_suppresses_only_cost_on_either_day(self):
        from tower_plugins.quota import mirror_quota_dashboard as dashboard
        partial = row('mixed', cost=2, models=[
            {'modelName': 'paid', 'inputTokens': 10, 'cost': 2},
            {'modelName': 'unknown', 'outputTokens': 20, 'missingPricing': True}])
        for old, current in ((partial, row('today')), (row('old'), partial)):
            sd._write(D0 - timedelta(days=1), [old], NOW - 86400)
            sd._write(D0, [current], NOW)
            latest = dashboard.trend('latest')
            self.assertIn('Token 0%', latest)
            self.assertNotIn('>费用 ', latest.split('class="cr-bar"')[0])

    def test_same_time_survives_backfill_and_uses_nearest_sample(self):
        from tower_plugins.quota import mirror_quota_dashboard as dashboard
        yesterday = D0 - timedelta(days=1)
        sd._write(yesterday, [row('old', cost=10, toks=(100, 0, 0, 0))], NOW - 86400)
        sd._write(yesterday, [row('old', cost=20)], NOW - 86400 + 600)
        sd._write(yesterday, [row('old', cost=99)], NOW)
        sd._write(D0, [row('today', cost=9.2, toks=(12, 0, 0, 100))], NOW)
        latest = dashboard.trend('latest')
        self.assertIn('较昨日同期', latest)
        self.assertIn('Token +12%', latest)
        self.assertIn('费用 −8%', latest)
        self.assertNotIn('较昨日同期', dashboard.trend('7d'))
        sd._write(D0, [row('today', cost=0)], NOW + 660)
        approx = dashboard.trend('latest')
        self.assertIn('12:11', approx)
        self.assertIn('12:10', approx)
        self.assertIn('≈', approx)
        self.assertNotIn('费用 −', approx)
        sd._write(D0, [row('today')], NOW + 1800)
        self.assertNotIn('较昨日同期', dashboard.trend('latest'))

    def test_no_comparison_from_backfill_or_zero_price(self):
        from tower_plugins.quota import mirror_quota_dashboard as dashboard
        yesterday = D0 - timedelta(days=1)
        sd._write(yesterday, [row('old')], NOW)
        sd._write(D0, [row('today')], NOW)
        self.assertNotIn('较昨日同期', dashboard.trend('latest'))
        sd._write(yesterday, [row('old', cost=0)], NOW - 86400)
        latest = dashboard.trend('latest')
        self.assertIn('Token 0%', latest)
        self.assertNotIn('费用 +', latest)

    def test_write_drops_bad_rows_and_keeps_split(self):
        bad = row("bad")
        bad["metadata"] = "oops"
        self.assertEqual(sd._write(D0, [row("a"), row("zero", toks=(0, 0, 0, 0)), {"period": 1}, "x", bad], NOW), 1)
        got, at = sd.load()
        self.assertEqual([(r["sid"], r["day"]) for r in got], [("a", D0.isoformat())])
        self.assertEqual(got[0]["t"], [10, 20, 30, 1000])
        self.assertEqual(got[0]["m"][0]["m"], "claude-opus-5-5")
        self.assertEqual(at, NOW)

    def test_load_missing_or_broken_is_empty(self):
        self.assertEqual(sd.load(), ([], 0.0))
        self.days.mkdir(parents=True)
        (self.days / "2026-12-13.json").write_text("{bad")
        self.assertEqual(sd.load(), ([], 0.0))

    def test_refresh_recomputes_recent_and_backfills_missing_only(self):
        seen = []
        def fake(day, run):
            seen.append(day)
            return [row("s-" + day.isoformat())]
        with mock.patch.object(sd, "_ccusage", side_effect=fake), mock.patch.object(sd, "_log"):
            self.assertTrue(sd.refresh(NOW, backfill=2))
            self.assertEqual(seen, [D0, D0 - timedelta(days=1), D0 - timedelta(days=2), D0 - timedelta(days=3)])
            seen.clear()
            sd.refresh(NOW, backfill=2, recent=False)   # 已有的日子不重算，只往前接着补
            self.assertEqual(seen, [D0 - timedelta(days=4), D0 - timedelta(days=5)])
        self.assertEqual(len(sd.missing(NOW)), su.KEEP_DAYS - 6)

    def test_failed_day_not_written_and_busy_lock_returns_false(self):
        with mock.patch.object(sd, "_ccusage", return_value=None), mock.patch.object(sd, "_log"):
            self.assertFalse(sd.refresh(NOW, backfill=0))
        self.assertEqual(sd.load(), ([], 0.0))
        with sd._run_lock:
            self.assertFalse(sd.refresh(NOW, wait=False))

    def test_load_skips_per_file_stat_until_a_day_is_rewritten(self):
        """看板忙时每次 stat 都要重新排队，几十个文件就是近半秒：没变化时不许再逐个查文件，重算过的日子要立刻看得到。"""
        sd._write(D0, [row("one")], NOW)
        first = sd.load()[0]
        with mock.patch.object(Path, "glob", side_effect=AssertionError("又去翻目录了")):
            self.assertIs(sd.load()[0], first)
        time.sleep(0.01)
        sd._write(D0, [row("one"), row("two")], NOW)
        self.assertEqual(len(sd.load()[0]), 2)

    def test_session_spanning_days_only_counts_days_in_range(self):
        """一个会话开了三天：选最新一天只算当天的钱，不是三天累计（本次改动要修的）。"""
        for k in range(3):
            sd._write(D0 - timedelta(days=k), [row("s-cur", cost=10 + 100 * k)], NOW)
        rows = sd.load()[0]
        one = su.rank(su.window(rows, 1)[0])[0]
        self.assertEqual((one["c"], one["n"]), (10, 1))
        three = su.rank(su.window(rows, 3)[0])[0]
        self.assertEqual((three["c"], three["n"]), (330, 1))
        self.assertEqual(su.totals(su.window(rows, 3)[0])["n"], 1)   # 跨天是同一个会话


class TestRank(Base):
    def load(self, rows):
        sd._write(D0, rows, NOW)
        return sd.load()[0]

    def test_window_counts_back_from_latest_day(self):
        for k, sid in ((0, "a"), (3, "b"), (9, "c")):
            sd._write(D0 - timedelta(days=k), [row(sid)], NOW)
        rows = sd.load()[0]
        self.assertEqual({r["sid"] for r in su.window(rows, 1)[0]}, {"a"})
        self.assertEqual({r["sid"] for r in su.window(rows, 7)[0]}, {"a", "b"})
        self.assertEqual(len(su.window(rows, None)[0]), 3)

    def test_names_from_ledger_and_old_lead_sids(self):
        rows = self.load([row("s-cur", cost=3), row("s-old", cost=2), row("s-f", cost=1), row("s-x", agent="codex", cost=0.5)])
        items = su.rank(rows)
        self.assertEqual([e["name"] for e in items],
                         ["#4 乙方 · 问题单修复", "#4 乙方 · 问题单修复", "#F B站视频研究", "Codex · 未登记会话"])
        self.assertEqual(items[1]["hub"], "work")   # line-cost 里的旧会话按线键补上工作/个人
        line = su.rank(rows, "line")
        self.assertEqual(line[0]["n"], 2)
        self.assertAlmostEqual(line[0]["c"], 5)
        self.assertEqual(line[0]["t"], [20, 40, 60, 2000])

    def test_parked_line_prefers_ledger_title_over_window_title(self):
        """停放后恢复的线：台账条目 session 为空，line-cost 记的是窗口自动标题，线名应取台账「#号 标题」。"""
        self.tasks.write_text(json.dumps({"tasks": [
            {"id": 1, "title": "宇方示例 · 新客户截单梳理", "session": "", "hub": "work", "created": "2026-12-10T14:49"}],
            "released": [{"task_id": 21, "title": "巳方子方 · 录屏分析", "hub": "work",
                          "resume": {"created_at": "2026-11-25T15:56"}, "restored": {"task_id": 13, "session": "s-rel"}},
                         {"task_id": 5, "title": "坏记录", "resume": "oops", "restored": {"task_id": 6}}]}))
        self.lc.write_text(json.dumps({"lines": {"1@2026-12-10T14:49": {"sids": {"s-park": "claude"}, "name": "停放线交接 handover.md"},
                                                 "13@2026-11-25T15:56": {"sids": {"s-rel": "claude"}, "name": "接手停放线交接 handover.md"},
                                                 "7@2026-12-01T09:00": {"sids": {"s-gone": "claude"}, "name": "#7 台账已删的线"}}}))
        rows = self.load([row("s-park", cost=3), row("s-rel", cost=2), row("s-gone", cost=1)])
        items = su.rank(rows)
        self.assertEqual([e["name"] for e in items], ["#1 宇方示例 · 新客户截单梳理", "#13 巳方子方 · 录屏分析", "#7 台账已删的线"])
        self.assertEqual(items[1]["hub"], "work")

    def test_line_group_uses_line_key_not_display_name(self):
        """同一条线换代改名仍合一行（名字取最近活动的）；不同线撞名不误并。"""
        self.tasks.write_text(json.dumps({"tasks": [
            {"id": 4, "title": "新名字", "session": "s-cur", "hub": "work", "created": "2026-12-01T10:00"},
            {"id": 9, "title": "撞名", "session": "s-a", "hub": "work", "created": "2026-12-02T10:00"},
            {"id": 10, "title": "撞名", "session": "s-b", "hub": "work", "created": "2026-12-03T10:00"}]}))
        self.lc.write_text(json.dumps({"lines": {"4@2026-12-01T10:00": {"sids": {"s-old": "claude"}, "name": "#4 旧名字"}}}))
        rows = self.load([row("s-cur", ago_h=1), row("s-old", ago_h=5), row("s-a"), row("s-b")])
        line = su.rank(rows, "line")
        four = [e for e in line if e["n"] == 2]
        self.assertEqual(len(four), 1)
        self.assertEqual(four[0]["name"], "#4 新名字")
        self.assertEqual(sorted(e["name"] for e in line if e["n"] == 1), ["#10 撞名", "#9 撞名"])

    def test_codex_rollout_period_matches_ledger_uuid(self):
        u = "01a26b38-d65e-75e0-8410-646e44c5a0b5"
        self.tasks.write_text(json.dumps({"tasks": [{"id": "M", "title": "清除Chrome后Chrome打不开", "session": u,
                                                     "hub": "personal", "created": "2026-12-13T01:00"}]}))
        e = su.rank(self.load([row(f"2026/12/13/rollout-2026-12-13T01-06-56-{u}", agent="codex")]))[0]
        self.assertEqual((e["name"], e["hub"]), ("#M 清除Chrome后Chrome打不开", "personal"))

    def test_live_status_and_jump_link(self):
        u = "01a26b38-d65e-75e0-8410-646e44c5a0b5"
        sd._write(D0, [row("s-cur", cost=3), row(f"2026/12/13/rollout-x-{u}", agent="codex", cost=2), row("s-gone", cost=1)], NOW)
        su._live.update(at=0.0, map={})
        self.assertIsNone(su.rank(sd.load()[0])[0]["live"])          # 快照没有/太旧：不乱标已停
        su.note_live([("w", [{"id": "w3J:p1", "sid": "s-cur", "status": "在跑", "color": "#1f9d55"},
                             {"id": "w3J:p2", "sid": u, "status": "空闲", "color": "#8b8d98"}])])
        self.addCleanup(su._live.update, at=0.0, map={})
        items = {e["sids"][0][-8:]: e["live"] for e in su.rank(sd.load()[0])}
        self.assertEqual(items["s-cur"]["pane"], "w3J:p1")
        self.assertEqual(items[u[-8:]]["status"], "空闲")              # Codex 会话号按 uuid 尾对上
        self.assertEqual(items["s-gone"], {})
        h = uv.ranking("latest")
        self.assertIn('href="/s/w3J%3Ap1"', h)
        self.assertIn("在跑 · 打开", h)
        self.assertIn(">已停<", h)
        # 排版：分类标签在名字前（定宽一列），状态胶囊单独在名字右侧的定宽列，不混在名字后
        self.assertIn('<i class="tg hb w">工作</i><b>#4 乙方 · 问题单修复</b>', h)
        self.assertIn('<span class="us"><a class="ugo"', h)
        self.assertIn('<span class="us"><i class="tg st">已停</i></span>', h)
        self.assertIn('<i class="tg hb" aria-hidden="true"></i><b>', h)   # 没分类的留空位

    def test_unregistered_claude_uses_rename_title_and_project(self):
        d = self.home / ".claude/projects/-Users-x-Projects-Acmeco"
        d.mkdir(parents=True)
        (d / "s-u.jsonl").write_text('{"type":"custom-title","customTitle":"旧名"}\n{"x":1}\n'
                                     '{"type":"custom-title","customTitle":"部署\\"台"}\n')
        e = su.rank(self.load([row("s-u")]))[0]
        self.assertEqual((e["name"], e["proj"]), ('部署"台', "Acmeco"))

    def test_totals_count_unpriced(self):
        t = su.totals(self.load([row("a", cost=2), row("b", agent="pi", cost=0)]))
        self.assertEqual((t["c"], t["n"], t["unpriced"]), (2, 2, 1))

    def test_line_rank_by_agent_sorted_by_cost(self):
        self.tasks.write_text(json.dumps({"tasks": []}))
        self.lc.write_text(json.dumps({"lines": {"7@x": {"sids": {"s-cx": "codex", "s-pi": "pi"}, "name": "#7 线"}}}))
        sd._write(D0, [row("s-pi", agent="pi", cost=1.5, toks=(1, 2, 3, 4)), row("s-cx", agent="codex", cost=4.0)], NOW)
        e = su.rank(sd.load()[0], "line")[0]
        self.assertEqual([(b["a"], b["c"]) for b in e["by"]], [("codex", 4.0), ("pi", 1.5)])
        self.assertEqual(e["by"][1]["t"], [1, 2, 3, 4])
        self.assertEqual(su.rank(sd.load()[0], "session")[0]["by"][0]["a"], "codex")


def _entry(by, live=None, c=10.0, t=(10, 20, 30, 1000)):
    return {"name": "n", "hub": "", "src": [b["a"] for b in by], "t": list(t), "c": c, "last": NOW, "n": 1, "sids": ["s"],
            "models": {}, "proj": "", "key": "s", "live": live, "by": by}


def _by(a, c, t=(1, 1, 1, 1)):
    return {"a": a, "c": c, "t": list(t)}


class TestAgentIcons(unittest.TestCase):
    def test_single_agent_name_in_summary_and_status_icon_in_detail(self):
        h = uv._row(1, _entry([_by("claude", 10)], live={"pane": "p1", "status": "做完", "color": "#1f9d55"}), 1000, 10)
        self.assertIn('class="ag on" data-k="claude" style="--c:#1f9d55" title="Claude · 做完"', h)
        self.assertNotIn('class="ags"', h)
        self.assertIn(">Claude<", h.split('</summary>')[0])

    def test_multi_agent_chips_main_first_with_highlight(self):
        h = uv._row(1, _entry([_by("codex", 7), _by("pi", 3)]), 1000, 10)
        self.assertEqual(h.count('class="ac'), 2)
        self.assertLess(h.index('data-k="codex"', h.index('class="ags"')), h.index('data-k="pi"', h.index('class="ags"')))
        self.assertIn('class="ac main"', h)
        self.assertEqual(h.count('class="ac main"'), 1)
        self.assertIn("$7.00 · </span>70%", h)
        self.assertIn("$3.00 · </span>30%", h)
        self.assertIn('title="pi · $3.00 · 4 token（输出 1）"', h)

    def test_chip_share_falls_back_to_tokens_when_cost_zero(self):
        h = uv._row(1, _entry([_by("codex", 0, (3, 0, 0, 0)), _by("pi", 0, (1, 0, 0, 0))], c=0.0), 1000, 0)
        self.assertIn("75%", h)
        self.assertIn("25%", h)

    def test_antigravity_maps_to_agy_unknown_falls_back_to_dot(self):
        h = uv._row(1, _entry([_by("antigravity", 5)], live={}), 1000, 5)
        self.assertIn('data-k="agy"', h)
        self.assertIn(uv.icon("agy"), uv.CSS)
        h = uv._row(1, _entry([_by("mystery", 5)], live={}), 1000, 5)
        self.assertIn('class="sd"', h)
        self.assertNotIn('class="ag ', h)
        self.assertIn('class="sd on"', uv._row(1, _entry([_by("mystery", 5)], live={"pane": "p", "status": "在跑", "color": "#111"}), 1000, 5))
        uv._row(1, _entry([_by("mystery", 5)]), 1000, 5)   # 状态未知也不报错

    def test_status_colors_on_off_unknown(self):
        on = uv._row(1, _entry([_by("claude", 5)], live={"pane": "p", "status": "在跑", "color": "#abcdef"}), 1000, 5)
        off = uv._row(1, _entry([_by("claude", 5)], live={}), 1000, 5)
        unk = uv._row(1, _entry([_by("claude", 5)], live=None), 1000, 5)
        self.assertIn('class="ag on" data-k="claude" style="--c:#abcdef"', on)
        self.assertIn('class="ag off" data-k="claude" title="Claude · 已停"', off)
        self.assertIn('class="ag unk" data-k="claude" title="Claude"', unk)
        self.assertIn(".ag.off{--c:var(--faint);opacity:.6}", uv.CSS)
        self.assertIn(".ag.unk{--c:var(--mute)}", uv.CSS)


class TestCacheHit(unittest.TestCase):
    def test_formula(self):
        self.assertAlmostEqual(uv._hit([10, 999, 30, 960]), 96.0)   # 960 / (960+30+10)
        self.assertIsNone(uv._hit([0, 5, 0, 0]))

    def test_green_and_orange_thresholds(self):
        big = 6e6
        low = uv._row(1, _entry([_by("claude", 1)], t=(big * .2, 0, big * .1, big * .7)), 1, 1)   # 命中 70%
        self.assertIn('class="hit low" title="缓存命中偏低，多花写缓存/输入的钱">缓存命中 70%', low)
        ok = uv._row(1, _entry([_by("claude", 1)], t=(big * .05, 0, big * .05, big * .9)), 1, 1)   # 命中 90%
        self.assertIn('<span class="hit">缓存命中 90%', ok)
        edge = uv._row(1, _entry([_by("claude", 1)], t=(big * .15, 0, 0, big * .85)), 1, 1)         # 刚好 85% 不橙
        self.assertIn('<span class="hit">缓存命中 85%', edge)
        small = uv._row(1, _entry([_by("claude", 1)], t=(2e6, 0, 1e6, 1e6)), 1, 1)                 # 命中低但 token<500万
        self.assertIn('<span class="hit">缓存命中 25%', small)
        self.assertNotIn("重读 ", low)

    def test_zero_denominator_hidden_and_tile(self):
        h = uv._row(1, _entry([_by("claude", 1)], t=(0, 50, 0, 0)), 1, 1)
        self.assertNotIn("缓存命中", h)
        tiles = uv._tiles({"t": [10, 0, 30, 960], "c": 1.0, "unpriced": 0, "n": 1}, 1, "session")
        self.assertIn("缓存命中率", tiles)
        self.assertIn('<b>96%</b>', tiles)
        self.assertIn("越高越省，读进去的内容有多少走缓存", tiles)
        self.assertNotIn("重读缓存占比", tiles)
        self.assertIn(">—<", uv._tiles({"t": [0, 5, 0, 0], "c": 1.0, "unpriced": 0, "n": 1}, 1, "session"))


class TestView(Base):
    def test_tok_units(self):
        self.assertEqual([uv.tok(x) for x in (999, 12_345, 1_766_000, 7.239e9)], ["999", "1.2万", "177万", "72.39亿"])

    def test_empty_state_not_zero(self):
        h = uv.ranking("7d")
        self.assertIn("还没有按天的会话消耗数据", h)
        self.assertNotIn("$0", h)

    def test_rows_escape_fold_and_unpriced(self):
        rows = [row(f"s{i}", cost=20 - i) for i in range(15)] + [row("s-pi", agent="pi", cost=0)]
        rows.append(row("s-f", cost=0.001))
        sd._write(D0, rows, NOW)
        self.tasks.write_text(json.dumps({"tasks": [{"id": "F", "title": "<img src=x>", "session": "s-f", "hub": "personal"}]}))
        h = uv.ranking("7d", "session")
        self.assertNotIn("<img src=x>", h)
        self.assertIn("&lt;img src=x&gt;", h)
        self.assertIn('class="ul fold"', h)
        self.assertEqual(h.count('class="ur more"'), len(rows) - uv.FOLD)
        self.assertIn("未计价", h)
        self.assertIn("显示全部", h)
        self.assertIn("个人", h)

    def test_by_agent_breakdown_sums_and_models(self):
        sd._write(D0, [row("a", cost=3), row("b", cost=2, models=[
            {"modelName": "claude-sonnet-5-5", "inputTokens": 1, "outputTokens": 1, "cacheCreationTokens": 0, "cacheReadTokens": 0, "cost": 2}]),
            row("c", agent="codex", cost=1), row("p", agent="pi", cost=0)], NOW)
        sd._write(D0 - timedelta(days=1), [row("a", cost=4)], NOW)
        ag = su.by_agent(su.window(sd.load()[0], 2)[0])
        self.assertEqual([(e["a"], e["c"], e["n"]) for e in ag], [("claude", 9, 2), ("codex", 1, 1), ("pi", 0, 1)])
        self.assertEqual([m[0] for m in ag[0]["models"]], ["claude-opus-5-5", "claude-sonnet-5-5"])
        self.assertEqual(ag[2]["unpriced"], 1)
        h = uv.ranking("3d")
        self.assertIn("花费构成", h)
        self.assertIn("Codex", h)
        self.assertIn("claude-sonnet-5-5", h)

    def test_deepseek_flash_priced_by_official_rate(self):
        """pi 走 DeepSeek Flash：ccusage 不认价，按官网高峰价补估；已有价格的行不动。"""
        ds = row("p", agent="pi", cost=0, toks=(1_000_000, 1_000_000, 0, 10_000_000), models=[
            {"modelName": "[pi] workbuddy/deepseek-v4.1-flash", "inputTokens": 1_000_000, "outputTokens": 1_000_000,
             "cacheCreationTokens": 0, "cacheReadTokens": 10_000_000, "cost": 0, "missingPricing": True}])
        sd._write(D0, [ds, row("a", cost=3)], NOW)
        rows = sd.load()[0]
        p = [r for r in rows if r["sid"] == "p"][0]
        self.assertAlmostEqual(p["c"], 0.3 + 1.2 + 0.06)
        self.assertEqual([r["c"] for r in rows if r["sid"] == "a"], [3])
        self.assertEqual(su.totals(rows)["unpriced"], 0)
        self.assertIn("DeepSeek 官价", uv.ranking("latest"))

    def test_panel_falls_back_on_unknown_params(self):
        h = uv.panel("bogus", "nope", "<DAILY>")
        self.assertIn('data-r="latest" aria-pressed="true"', h)
        self.assertIn('data-g="session" aria-pressed="true"', h)
        self.assertIn("<DAILY>", h)


if __name__ == "__main__":
    unittest.main()
