"""line_status 单测：整条线（组长+执行者）按 herdr 真实状态判定，AWAITING 不参与；防抖、后台任务、同 tab 兜底。"""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.home.line_status as ls  # noqa: E402


def pane(pid, status="空闲", name=None, owner=None, tab="t1", agent="claude"):
    return {"id": pid, "name": name or pid, "status": status, "owner": owner, "workspace_id": "w1", "tab_id": tab,
            "agent": agent, "color": "#000"}


def run(groups, tasks, now, bg=None):
    return ls.annotate(groups, tasks, now=now, bg=bg or (lambda p: {}))


class TestLine(unittest.TestCase):
    def setUp(self):
        ls.reset()

    def test_leader_waits_executor_is_run(self):
        g = [("s", [pane("L", "做完", "#1 x"), pane("C", "在跑", "x-codex", owner="L", tab="t2")])]
        out = run(g, {"L": {}}, 0)
        self.assertEqual(out["L"], "run")
        self.assertEqual(out["C"], "run")

    def test_blocked_any_member_is_old_immediately(self):
        g = [("s", [pane("L", "空闲", "#1 x"), pane("C", "等确认", "c", owner="L")])]
        self.assertEqual(run(g, {"L": {}}, 0)["L"], "old")

    def test_stopped_is_you_after_handoff_gap(self):
        g = [("s", [pane("L", "做完", "#1 x"), pane("C", "空闲", "c", owner="L")])]
        self.assertEqual(run(g, {"L": {}}, 0)["L"], "run")  # 交接空档几秒内不闪
        self.assertEqual(run(g, {"L": {}}, 5)["L"], "you")  # 停满 5 秒就算，不再等一分钟

    def test_handoff_to_executor_never_flickers(self):
        lead_done = [("s", [pane("L", "做完", "#1 x"), pane("C", "空闲", "c", owner="L")])]
        exec_runs = [("s", [pane("L", "做完", "#1 x"), pane("C", "在跑", "c", owner="L")])]
        self.assertEqual(run(lead_done, {"L": {}}, 0)["L"], "run")  # 组长刚派完，执行者还没起
        self.assertEqual(run(exec_runs, {"L": {}}, 2)["L"], "run")

    def test_restart_work_resets_since(self):
        stop = [("s", [pane("L", "做完", "#1 x")])]
        go = [("s", [pane("L", "在跑", "#1 x")])]
        run(stop, {"L": {}}, 0)
        self.assertEqual(run(go, {"L": {}}, 30)["L"], "run")
        self.assertEqual(run(stop, {"L": {}}, 70)["L"], "run")  # 再次停下重新计
        self.assertEqual(run(stop, {"L": {}}, 75)["L"], "you")
        self.assertEqual(ls.info("L")["since"], 70)

    def test_resident_stopped_is_idle(self):
        g = [("s", [pane("R", "空闲", "部署台")])]
        run(g, {}, 0)
        self.assertEqual(run(g, {}, 999)["R"], "idle")

    def test_same_tab_fallback_without_registration(self):
        g = [("s", [pane("L", "做完", "#1 x"), pane("C", "在跑", "x-codex", agent="codex")])]
        self.assertEqual(run(g, {"L": {}}, 0)["L"], "run")

    def test_same_tab_two_ledger_lines_no_fallback(self):
        g = [("s", [pane("L", "做完", "#1 x"), pane("M", "做完", "#2 y"), pane("C", "在跑", "c")])]
        run(g, {"L": {}, "M": {}}, 0)
        out = run(g, {"L": {}, "M": {}}, 61)
        self.assertEqual((out["L"], out["M"]), ("you", "you"))

    def test_background_agent_is_run(self):
        g = [("s", [pane("L", "做完", "#1 x")])]
        bg = lambda p: {"shells": 0, "agents": 1}
        run(g, {"L": {}}, 0, bg)
        self.assertEqual(run(g, {"L": {}}, 900, bg)["L"], "run")

    def test_background_agent_capped_when_stuck(self):  # 后台子代理永不回通知：超上限后别让整条线一直绿
        g = [("s", [pane("L", "做完", "#1 x")])]
        bg = lambda p: {"shells": 0, "agents": 1, "agent_since": time.time() - ls.AGENT_CAP - 60}
        run(g, {"L": {}}, 0, bg)
        self.assertEqual(run(g, {"L": {}}, 70, bg)["L"], "you")
        self.assertTrue(ls.info("L")["agent_min"] >= ls.AGENT_CAP // 60)

    def test_shell_only_is_blue_background_running_and_marks_owner(self):
        # 只剩后台指令（不满 10 分钟）：仍归「在跑」档，但颜色/文字改蓝「后台运行中」；只给持有指令的成员打 own_bg
        g = [("s", [pane("L", "做完", "#1 x"), pane("A", "做完", "a", owner="L"), pane("B", "做完", "b", owner="L")])]
        out = run(g, {"L": {}}, 0, lambda p: {"shells": 1 if p["id"] == "B" else 0, "agents": 0})
        self.assertEqual(out["L"], "run")
        for p in g[0][1]:
            self.assertEqual((p["line_bg"], p["line_label"], p["color"]), ("shell", "后台运行中", "var(--oth)"))
        self.assertEqual({p["id"]: p.get("own_bg") for p in g[0][1]}, {"L": None, "A": None, "B": True})

    def test_working_member_or_bg_agent_stays_green(self):
        g = [("s", [pane("L", "做完", "#1 x"), pane("C", "在跑", "c", owner="L")])]
        run(g, {"L": {}}, 0, lambda p: {"shells": 1, "agents": 0})
        self.assertEqual((g[0][1][0].get("line_bg"), g[0][1][0]["color"], g[0][1][0]["line_label"]), (None, "var(--run)", "在跑"))
        g = [("s", [pane("L", "做完", "#1 x")])]
        run(g, {"L": {}}, 0, lambda p: {"shells": 1, "agents": 1})
        self.assertEqual((g[0][1][0].get("line_bg"), g[0][1][0]["color"]), (None, "var(--run)"))

    def test_long_shell_yields_to_reply_then_returns_to_blue_until_done(self):
        p = pane("L", "做完", "#1 x")
        g = [("s", [p])]
        pending = {"shells": 2, "shell_since": time.time() - 12000}

        def color(t):
            run(g, {"L": {}}, t, lambda _: pending)
            return p["color"]
        self.assertEqual(color(0), "var(--oth)")
        self.assertEqual(ls.waitlist(g), [])
        p["status"] = "在跑"
        self.assertEqual(color(1), "var(--run)")
        p["status"] = "做完"
        pending["shells"] = 1
        self.assertEqual(color(2), "var(--oth)")
        pending.clear()
        color(3)
        self.assertEqual(color(3 + ls.HANDOFF), "var(--you)")

    def test_monitor_alone_is_blue_without_shell_reminder(self):
        # 只有 Monitor：线照样蓝，但不产生「后台指令跑了多久」的提醒（Monitor 到点自收）
        g = [("s", [pane("L", "做完", "#1 x")])]
        n = {"shells": 1, "monitors": 1, "shell_since": time.time() - 7200}
        self.assertEqual(run(g, {"L": {}}, 0, lambda _: n)["L"], "run")
        self.assertEqual(g[0][1][0]["color"], "var(--oth)")
        self.assertNotIn("shell_min", ls.info("L"))
        self.assertEqual(ls.waitlist(g), [])  # 还在蓝，不进「待你指示」列表

    def test_mixed_monitor_and_shell_times_only_real_shell(self):
        # 混合：shells 含 Monitor（2），monitors 1；提醒按真实指令那次的起点算
        g = [("s", [pane("L", "做完", "#1 x")])]
        since = time.time() - 900
        n = {"shells": 2, "monitors": 1, "shell_since": since}
        run(g, {"L": {}}, 0, lambda _: n)
        self.assertEqual(ls.info("L")["monitors"], 1)
        self.assertEqual(ls.info("L")["shell_key"], since)
        self.assertTrue(ls.info("L")["shell_min"] >= 14)

    def test_monitor_plus_real_shell_counts_as_shell(self):
        # 真实指令+监视器同时存在时仍按指令计时（不被 monitors 剔成 0）
        g = [("s", [pane("L", "做完", "#1 x")])]
        n = {"shells": 2, "monitors": 1, "shell_since": time.time() - 700}
        run(g, {"L": {}}, 0, lambda _: n)
        self.assertIn("shell_min", ls.info("L"))

    def test_info_tells_when_the_newest_task_started(self):
        now = time.time()
        for n, line in (({"shells": 1, "shell_since": now - 9000, "last": now - 60}, "run"), ({"agents": 1, "agent_since": now - 60, "last": now - 60}, "run"),
                        ({"agents": 1, "agent_since": now - 2400, "last": now - 2400}, "you")):
            with self.subTest(n=n):
                ls.reset()
                g = [("s", [pane("L", "做完", "#1 x")])]
                run(g, {"L": {}}, 0, lambda _: n)
                self.assertEqual(run(g, {"L": {}}, 10, lambda _: n)["L"], line)
                self.assertEqual(ls.info("L")["bg_last"], n["last"])

    def test_color_and_label_written_on_pane(self):
        g = [("s", [pane("L", "在跑", "#1 x")])]
        run(g, {"L": {}}, 0)
        p = g[0][1][0]
        self.assertEqual((p["line"], p["color"]), ("run", "var(--run)"))

    def test_title_keeps_line_color_while_sidebar_uses_own(self):
        import re
        import tower_app.features.web.home.mirror_list as listing
        g = [("s", [pane("L", "做完", "#1 x"), pane("C", "在跑", "c", owner="L")])]
        run(g, {"L": {}}, 0)
        title = listing.indicator(g[0][1][0])
        side = listing.side(g, "L", [])
        dot = re.search(r'<span class="dot"[^>]*>', side).group()
        self.assertEqual(title, ("var(--run)", "在跑"))  # 标题/看板/通知仍看整条线
        self.assertIn("background:var(--idle)", dot)  # 列表行点看本人：父会话自己没在跑就灰

    def test_awaiting_text_ignored(self):
        # 台账写没写「等你拍板」都不影响：执行者在跑就是在跑，全停就是待你指示
        busy = [("s", [pane("L", "做完", "#1 x"), pane("C", "在跑", "c", owner="L")])]
        self.assertEqual(run(busy, {"L": {"awaiting": "用户批方案"}}, 0)["L"], "run")
        idle = [("s", [pane("L", "做完", "#1 x"), pane("C", "空闲", "c", owner="L")])]
        run(idle, {"L": {}}, 1)
        self.assertEqual(run(idle, {"L": {}}, 6)["L"], "you")

    def test_line_owned_by_resident_stays_own_line(self):
        g = [("s", [pane("H", "空闲", "部署台", tab="t0"), pane("L1", "做完", "#1 x", owner="H"),
                    pane("L2", "在跑", "#2 y", owner="H", tab="t2")])]
        tasks = {"L1": {}, "L2": {}}
        run(g, tasks, 0)
        out = run(g, tasks, 61)
        self.assertEqual((out["H"], out["L1"], out["L2"]), ("idle", "you", "run"))


class TestWaitlist(unittest.TestCase):
    def setUp(self):
        ls.reset()

    def test_lists_you_and_old_lines_with_jump_target(self):
        g = [("s", [pane("L", "做完", "#1 x"), pane("M", "空闲", "#2 y", tab="t2"),
                    pane("C", "等确认", "c", owner="M", tab="t2"), pane("N", "在跑", "#3 z", tab="t3"),
                    pane("R", "空闲", "部署台", tab="t4")])]
        tasks = {"L": {}, "M": {}, "N": {}}
        run(g, tasks, 0)
        run(g, tasks, 61)
        rows = ls.waitlist(g, now=61)
        self.assertEqual([(r["line"], r["target"]) for r in rows], [("old", "C"), ("you", "L")])
        self.assertEqual(rows[1]["name"], "#1 x")

    def test_cold_start_stopped_lines_skip_handoff_wait(self):
        ls.reset()
        ls._boot[0] = True  # 模拟 8792 刚重启
        g = [("s", [pane("L", "做完", "#1 x")])]
        self.assertEqual(ls.annotate(g, {"L": {}}, now=0)["L"], "you")  # 重启后已停着的不先绿 5 秒
        g2 = [("s", [pane("L", "做完", "#1 x"), pane("N", "做完", "#2 y", tab="t2")])]
        self.assertEqual(ls.annotate(g2, {"L": {}, "N": {}}, now=1)["N"], "run")  # 之后新停的照常等交接空档

    def test_blocked_row_goes_to_top_of_urgent_layer(self):
        g = [("s", [pane("A", "做完", "#1 a", tab="t1"), pane("B", "等确认", "#2 b", tab="t2")])]
        tasks = {"A": {"quadrant": "q1"}, "B": {"quadrant": "q4"}}
        run(g, tasks, 0)
        run(g, tasks, 6)
        self.assertEqual([r["id"] for r in ls.waitlist(g, now=6)], ["B", "A"])  # 标了稍后的弹框也排最前

    def test_work_before_personal_within_layer(self):
        g = [("s", [dict(pane("P", "做完", "#1 p", tab="t1"), hub="personal"), dict(pane("W", "做完", "#2 w", tab="t2"), hub="work")])]
        run(g, {"P": {}, "W": {}}, 0)
        run(g, {"P": {}, "W": {}}, 6)
        self.assertEqual([r["id"] for r in ls.waitlist(g, now=6)], ["W", "P"])

    def test_tag_from_ledger_quadrant_sorts_urgent_first(self):
        g = [("s", [pane("A", "做完", "#1 a", tab="t1"), pane("B", "做完", "#2 b", tab="t2"), pane("C", "做完", "#3 c", tab="t3")])]
        tasks = {"A": {"quadrant": "q4"}, "B": {}, "C": {"quadrant": "q1"}}
        run(g, tasks, 0)
        run(g, tasks, 61)
        rows = ls.waitlist(g, now=61)
        self.assertEqual([(r["id"], r["tag"]) for r in rows], [("C", "urgent"), ("B", "normal"), ("A", "later")])


    def test_steward_background_sessions_never_reach_waitlist(self):
        g = [("s", [dict(pane("S", "空闲", "管家后台", tab="t1"), hub="aside"),
                    dict(pane("W", "做完", "#1 w", tab="t2"), hub="work")])]
        run(g, {"W": {}}, 0)
        run(g, {"S": {}, "W": {}}, 0)
        run(g, {"S": {}, "W": {}}, 61)
        rows = ls.waitlist(g, now=61)
        self.assertEqual([r["id"] for r in rows], ["W"])  # 挂了台账但标成 steward 的也不占「待你指示」


if __name__ == "__main__":
    unittest.main()
