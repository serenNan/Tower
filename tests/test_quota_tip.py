"""会话里的「额度快用完，建议换工具」：几点用完算得对、只在该提的时候提、换工具只由用户点。"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from tower_plugins.quota import burn, hooks, tip, tip_ui, web

H = 3600
NOW = datetime(2030, 1, 9, 3, 0).timestamp()
AGY = {"id": "w1:p1", "sid": "s1", "agent": "agy"}
CLA = {"id": "w1:p2", "sid": "s2", "agent": "claude"}
TOOLS = [{"key": "agy", "name": "Gemini", "models": [{"id": "claude-opus-5-5", "label": "Claude"}, {"id": "gemini-4-neon", "label": "Gemini Neon"}]},
         {"key": "claude", "name": "Claude", "models": [{"id": "opus", "label": "Opus"}]}]


def steady(used, hours_left):
    """本周匀速用到现在的一份读数。"""
    return {"used": used, "reset": NOW + hours_left * H, "five": 5}


class Burn(unittest.TestCase):
    def test_average_until_samples_fill_a_day(self):
        got = burn.forecast(82.5, NOW + 69 * H, [], NOW)
        self.assertEqual(got["state"], "soon")
        self.assertAlmostEqual((got["empty"] - NOW) / H, 21, delta=0.1)

    def test_recent_burst_counts(self):
        """平均下来够用，但最近一天突然用得猛，也要提。"""
        self.assertEqual(burn.forecast(60, NOW + 48 * H, [], NOW)["state"], "ok")
        points = [[NOW - 24 * H, 15], [NOW, 60]]
        self.assertEqual(burn.forecast(60, NOW + 48 * H, points, NOW)["state"], "soon")

    def test_quiet_night_does_not_mean_free(self):
        points = [[NOW - 6 * H, 82.5], [NOW, 82.5]]
        self.assertIsNotNone(burn.forecast(82.5, NOW + 69 * H, points, NOW)["empty"])
        self.assertLess(burn.forecast(82.5, NOW + 69 * H, points, NOW)["empty"], NOW + 30 * H)

    def test_not_worth_it(self):
        self.assertEqual(burn.forecast(95, NOW + 10 * H, [], NOW)["state"], "ok")       # 撑得到重置
        self.assertEqual(burn.forecast(99, NOW + 3 * H, [], NOW)["state"], "ok")        # 刚用完就重置
        self.assertEqual(burn.forecast(30, NOW + 166 * H, [], NOW)["state"], "ok")      # 本周刚开始，看不准
        self.assertEqual(burn.forecast(50, NOW + 120 * H, [], NOW)["state"], "tight")   # 还有两天，先不吵
        self.assertEqual(burn.forecast(100, NOW + 30 * H, [], NOW)["state"], "gone")
        self.assertIsNone(burn.forecast(50, NOW - 1, [], NOW))
        self.assertIsNone(burn.forecast(50, None, [], NOW))

    def test_samples_restart_when_reading_drops(self):
        points = burn.add([[NOW - 30 * H, 1], [NOW - 2 * H, 50]], NOW, 51)
        self.assertEqual(points, [[NOW - 2 * H, 50], [NOW, 51]])
        self.assertEqual(burn.add(points, NOW + 600, 40), [[NOW + 600, 40]])

    def test_clock_words(self):
        at = lambda d, h, m=0: datetime(2030, 1, d, h, m).timestamp()
        for when, words in ((at(9, 23, 50), "今晚 12 点"), (at(10, 0, 10), "今晚 12 点"), (at(10, 2), "明天凌晨 2 点"), (at(9, 12), "今天中午 12 点"),
                            (at(9, 15), "今天下午 3 点"), (at(9, 20), "今晚 8 点"), (at(9, 0, 20), "今晚 12 点"), (at(10, 21), "明晚 9 点"), (at(13, 0, 21), "1 月 12 日晚上 12 点")):
            self.assertEqual(burn.clock(when, NOW), words)


class Tip(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        env = {k: v for k, v in os.environ.items() if k != "TOWER_PREVIEW"}
        self.enterContext(mock.patch.dict(os.environ, {**env, "TOWER_QUOTA_TIP_FILE": str(self.dir / "tip.json")}, clear=True))
        self.now = {"agy:gemini": steady(82.5, 69), "claude": steady(72, 23)}
        self.enterContext(mock.patch.object(tip, "readings", lambda now: self.now))
        self.asked, self.job = [], None
        self.enterContext(mock.patch.object(tip.plugins, "ask", self.ask))
        tip._cache.update(at=0.0, data=None)
        tip._plans.clear()

    def ask(self, hook, *args, default=None, **_kw):
        self.asked.append((hook, *args))
        if hook == "handover.switch_tools":
            return TOOLS
        if hook == "handover.switch_blocked":
            return self.block
        if hook == "handover.switch":
            return self.reply
        if hook == "handover.switch_status":
            return self.job
        return 200, {}

    reply, block = (202, {"id": "job-1"}), ""

    def info(self, pane=AGY, model="gemini-4-neon", now=NOW):
        tip._cache["data"] = None
        tip._plans.clear()
        return tip.info(pane, lambda _p: model, now)

    def test_says_when_and_who(self):
        got = self.info()
        self.assertEqual(got["title"], "Gemini 约今晚 12 点用完，建议换 Claude")
        self.assertEqual(got["sub"], "1 月 12 日 00:00 才重置；Claude 的余量够用到明天凌晨 2 点重置")
        self.assertEqual(got["to"], {"tool": "claude", "model": "opus", "label": "Opus", "name": "Claude"})
        self.assertEqual([r["warn"] for r in got["rows"]], [True, False])

    def test_hub_gets_the_warning_without_a_dead_button(self):
        self.block = "总管不能一键换"
        got = self.info()
        self.assertIsNone(got["to"])
        self.assertIn("总管不能一键换", got["sub"])

    def test_no_tool_to_switch_to_says_so(self):
        with mock.patch.dict(globals(), TOOLS=[]):
            got = self.info()
        self.assertIsNone(got["to"])
        self.assertIn("没法一键换", got["sub"])

    def test_argon_has_its_own_quota(self):
        self.now["agy:argon"] = steady(85, 69)
        self.assertIn("Gemini Argon", self.info(model="gemini-4-argon")["title"])

    def test_switched_but_old_window_left_is_not_asked_again(self):
        self.job = {"stage": "close_failed", "busy": False, "reason": "", "new_pane": "w1:p9", "can_cancel": False, "can_retry": True}
        tip.switch(AGY, lambda _p: "gemini-4-neon", NOW)
        with mock.patch.object(tip.time, "time", return_value=NOW):
            self.assertEqual(tip.follow("job-1", "drop")[0], 200)
        self.assertIsNone(self.info())
        self.assertIsNotNone(self.info({**AGY, "sid": "s9"}))

    def test_cancel_and_retry(self):
        self.job = {"stage": "failed", "busy": False, "reason": "停住了", "new_pane": "", "can_cancel": True, "can_retry": True}
        tip.switch(AGY, lambda _p: "gemini-4-neon", NOW)
        self.assertTrue(tip.follow("job-1", "retry")[1]["job"]["can_retry"])
        self.assertIn(("handover.switch_retry", "job-1"), self.asked)
        self.assertEqual(tip.follow("job-1", "cancel"), (200, {"ok": True}))
        self.assertEqual(tip.follow("job-1", "status")[0], 404)

    def test_quiet_when_fine(self):
        self.assertIsNone(self.info(CLA))
        self.now["agy:gemini"] = steady(40, 69)
        self.assertIsNone(self.info())
        self.assertIsNone(self.info({**AGY, "agent": "codex"}))
        self.assertIsNone(self.info({**AGY, "sid": ""}))

    def test_claude_side_switches_to_a_gemini_model(self):
        self.now = {"claude": steady(82.5, 69), "agy:gemini": steady(20, 69)}
        self.assertEqual(self.info(CLA)["to"]["model"], "gemini-4-neon")

    def test_other_group_in_agy_is_not_blamed(self):
        self.assertIsNone(self.info(model="claude-opus-5-5"))

    def test_no_better_choice_is_said_plainly(self):
        self.now["claude"] = steady(94, 50)
        got = self.info()
        self.assertIsNone(got["to"])
        self.assertIn("剩得也不多", got["sub"])
        self.now["claude"] = {**steady(72, 23), "five": 96}   # 5 小时额度满了，换过去也用不了
        self.assertIsNone(self.info()["to"])
        self.now["claude"] = steady(90, 10)                     # 撑得到重置，但剩得比现在这家还少
        self.assertIsNone(self.info()["to"])
        del self.now["claude"]
        self.assertIn("没读到", self.info()["sub"])

    def test_used_up_cannot_hand_over(self):
        self.now["agy:gemini"] = steady(100, 69)
        got = self.info()
        self.assertIsNone(got["to"])
        self.assertIn("已用完", got["title"])
        self.assertIn("新开一个 Claude 会话", got["sub"])

    def test_not_now_lasts_this_cycle_for_this_session(self):
        self.info()
        self.assertEqual(tip.hide(AGY, lambda _p: "gemini-4-neon", NOW)[0], 200)
        self.assertIsNone(self.info())
        self.assertIsNotNone(self.info({**AGY, "sid": "s9"}))
        self.now["agy:gemini"] = {"used": 90, "reset": NOW + 69 * H + 7 * 24 * H, "five": 1}
        self.assertIsNotNone(self.info(now=NOW + 5.5 * 24 * H))   # 下一周期重新提

    def test_only_a_click_switches_and_progress_follows(self):
        self.info()
        self.assertFalse([a for a in self.asked if a[0] == "handover.switch"])
        self.job = {"stage": "awaiting_doc", "busy": True, "reason": "", "new_pane": "", "can_cancel": True, "can_retry": False}
        code, got = tip.switch(AGY, lambda _p: "gemini-4-neon", NOW)
        self.assertEqual((code, got["tip"]["job"]["name"]), (200, "Claude"))
        self.assertIn(("handover.switch", "w1:p1", "claude", "opus"), self.asked)
        self.assertTrue(self.info()["job"]["busy"])
        tip.switch(AGY, lambda _p: "gemini-4-neon", NOW)   # 再点一次不会再起一份
        self.assertEqual(len([a for a in self.asked if a[0] == "handover.switch"]), 1)
        self.assertEqual(tip.follow("job-1", "drop")[0], 409)
        self.job = {**self.job, "stage": "failed", "busy": False, "reason": "停住了", "can_cancel": False}
        self.assertEqual(tip.follow("job-1", "status")[1]["job"]["reason"], "停住了")
        self.assertEqual(tip.follow("job-1", "drop")[0], 200)
        self.assertIn("title", self.info())
        self.assertEqual(tip.follow("别人的作业", "cancel")[0], 404)

    def test_refusal_reaches_the_user(self):
        self.reply = (409, {"reason": "这条会话还在跑"})
        self.assertEqual(tip.switch(AGY, lambda _p: "gemini-4-neon", NOW), (409, {"error": "这条会话还在跑"}))
        self.assertIsNone(self.info().get("job"))

    def test_preview_never_switches(self):
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"}):
            self.assertEqual(tip.switch(AGY, lambda _p: "gemini-4-neon", NOW)[0], 409)
        self.assertFalse([a for a in self.asked if a[0] == "handover.switch"])

    def test_samples_kept_within_a_cycle(self):
        tip.sample(NOW)
        self.now["claude"] = {**self.now["claude"], "used": 73}
        tip.sample(NOW + 600)
        self.assertEqual([p[1] for p in tip._load()["points"]["claude"]["list"]], [72, 73])
        self.now["claude"] = {"used": 1, "reset": NOW + 190 * H, "five": 1}
        tip.sample(NOW + 24 * H)
        self.assertEqual([p[1] for p in tip._load()["points"]["claude"]["list"]], [1])

    def test_broken_file_does_not_break_the_page(self):
        (self.dir / "tip.json").write_text("{坏")
        self.assertIsNotNone(self.info())
        with mock.patch.object(tip, "info", side_effect=RuntimeError), mock.patch.object(tip.fail_log, "note"):
            self.assertIsNone(tip.safe_info(AGY, str))

    def test_route_checks_the_body(self):
        class Handler:
            body = {}

            def _json(self, _n):
                return self.body

            def _pane(self, pid, force=False):
                return AGY if pid == "w1:p1" else None

            def reply(self, code, body, _type):
                return code, json.loads(body)
        h = Handler()
        for body, want in (([], 400), ({"action": "hide"}, 400), ({"action": "rm", "pane": "w1:p1"}, 400), ({"action": "hide", "pane": "w9:p9"}, 404), ({"action": "status", "id": "x"}, 404)):
            h.body = body
            self.assertEqual(web.tip_post(h, "", None)[0], want, body)


class Page(unittest.TestCase):
    def test_guest_and_readonly_get_nothing(self):
        self.assertIn("qtBar", hooks.chat_notice(AGY, {}, "t", False))
        self.assertEqual(hooks.chat_notice(AGY, {}, "t", True), "")
        self.assertEqual(hooks.chat_notice({**AGY, "readonly": True}, {}, "t", False), "")
        from tower_plugins.share import guest_feed
        self.assertIn("quota_tip", guest_feed.FEED_DENY)

    @unittest.skipUnless(shutil.which("node"), "没装 node")
    def test_script_parses(self):
        got = subprocess.run(["node", "--check", "-"], input=tip_ui.JS, capture_output=True, text=True)
        self.assertEqual(got.returncode, 0, got.stderr)


if __name__ == "__main__":
    unittest.main()
