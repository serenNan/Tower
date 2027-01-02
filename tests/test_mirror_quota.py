"""mirror_quota 单测：三家额度聚合、Codex 窗口识别与过期、WorkBuddy 卡片（fixture 合同）、缓存 TTL。
WorkBuddy 数据用本地假模块喂，不联网、不读真实账密。"""
import json, os, sys, tempfile, threading, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_ctx as ctx  # noqa: E402
import tower_plugins.ai_opencode.records as oc  # noqa: E402
import tower_plugins.quota.mirror_quota as q  # noqa: E402


class FakeWB:
    def __init__(self, data=None):
        self.data, self.started, self.calls, self.refreshed = data, 0, [], 0

    def current(self, now=None):
        self.calls.append(now)
        return self.data

    def refresh(self, now=None):
        self.refreshed += 1
        return True

    def start(self):
        self.started += 1


def wbq(**kw):
    d = {"value": "350 credits", "available": True, "age": 5, "stale": False, "source": "workbuddy-proxy",
         "unit": "credits", "remaining": 350, "total": 350, "used": 0,
         "read_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "reset_at": None, "expires_at": None,
         "expiring_credits": None, "reason": "ok"}
    d.update(kw)
    return d


class T(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "codex/sessions/2026/10/27").mkdir(parents=True)
        (self.d / "oc").mkdir()
        env = {"TOWER_USAGE_CACHE": str(self.d / "usage.json"), "TOWER_CODEX_HOME": str(self.d / "codex"),
               "TOWER_OPENCODE_CACHE": str(self.d / "oc"), "TOWER_MAGPIE_MODELS": str(self.d / "oc/magpie-models.json")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        # q.start() 会起真后台采集线程：测试进程跑久了会真跑 ccusage、写真缓存，这里一律拦住
        for target in ("tower_plugins.quota.mirror_session_days.start",
                       "tower_plugins.quota.mirror_line_cost.start",
                       "tower_plugins.quota.mirror_daily_usage.start"):
            g = mock.patch(target)
            g.start()
            self.addCleanup(g.stop)
        self.now = time.time()
        q._snap.update(at=0.0, data=None)
        self.forget_codex()
        self.addCleanup(self.forget_codex)
        ctx._CX.clear()
        oc._balance_files.cache_clear()
        self.addCleanup(q._snap.update, at=0.0, data=None)
        self.old_wb = q.wb
        self.addCleanup(setattr, q, "wb", self.old_wb)
        self.wb = FakeWB()
        q.wb = self.wb
        self.old_macc = q.macc
        self.addCleanup(setattr, q, "macc", self.old_macc)
        q.macc = mock.Mock(accounts=mock.Mock(return_value=None), codex_resets=mock.Mock(return_value=None))
        self.old_agy = q.agy_quota
        self.addCleanup(setattr, q, "agy_quota", self.old_agy)
        q.agy_quota = None   # agy 额度缓存默认不参与，避免读到本机真缓存
        self.addCleanup(setattr, q, "codex_pool", q.codex_pool)
        q.codex_pool = None  # 号池同理：不读本机真缓存、start() 不起真 ssh 线程

    def forget_codex(self):
        job = q._codex_last["job"]
        if job is not None:
            job.join(5)
        q._codex_last.update(at=0.0, hit=None, job=None)

    def claude(self, five=None, seven=None, five_at=None, seven_at=None, ts=None):
        (self.d / "usage.json").write_text(json.dumps({"data": {"fiveHour": five, "sevenDay": seven,
                                                               "fiveHourResetAt": five_at, "sevenDayResetAt": seven_at},
                                                       "timestamp": (ts or self.now) * 1000, "lastGoodData": {}}))

    def rollout(self, limits, ts=None):
        p = self.d / "codex/sessions/2026/10/27/rollout-2026-10-27T00-00-00-test.jsonl"
        p.write_text(json.dumps({"timestamp": "2026-10-26T17:03:25.718Z", "type": "event_msg",
                                 "payload": {"type": "token_count", "info": {}, "rate_limits": limits}}) + "\n")
        t = ts or self.now
        os.utime(p, (t, t))
        return p

    def test_nothing_returns_empty(self):
        self.wb.data = None
        self.assertEqual(q.line(self.now), "")

    def test_claude_five_hour_and_week(self):
        later = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.now + 3600))
        self.claude(62, 41, later, later)
        h = q.line(self.now)
        self.assertIn("Claude Code", h)
        self.assertIn("5 小时 已用 <b class=\"o\">62%</b>", h)
        self.assertIn("本周 已用 <b class=\"g\">41%</b>", h)
        self.assertIn("重置", h)
        self.assertNotIn("本周额度", h)

    def test_codex_windows_and_expired(self):
        self.rollout({"primary": {"used_percent": 39.0, "window_minutes": 10080, "resets_at": self.now + 86400},
                      "secondary": {"used_percent": 12.0, "window_minutes": 300, "resets_at": self.now + 600}})
        h = q.line(self.now)
        self.assertIn("Codex", h)
        self.assertIn("5 小时 已用 <b class=\"g\">12%</b>", h)
        self.assertIn("本周 已用 <b class=\"g\">39%</b>", h)

        self.rollout({"primary": {"used_percent": 99.0, "window_minutes": 10080, "resets_at": self.now - 60}})
        self.forget_codex()   # 日志在后台翻，这里只关心翻到新数之后怎么显示
        h = q.line(self.now + 20)  # 绕开 15 秒快照缓存
        self.assertIn("已过重置时间", h)
        self.assertIn('class="qc st"', h)

    def test_codex_newest_session_without_limits_falls_back(self):
        self.rollout({"primary": {"used_percent": 39.0, "window_minutes": 10080, "resets_at": self.now + 86400}})
        new = self.d / "codex/sessions/2026/10/27/rollout-2026-10-27T01-00-00-new.jsonl"
        new.write_text(json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": {}}}) + "\n")
        os.utime(new, (self.now + 5, self.now + 5))
        self.assertIn("39%", q.line(self.now + 5))

    def test_workbuddy_card_normal(self):
        future = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.now + 86400))
        self.wb.data = wbq(reset_at=future, expires_at=future, expiring_credits=50)
        h = q.line(self.now)
        self.assertIn("WorkBuddy", h)
        self.assertIn('<b class="g">350 credits</b>', h)
        self.assertIn("可用 · credits", h)
        self.assertIn("读取 ", h)
        self.assertIn("重置 ", h)
        self.assertIn("到期 ", h)
        self.assertIn("50 credits 将到期", h)
        self.assertNotIn("DeepSeek", h)

    def test_workbuddy_zero_and_unknown(self):
        self.wb.data = wbq(value="0 credits", available=True, remaining=0, used=350)
        h = q.line(self.now)
        self.assertIn('<b class="r">0 credits</b>', h)
        self.assertIn("已用完", h)

        q._snap.update(at=0.0, data=None)
        self.wb.data = wbq(value="", available=None, stale=True, reason="unknown",
                           remaining=None, total=None, used=None, unit="", read_at=None,
                           reset_at=None, expires_at=None, expiring_credits=None)
        h = q.line(self.now + 20)
        self.assertIn("未知", h)
        self.assertIn("—", h)
        self.assertNotIn("已用完", h)
        self.assertNotIn("暂不可用", h)
        self.assertNotIn("读取", h)
        self.assertNotIn("数据可能已过期", h)

    def test_workbuddy_stale_keeps_value_but_marks_unknown(self):
        self.wb.data = wbq(value="350 credits", available=False, stale=True, reason="unknown")
        h = q.line(self.now)
        self.assertIn("350 credits", h)
        self.assertIn("暂不可用", h)
        self.assertIn("数据可能已过期", h)
        self.assertNotIn("已用完", h)
        self.assertIn('class="qc st"', h)

    def test_workbuddy_reason_mapping_and_unknown(self):
        for reason, text in (("ambiguous", "数据有歧义"), ("parse_failed", "数据格式异常")):
            with self.subTest(reason=reason):
                q._snap.update(at=0.0, data=None)
                self.wb.data = wbq(value="", available=None, stale=True, reason=reason)
                self.assertIn(text, q.line(self.now + 20))

        q._snap.update(at=0.0, data=None)
        self.wb.data = wbq(value="", available=None, stale=True, reason="unknown")
        h = q.line(self.now + 30)
        self.assertIn("未知", h)
        self.assertNotIn("暂不可用", h)

        q._snap.update(at=0.0, data=None)
        self.wb.data = wbq(value="", available=None, stale=True, reason="weird_enum")
        h = q.line(self.now + 40)
        self.assertIn("暂不可用", h)
        self.assertNotIn("weird_enum", h)

    def test_workbuddy_multi_account_rows(self):
        self.wb.data = wbq(value="7000 credits", remaining=7000, total=9000, used=2000,
                           accounts=[{"account": "a@x", "remaining": 2000, "total": 2000, "used": 0},
                                     {"account": "b@x", "remaining": 5000, "total": 7000, "used": 2000}])
        h = q.line(self.now)
        self.assertIn("WorkBuddy · 2 个号", h)
        self.assertIn("a@x", h)
        self.assertIn("2000/2000", h)
        self.assertIn("b@x", h)
        self.assertIn("5000/7000", h)
        self.assertIn("7000 credits", h)

    def test_workbuddy_single_account_shows_row(self):
        self.wb.data = wbq(accounts=[{"account": "only@x", "remaining": 350, "total": 350, "used": 0}])
        h = q.line(self.now)
        self.assertIn("WorkBuddy", h)
        self.assertNotIn("1 个号", h)       # 单号不加「N 个号」后缀
        self.assertIn("only@x", h)          # 规格：每号都要有名称与进度条
        self.assertIn("已用 0%", h)

    def test_workbuddy_account_name_escaped(self):
        self.wb.data = wbq(accounts=[{"account": "<img src=x>", "remaining": 1, "total": 2, "used": 1},
                                     {"account": "b", "remaining": 1, "total": 2, "used": 1}])
        h = q.line(self.now)
        self.assertIn("&lt;img src=x&gt;", h)
        self.assertNotIn("<img src=x>", h)

    def test_workbuddy_missing_module_shows_placeholder(self):
        q.wb = None
        self.claude(62, 41)
        h = q.line(self.now)
        self.assertIn("WorkBuddy", h)
        self.assertIn("未知", h)            # 规格：拿不到就显式未知，不再笼统「暂不可用」
        self.assertIn("账号数未知", h)

    def test_workbuddy_value_is_escaped(self):
        self.wb.data = wbq(value="<b>x</b>")
        h = q.line(self.now)
        self.assertIn("&lt;b&gt;x&lt;/b&gt;", h)
        self.assertNotIn("<b>x</b>", h)

    def test_start_delegates_to_workbuddy_and_daily(self):
        with mock.patch.object(q.daily_usage, "start") as ds:
            q.start()
        self.assertEqual(self.wb.started, 1)
        ds.assert_called_once()

    def test_start_survives_daily_start_crash(self):
        with mock.patch.object(q.daily_usage, "start", side_effect=RuntimeError("boom")):
            q.start()   # 采集线程起不来不能拖垮看板启动

    def test_start_also_starts_line_cost_and_survives_crash(self):
        with mock.patch("tower_plugins.quota.mirror_line_cost.start") as ls:
            q.start()
        ls.assert_called_once()
        with mock.patch("tower_plugins.quota.mirror_line_cost.start", side_effect=RuntimeError("boom")):
            q.start()   # 线路金额采集起不来不能拖垮看板启动

    def test_start_starts_codex_pool_and_survives_crash(self):
        import tower_plugins.quota.mirror_codex_pool as cp
        q.codex_pool = cp
        with mock.patch.object(cp, "start") as st:
            q.start()
        st.assert_called_once_with()
        with mock.patch.object(cp, "start", side_effect=RuntimeError("boom")):
            q.start()   # 号池线程起不来不能拖垮看板启动

    def test_pool_card_in_line_and_bad_cache_does_not_break(self):
        q.codex_pool = mock.Mock(current=mock.Mock(return_value={"x": 1}),
                                 card=mock.Mock(return_value='<div class="qc">POOL</div>'))
        self.assertIn("POOL", q.line(self.now))
        q._snap["data"] = None
        q.codex_pool.card.side_effect = KeyError("name")
        self.assertNotIn("POOL", q.line(self.now))   # 渲染出错只少这一张卡

    def test_start_starts_agy_quota_and_survives_crash(self):
        q.agy_quota = self.old_agy
        with mock.patch("tower_plugins.quota.mirror_agy_quota.start") as as_:
            q.start()
        as_.assert_called_once()
        with mock.patch("tower_plugins.quota.mirror_agy_quota.start", side_effect=RuntimeError("boom")):
            q.start()   # agy 采集线程起不来不能拖垮看板启动

    def test_refresh_workbuddy_cooldown_after_failure(self):
        q._wb_fail_at = 0.0
        q._snap.update(at=0.0, data=None)
        self.wb.data = wbq(value="", available=None, stale=True, reason="unknown")
        q.refresh_workbuddy()
        self.assertEqual(self.wb.refreshed, 1)
        q.refresh_workbuddy()                      # 失败后 56 秒内不重试
        self.assertEqual(self.wb.refreshed, 1)
        q._wb_fail_at = 0.0

    def test_refresh_workbuddy_no_module(self):
        q.wb = None
        self.assertIsNone(q.refresh_workbuddy())

    def test_snapshot_ttl(self):
        self.wb.data = None
        with mock.patch.object(q, "_claude", return_value=None) as c, \
                mock.patch.object(q, "_codex", return_value=None):
            q.snapshot(1000.0)
            q.snapshot(1010.0)
            self.assertEqual(c.call_count, 1)
            self.assertEqual(len(self.wb.calls), 1)
            q.snapshot(1030.0)
            self.assertEqual(c.call_count, 2)
            self.assertEqual(len(self.wb.calls), 2)


    def test_slow_codex_scan_never_blocks_the_page(self):
        """看板忙时翻日志要十几秒：页面先用上次的数，翻完下一轮换新数；同时只翻一遍。"""
        old, new = ([(10080, 40, None)], self.now), ([(10080, 55, None)], self.now)
        q._codex_last.update(at=time.time() - 60, hit=old)
        gate, calls = threading.Event(), []
        self.addCleanup(gate.set)

        def slow():
            calls.append(1)
            gate.wait(10)
            return new
        with mock.patch.object(q, "_codex_hit", side_effect=slow):
            began = time.monotonic()
            for step in (0, 20, 40):   # 每次快照都过期，也不叠着翻
                self.assertEqual(q.snapshot(self.now + step)["codex"]["rows"][0]["used"], 40)
            self.assertLess(time.monotonic() - began, 0.5)
            job = q._codex_last["job"]
            gate.set()
            job.join(5)
        self.assertEqual(len(calls), 1)
        self.assertEqual(q.snapshot(self.now + 41)["codex"]["rows"][0]["used"], 55)   # 翻完就作废快照，不用再等 15 秒

    def test_scan_finishing_mid_snapshot_is_not_hidden_for_a_ttl(self):
        q._codex_last.update(at=time.time(), hit=([(10080, 40, None)], self.now))

        def land(now):   # 快照取完 Codex 之后、写回之前，后台翻完了
            q._codex_last.update(at=time.time() + 0.01, hit=([(10080, 55, None)], self.now))
        with mock.patch.object(q, "_workbuddy", side_effect=land):
            self.assertEqual(q.snapshot(self.now)["codex"]["rows"][0]["used"], 40)
        self.assertEqual(q.snapshot(self.now + 1)["codex"]["rows"][0]["used"], 55)

    def test_failed_codex_scan_keeps_last_numbers(self):
        q._codex_last.update(at=time.time() - 60, hit=([(10080, 40, None)], self.now))
        with mock.patch.object(q, "_codex_hit", side_effect=RuntimeError("boom")), mock.patch.object(q.fail_log, "note"):
            q._codex_kick().join(5)
        self.assertEqual(q._codex(self.now)["rows"][0]["used"], 40)

    def test_codex_resets_row_counts(self):
        self.rollout({"primary": {"used_percent": 94.0, "window_minutes": 10080, "resets_at": self.now + 86400}})
        future = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + 17 * 86400))
        later = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + 28 * 86400))
        q.macc = mock.Mock(accounts=mock.Mock(return_value=None), codex_resets=mock.Mock(return_value=[
            {"account": "user@example.com", "known": True, "count": 2, "until": future,
             "available": 2, "expired": 0}]))
        h = q.line(self.now)
        self.assertIn("重置卡 2 张", h)
        self.assertIn("到期", h)

    def test_codex_resets_unknown_vs_zero(self):
        self.rollout({"primary": {"used_percent": 10.0, "window_minutes": 10080, "resets_at": self.now + 86400}})
        q.macc = mock.Mock(accounts=mock.Mock(return_value=None), codex_resets=mock.Mock(return_value=[
            {"account": "a@b.c", "known": False, "count": None, "until": None, "available": None, "expired": None},
            {"account": "d@e.f", "known": True, "count": 0, "until": None, "available": 0, "expired": 0}]))
        h = q.line(self.now)
        self.assertIn("重置卡未知", h)
        self.assertIn("重置卡 0 张", h)

    def test_codex_resets_expired_not_counted(self):
        self.rollout({"primary": {"used_percent": 10.0, "window_minutes": 10080, "resets_at": self.now + 86400}})
        future = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now + 9 * 86400))
        q.macc = mock.Mock(accounts=mock.Mock(return_value=None), codex_resets=mock.Mock(return_value=[
            {"account": "a@b.c", "known": True, "count": 2, "until": future, "available": 1, "expired": 1}]))
        h = q.line(self.now)
        self.assertIn("重置卡 1 张", h)
        self.assertIn("1 张已过期", h)

    def test_codex_resets_account_masked(self):
        self.rollout({"primary": {"used_percent": 10.0, "window_minutes": 10080, "resets_at": self.now + 86400}})
        q.macc = mock.Mock(accounts=mock.Mock(return_value=None), codex_resets=mock.Mock(return_value=[
            {"account": "user@example.com", "known": True, "count": 1, "until": None, "available": None, "expired": None},
            {"account": "p@q.r", "known": True, "count": 1, "until": None, "available": None, "expired": None}]))
        h = q.line(self.now)
        self.assertIn("use***", h)
        self.assertNotIn("user@example.com", h)

    def test_agy_card_rows(self):
        q.agy_quota = mock.Mock(current=mock.Mock(return_value={
            "age": 60, "stale": False, "at": self.now,
            "groups": {"gemini": {"five_hour": {"remaining": 87.2, "used": 12.8, "resets_at": self.now + 14940},
                                  "weekly": {"remaining": 94.9, "used": 5.1, "resets_at": self.now + 601740}},
                       "claude_gpt": {"five_hour": {"remaining": 100.0, "used": 0.0, "resets_at": None},
                                      "weekly": {"remaining": 64.0, "used": 36.0, "resets_at": None}},
                       "argon": {"weekly": {"remaining": 100.0, "used": 0.0, "resets_at": None}}}}))
        h = q.line(self.now)
        self.assertIn("Antigravity", h)
        self.assertIn("Gemini 5 小时 已用 <b class=\"g\">12.8%</b>", h)
        self.assertIn("Gemini 本周 已用 <b class=\"g\">5.1%</b>", h)
        self.assertIn("Claude/GPT 本周 已用 <b class=\"g\">36%</b>", h)
        self.assertIn("Argon 本周 已用", h)
        self.assertIn("重置", h)
        self.assertEqual(q.snapshot(self.now)["agy"]["age"], 60)

    def test_agy_card_unknown_and_stale(self):
        self.assertEqual(q.line(self.now).count("Antigravity"), 0)   # 没有 agy 数据就不画这张卡
        q.agy_quota = mock.Mock(current=mock.Mock(return_value={"age": 9000, "stale": True, "at": self.now - 9000,
                                                               "groups": {"gemini": {"weekly": {"remaining": 1.0, "used": 99.0,
                                                                                               "resets_at": None}}}}))
        h = q.line(self.now + 20)   # 绕开 15 秒快照缓存
        self.assertIn("Antigravity", h)
        self.assertIn('class="qc st"', h)
        self.assertIn("的数", h)

    def test_snapshot_has_new_keys(self):
        self.wb.data = wbq()
        q.macc = mock.Mock(accounts=mock.Mock(return_value={"total": 7, "enabled": 3}), codex_resets=mock.Mock(return_value=[]))
        d = q.snapshot(self.now)
        self.assertEqual(d["wb_accounts"]["total"], 7)
        self.assertEqual(d["codex_resets"], [])

    def test_workbuddy_card_delegates_counts(self):
        self.wb.data = wbq(accounts=[{"account": "a@x", "remaining": 350, "total": 500, "used": 150},
                                     {"account": "b@x", "remaining": 100, "total": 200, "used": 100}])
        q.macc = mock.Mock(accounts=mock.Mock(return_value={
            "total": 7, "enabled": 3,
            "domestic": {"total": 6, "enabled": 2, "lapsed": 0},
            "intl": {"total": 1, "enabled": 1, "lapsed": 0},
            "codex": {"total": 2, "enabled": 0, "lapsed": 1}}), codex_resets=mock.Mock(return_value=[]))
        h = q.line(self.now)
        self.assertIn("共 7 个号", h)
        self.assertIn("启用 3 个", h)
        self.assertIn("已用 30%", h)
        self.assertIn("350/500", h)
        self.assertIn("2/7 个号读到额度", h)


    def test_codex_card_always_has_resets_row(self):
        self.rollout({"primary": {"used_percent": 10.0, "window_minutes": 10080, "resets_at": self.now + 86400}})
        q.macc = mock.Mock(accounts=mock.Mock(return_value=None), codex_resets=mock.Mock(return_value=None))
        self.assertIn("重置卡未知", q.line(self.now))   # 读不到来源也要明确未知，不静默省略

    def test_codex_card_marks_stale_resets(self):
        self.rollout({"primary": {"used_percent": 10.0, "window_minutes": 10080, "resets_at": self.now + 86400}})
        q.macc = mock.Mock(accounts=mock.Mock(return_value=None), codex_resets=mock.Mock(return_value=[
            {"account": "a@b.c", "known": True, "count": 2, "until": "2026-12-01T22:34:05Z",
             "available": 2, "expired": 0, "read_at_ts": self.now - 9 * 86400}]))
        h = q.line(self.now)
        self.assertIn("重置卡读数过期", h)

    def test_weekly_time_track_renders_pace_and_skips_missing_reset(self):
        # 周期 7 天，还剩 3.5 天（已过 50%）
        half = self.now + 3.5 * 86400
        steady = q._track("本周", 40, q._elapsed(half, self.now))
        fast = q._track("本周", 65, q._elapsed(half, self.now))
        high = q._track("本周", 85, q._elapsed(half, self.now))
        self.assertIn('class="qbar-u g" style="width:40%"', steady)
        self.assertIn('class="qbar-m" style="left:50%"', steady)
        self.assertIn("时间已过 50% · 节奏稳", steady)
        self.assertIn('class="qbar-u o" style="width:65%"', fast)
        self.assertIn("时间已过 50% · 偏快", fast)
        self.assertIn('class="qbar-u r" style="width:85%"', high)
        self.assertIsNone(q._elapsed(None, self.now))
        self.assertIsNone(q._elapsed(self.now + 10 * 86400, self.now))
        self.assertEqual(q._elapsed(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(half)), self.now), 50.0)
        self.assertEqual(q._track("本周", 50, None), "")
        # Codex 周卡带轨道，5 小时不画轨道
        self.rollout({"primary": {"used_percent": 30.0, "window_minutes": 300, "resets_at": self.now + 3600},
                      "secondary": {"used_percent": 52.0, "window_minutes": 10080, "resets_at": half}})
        h = q.line(self.now)
        self.assertEqual(h.count('class="qbar"'), 1)
        self.assertIn("时间已过 50% · 节奏稳", h)


if __name__ == "__main__":
    unittest.main()
