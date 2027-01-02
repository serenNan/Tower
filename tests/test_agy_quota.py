"""agy 额度采集（mirror_agy_quota）单测：缓存读取与过期、模型归组取值、采集流程（失败保缓存、finally 关临时 pane），
外加接入面（/quota 卡、会话状态行、上下文圆环、agy card 的 five/seven）。

面板解析本身在 test_agy_quota_parse。herdr 与 agy 全部 mock，不真开 pane、不联网；缓存与日志都指到临时目录。
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_plugins.quota.mirror_agy_quota as aq  # noqa: E402
import tower_plugins.quota.mirror_quota as mirror_quota  # noqa: E402
import tower_app.features.web.chat.mirror_ui_ring as ring  # noqa: E402
from tower_plugins.ai_agy import records as mirror_agy  # noqa: E402
import tower_app.features.web.chat.mirror_status_fill as fill  # noqa: E402
import tower_app.features.web.chat.mirror_status_line as line  # noqa: E402
from tests.test_agy_quota_parse import SAMPLE  # noqa: E402  真面板样本只放一份


def fake_client(pane, screens, calls):
    """herdr 客户端替身：open 给固定 pane，read 依次回放 screens（用完后一直是最后一屏）。"""
    def json_cmd(*args, **kw):
        calls.append(args)
        if args[:2] == ("tab", "create"):
            return {"result": {"tab": {"tab_id": "w9:t1"}, "root_pane": {"pane_id": pane}}}
        return {"result": {}}

    def ok_cmd(*args, **kw):
        calls.append(args)
        return True

    def read(*args, **kw):
        calls.append(args)
        return screens[min(len([c for c in calls if c[:2] == ("pane", "read")]) - 1, len(screens) - 1)]

    return json_cmd, ok_cmd, read


class T(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.now = 1_700_000_000.0
        env = {"TOWER_AGY_QUOTA_FILE": str(self.d / "agy-quota.json"), "TOWER_LOG_DIR": str(self.d)}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        aq.reset()
        self.addCleanup(aq.reset)

    def write_cache(self, groups, mtime=None):
        path = self.d / "agy-quota.json"
        path.write_text(json.dumps({"at": int(mtime or self.now), "groups": groups}), encoding="utf-8")
        if mtime:
            os.utime(path, (mtime, mtime))
        return path

    def run_refresh(self, screens, pane="w9:p1"):
        calls = []
        j, o, r = fake_client(pane, screens, calls)
        with mock.patch.object(aq, "_json", j), mock.patch.object(aq, "_ok", o), \
                mock.patch.object(aq, "_read", r), mock.patch.object(aq, "POLL", 0.0), \
                mock.patch.object(aq, "READY_TIMEOUT", 0.05), mock.patch.object(aq, "USAGE_TIMEOUT", 0.05):
            ok = aq.refresh(self.now)
        return ok, calls


class CacheTest(T):
    def groups(self, remaining=87.2, resets=None, claude_model=True):
        return {"gemini": {"five_hour": {"remaining": remaining, "used": round(100 - remaining, 2), "resets_at": resets},
                           "weekly": {"remaining": 94.9, "used": 5.1, "resets_at": resets}},
                "claude_gpt": {"weekly": {"remaining": 100.0, "used": 0.0, "resets_at": None}},
                "argon": {"weekly": {"remaining": 64.0, "used": 36.0, "resets_at": None}}}

    def test_current_missing_and_broken(self):
        self.assertIsNone(aq.current(self.now))
        (self.d / "agy-quota.json").write_text("{not json", encoding="utf-8")
        self.assertIsNone(aq.current(self.now))
        (self.d / "agy-quota.json").write_text(json.dumps({"at": 1}), encoding="utf-8")
        self.assertIsNone(aq.current(self.now))

    def test_current_age_and_stale(self):
        self.write_cache(self.groups(), mtime=self.now - 60)
        cur = aq.current(self.now)
        self.assertFalse(cur["stale"])
        self.assertAlmostEqual(cur["age"], 60, delta=0.001)
        self.write_cache(self.groups(), mtime=self.now - aq.STALE - 1)
        self.assertTrue(aq.current(self.now)["stale"])

    def test_stale_when_any_reset_passed(self):
        self.write_cache(self.groups(resets=self.now - 5), mtime=self.now - 10)
        self.assertTrue(aq.current(self.now)["stale"])
        self.write_cache(self.groups(resets=self.now + 600), mtime=self.now - 20)   # 换个 mtime，别命中同尺寸缓存
        self.assertFalse(aq.current(self.now)["stale"])

    def test_for_model_shape(self):
        self.write_cache(self.groups(resets=self.now + 600), mtime=self.now - 30)
        got = aq.for_model("gemini-4-neon-low", self.now)
        self.assertEqual(got["group"], "gemini")
        self.assertEqual((got["five_remaining"], got["five_used"]), (87.2, 12.8))
        self.assertEqual((got["seven_remaining"], got["seven_used"]), (94.9, 5.1))
        self.assertEqual(got["five_at"], self.now + 600)
        self.assertAlmostEqual(got["age"], 30, delta=0.001)
        self.assertEqual(aq.for_model("gemini-4-argon-high", self.now)["five_remaining"], None)  # 该组没有 5h
        self.assertIsNone(aq.for_model("", self.now))
        cg = aq.for_model("claude-opus-5-5", self.now)   # 该组只有周额度：5h 为 None，周照给
        self.assertIsNone(cg["five_remaining"])
        self.assertEqual(cg["seven_remaining"], 100.0)

    def test_for_model_none_when_stale_or_absent(self):
        self.write_cache(self.groups(), mtime=self.now - aq.STALE - 5)
        self.assertIsNone(aq.for_model("gemini-4-neon", self.now))
        self.write_cache({"argon": {"weekly": {"remaining": 50.0, "used": 50.0, "resets_at": None}}}, mtime=self.now)
        self.assertIsNone(aq.for_model("gemini-4-neon", self.now))   # 没有这个组


class RefreshTest(T):
    def test_success_writes_cache_and_closes_pane(self):
        ok, calls = self.run_refresh(["agy starting…", SAMPLE])
        self.assertTrue(ok)
        cur = aq.current(self.now)
        self.assertEqual(cur["groups"]["gemini"]["weekly"]["remaining"], 94.9)
        flat = [c for c in calls]
        self.assertIn(("pane", "rename", "w9:p1", aq.LABEL), flat)
        self.assertIn(("pane", "send-text", "w9:p1", "/usage"), flat)
        self.assertIn(("pane", "send-keys", "w9:p1", "Enter"), flat)
        self.assertIn(("pane", "run", "w9:p1", "agy"), flat)
        self.assertIn(("pane", "close", "w9:p1"), flat)             # finally 一定关 pane
        self.assertNotIn(("tab", "close", "w9:t1"), flat)           # 单 pane tab 关 pane 已销毁，不再刷 tab_not_found
        log = (self.d / "agy-quota.log").read_text(encoding="utf-8")
        self.assertIn("step=write", log)
        self.assertNotIn("@", log)                                   # 日志里不写邮箱/账号

    def test_pane_closed_even_when_poll_times_out(self):
        ok, calls = self.run_refresh(["agy starting…", "还在跑"])
        self.assertFalse(ok)
        self.assertIn(("pane", "close", "w9:p1"), calls)
        self.assertIn("step=read", (self.d / "agy-quota.log").read_text(encoding="utf-8"))

    def test_close_retries_and_falls_back_to_tab_close_when_pane_close_fails(self):
        """pane close 失败时发 Ctrl+C 重试并降级 tab close，确保不漏关。"""
        calls = []
        def ok_cmd(*args, **kw):
            calls.append(args)
            return args[:2] == ("tab", "close")
        with mock.patch.object(aq, "_ok", ok_cmd), mock.patch.object(aq, "_json", lambda *a, **kw: None), \
                mock.patch.object(aq.time, "sleep", lambda _: None):
            aq._close("w9:t1", "w9:p1", run="r1")
        self.assertEqual(calls.count(("pane", "close", "w9:p1")), 2)
        self.assertIn(("pane", "send-keys", "w9:p1", "C-c"), calls)
        self.assertIn(("tab", "close", "w9:t1"), calls)

    def test_refresh_cleans_orphan_panes_and_tabs_before_opening_new_one(self):
        """进程被重启/强杀遗留的 agy-quota 孤儿 pane 与 tab，下次采集前自动扫净。"""
        calls = []
        def j(*args, **kw):
            calls.append(args)
            if args[:2] == ("pane", "list"):
                return {"result": {"panes": [
                    {"pane_id": "w9:p_old", "tab_id": "w9:t_old", "label": "agy-quota"},
                    {"pane_id": "w9:p_user", "tab_id": "w9:t_user", "label": "正常会话"},
                ]}}
            if args[:2] == ("tab", "list"):
                return {"result": {"tabs": [
                    {"tab_id": "w9:t_orphan", "label": "agy-quota"},
                    {"tab_id": "w9:t_user", "label": "正常会话"},
                ]}}
            if args[:2] == ("tab", "create"):
                return {"result": {"tab": {"tab_id": "w9:t1"}, "root_pane": {"pane_id": "w9:p1"}}}
            return {"result": {}}
        def o(*args, **kw):
            calls.append(args)
            return True
        screens = ["agy ready", SAMPLE]
        idx = [0]
        def r(*args, **kw):
            out = screens[min(idx[0], len(screens) - 1)]
            idx[0] += 1
            return out
        with mock.patch.object(aq, "_json", j), mock.patch.object(aq, "_ok", o), \
                mock.patch.object(aq, "_read", r), mock.patch.object(aq, "POLL", 0.0):
            self.assertTrue(aq.refresh(self.now))
        self.assertIn(("pane", "close", "w9:p_old"), calls)
        self.assertIn(("tab", "close", "w9:t_orphan"), calls)
        self.assertNotIn(("pane", "close", "w9:p_user"), calls)
        self.assertNotIn(("tab", "close", "w9:t_user"), calls)
        self.assertIn("step=cleanup orphans=2", (self.d / "agy-quota.log").read_text(encoding="utf-8"))

    def test_stop_closes_active_temp_pane_mid_refresh(self):
        """采集进行中触发 stop() 时立刻兜底关掉当前临时 pane。"""
        closed = []
        aq._active = ("w9:t_mid", "w9:p_mid")
        with mock.patch.object(aq, "_close", lambda t, p, run=None: closed.append((t, p))):
            aq.stop()
        self.assertEqual(closed, [("w9:t_mid", "w9:p_mid")])
        self.assertIsNone(aq._active)

    def test_session_discovery_hides_agy_quota_temp_pane(self):
        """左侧会话发现自动过滤 agy-quota 临时采集窗口，绝不污染会话列表。"""
        from tower_app.features.web.home import mirror_session_discovery as disc
        panes = [
            {"pane_id": "w1:p_tmp", "workspace_id": "w1", "label": "agy-quota", "agent": "agy", "agent_status": "idle"},
            {"pane_id": "w1:p_real", "workspace_id": "w1", "label": "正式会话", "agent": "agy", "agent_status": "idle",
             "agent_session": {"value": "sid-real"}},
        ]
        spaces = [{"workspace_id": "w1", "number": 1, "label": "个人"}]
        api = mock.MagicMock()
        api.pb._herdr.side_effect = lambda *a: json.dumps({"result": {"panes": panes} if a[0] == "pane" else {"workspaces": spaces}})
        api.DOT = {"idle": ("var(--idle)", "空闲"), "blocked": ("var(--wait)", "等确认")}
        api.IDLE = ("var(--idle)", "空闲")
        api.appr.waiting_ask.return_value = False
        api.mirror_parent.link.side_effect = lambda attach, ps, gs: gs
        with mock.patch("tower_app.features.sessions.session_wake.list_sleeping", return_value={}), \
                mock.patch("tower_app.features.web.core.mirror_plugins.ask", return_value=None), \
                mock.patch("tower_app.features.web.home.line_status.annotate"), \
                mock.patch("tower_app.features.web.home.mirror_session_discovery._builtin_subs"):
            groups = disc.build(api)
        ids = [r["id"] for _, rows in groups for r in rows]
        self.assertEqual(ids, ["w1:p_real"])

    def test_failure_keeps_old_cache(self):
        self.write_cache({"gemini": {"weekly": {"remaining": 42.0, "used": 58.0, "resets_at": None}}}, mtime=self.now - 60)
        ok, _ = self.run_refresh(["agy starting…", "面板没出来"])
        self.assertFalse(ok)
        self.assertEqual(aq.current(self.now)["groups"]["gemini"]["weekly"]["remaining"], 42.0)

    def test_unparseable_screen_keeps_old_cache(self):
        self.write_cache({"gemini": {"weekly": {"remaining": 42.0, "used": 58.0, "resets_at": None}}}, mtime=self.now - 60)
        ok, _ = self.run_refresh(["Models & Quota", "Models & Quota 但没数字", "Models & Quota % 坏行"])
        self.assertFalse(ok)
        self.assertEqual(aq.current(self.now)["groups"]["gemini"]["weekly"]["remaining"], 42.0)

    def test_open_failure_closes_nothing_and_keeps_cache(self):
        calls = []
        j = lambda *a, **kw: (calls.append(a), {"result": {}})[1]
        with mock.patch.object(aq, "_json", j), mock.patch.object(aq, "_ok", lambda *a, **kw: True):
            self.assertFalse(aq.refresh(self.now))
        self.assertNotIn(("pane", "close", None), calls)

    def test_concurrent_refresh_is_skipped(self):
        path = self.d / "agy-quota.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        import fcntl
        holder = open(str(path) + ".lock", "w")
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)   # 模拟上一轮还在采集
        self.addCleanup(holder.close)
        ok, calls = self.run_refresh([SAMPLE])
        self.assertFalse(ok)
        self.assertEqual([c for c in calls if c[:2] == ("tab", "create")], [])
        self.assertEqual(path.exists(), False)
        self.assertIn("step=lock", (self.d / "agy-quota.log").read_text(encoding="utf-8"))

    def test_start_is_idempotent(self):
        with mock.patch.object(aq.threading, "Thread") as th:
            aq.start()
            aq.start()
        self.assertEqual(th.call_count, 1)
        self.assertTrue(th.return_value.start.called)


class WiringTest(T):
    """接入面：/quota 卡、会话状态行、上下文圆环、agy card。"""

    def setUp(self):
        super().setUp()
        self.real = int(time.time())   # 接入面按真实时钟算 age：取整秒，免得微秒差把 _left 的 ceil 顶到 2h 1m
        self.write_cache({"gemini": {"five_hour": {"remaining": 87.2, "used": 12.8, "resets_at": self.real + 7200},
                                     "weekly": {"remaining": 94.9, "used": 5.1, "resets_at": self.real + 86400}},
                          "claude_gpt": {"weekly": {"remaining": 64.0, "used": 36.0, "resets_at": None}}},
                         mtime=self.real)

    def status(self, runtime="agy"):
        return {"model": None, "effort": None, "five": None, "seven": None,
                "source": "unknown", "runtime": runtime}

    def filled(self, model="gemini-4-neon-low"):
        """走 fill.fill：会话记录只给模型，额度来自 agy 额度缓存。"""
        with mock.patch.object(mirror_agy, "latest",
                               return_value={"model": model, "effort": "medium"}):
            return fill.fill(dict(self.status()), {"agent": "agy"}, "/x")

    def test_status_line_display(self):
        out = self.filled()
        self.assertEqual(line.display(out), [("模型", "Gemini 4 Neon"), ("思考", "medium"),
                                            ("5h", "已用13%"), ("周", "已用5%")])

    def test_status_line_hides_cells_without_quota(self):
        empty = dict(self.status(), model="Gemini 4 Neon", effort="medium")
        self.assertEqual([k for k, _ in line.display(empty)], ["模型", "思考"])   # 不画「未知」额度单元
        os.utime(self.d / "agy-quota.json", (time.time() - aq.STALE - 10,) * 2)  # 缓存过期同样不填
        aq.reset()
        self.assertEqual([k for k, _ in line.display(self.filled())], ["模型", "思考"])

    def test_status_line_claude_unaffected(self):
        st = {"model": "Opus 5.5", "effort": None, "five": {"pct": 13, "kind": "used"},
              "seven": {"pct": 75, "kind": "used"}, "source": "terminal", "runtime": "claude"}
        self.assertEqual([k for k, _ in line.display(st)], ["模型", "思考", "5h", "周"])

    def test_agy_card_carries_quota(self):
        info = {"model": "gemini-4-neon-low", "effort": "low", "used": 1000, "at": self.now, "text": "hi"}
        with mock.patch.object(mirror_agy, "latest", lambda path: info), \
                mock.patch.object(mirror_agy, "_git", lambda path: None):
            c = mirror_agy.card({"agent": "agy"}, "/x", self.real)
        self.assertEqual(c["five"]["pct"], 13)          # 已用取整
        self.assertEqual(c["five"]["left"], "2h")       # 距重置
        self.assertEqual(c["seven"]["pct"], 5)
        self.assertNotIn("balance", c)

    def test_agy_card_without_quota_has_no_keys(self):
        """缓存里没有 argon 组：模型归 argon 时不能编 five/seven。"""
        info = {"model": "gemini-4-argon-high", "effort": "high", "used": 1000, "at": self.now, "text": "hi"}
        with mock.patch.object(mirror_agy, "latest", lambda path: info), \
                mock.patch.object(mirror_agy, "_git", lambda path: None):
            c = mirror_agy.card({"agent": "agy"}, "/x", self.real)
        for key in ("five", "seven", "balance"):
            self.assertNotIn(key, c)

    def ring_js(self, data):
        import shutil
        import subprocess
        if not shutil.which("node"):
            self.skipTest("需要 Node 验证实际 JS")
        script = ("const hooks=[],mounts=[];const document={addEventListener(){}};"
                  "const b={dataset:{},_h:null,set innerHTML(v){this._h=v},get innerHTML(){return this._h}};"
                  "function $(id){return id==='modelbar'?b:null}" + ring.RING_JS
                  + f";modelbar({json.dumps(data)});console.log(JSON.stringify(b.innerHTML))")
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return out.stdout

    def test_modelbar_agy_with_quota(self):
        html = self.ring_js({"model": "Gemini 4 Neon", "effort": "medium", "runtime": "agy",
                             "five": {"pct": 13, "kind": "used"}, "seven": {"pct": 5, "kind": "used"}})
        self.assertIn("5h", html)
        self.assertIn("已用13%", html)
        self.assertIn("周", html)

    def test_modelbar_agy_without_quota(self):
        html = self.ring_js({"model": "Gemini 4 Neon", "effort": "medium", "runtime": "agy",
                             "five": None, "seven": None})
        self.assertIn("Gemini 4 Neon", html)
        self.assertNotIn("5h", html)
        self.assertNotIn("未知</b>", html.replace("Gemini 4 Neon", ""))

    def test_modelbar_claude_unaffected(self):
        html = self.ring_js({"model": "Opus 5.5", "effort": "medium", "runtime": "claude",
                             "five": {"pct": 13, "kind": "used"}, "seven": {"pct": 75, "kind": "used"}})
        self.assertIn("已用13%", html)
        self.assertIn("已用75%", html)


class FastRefreshTest(T):
    def groups(self, resets=None):
        return {"gemini": {"five_hour": {"remaining": 90.0, "used": 10.0, "resets_at": resets},
                           "weekly": {"remaining": 95.0, "used": 5.0, "resets_at": resets}}}

    def test_cadence_constants(self):
        self.assertEqual(aq.EVERY, 30 * 60)
        self.assertEqual(aq.FIRST_DELAY, 10)
        self.assertEqual(aq.CACHE_FRESH, 1500)
        self.assertEqual(aq.ACTIVE_FRESH, 10 * 60)
        self.assertEqual(aq.TRIGGER_COOLDOWN, 3 * 60)

    def test_for_model_triggers_async_when_active_and_past_active_fresh(self):
        self.write_cache(self.groups(resets=self.now + 3600), mtime=self.now - aq.ACTIVE_FRESH - 5)
        with mock.patch("threading.Thread") as th:
            # 未 start() 前不触发后台线程
            got = aq.for_model("gemini-4-neon-medium", self.now)
            self.assertEqual(got["five_used"], 10.0)
            th.assert_not_called()
            # start() 后超过 ACTIVE_FRESH 会异步补采，同时仍立返旧的有效缓存不闪烁
            aq._started = True
            got2 = aq.for_model("gemini-4-neon-medium", self.now)
            self.assertEqual(got2["five_used"], 10.0)
            th.assert_called_once()
            th.return_value.start.assert_called_once_with()
            # 冷却期内与运行中均不重复触发
            aq.for_model("gemini-4-neon-medium", self.now)
            th.assert_called_once()

    def test_trigger_skipped_in_preview_or_when_fresh(self):
        self.write_cache(self.groups(resets=self.now + 3600), mtime=self.now - 30)
        aq._started = True
        with mock.patch("threading.Thread") as th:
            self.assertIsNotNone(aq.for_model("gemini-4-neon-medium", self.now))
            th.assert_not_called()
        self.write_cache(self.groups(resets=self.now + 3600), mtime=self.now - aq.ACTIVE_FRESH - 30)
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"}), mock.patch("threading.Thread") as th:
            aq.for_model("gemini-4-neon-medium", self.now)
            th.assert_not_called()

    def test_round_refreshes_when_reset_passed_even_if_recent(self):
        now = time.time()
        self.write_cache(self.groups(resets=now - 5), mtime=now - 10)
        with mock.patch.object(aq, "refresh") as ref:
            aq._round()
            ref.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
