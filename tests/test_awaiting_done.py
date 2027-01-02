"""「在等你」划掉一件：清单、状态文件、接口、手机推送判重。全部用临时目录，不碰真实会话。"""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import board_status as bs
import tower_app.features.web.chat.mirror_awaiting as mirror_awaiting
from tower_plugins.notify import mirror_bark_event as ev
from tower_app.features.web.chat import awaiting_done as ad

SID = "s-1"
TWO = "干完了。\n\nAWAITING:\n1. 你拍 上线：可以（建议）/先不上\n2. 你做：手机刷新看看"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "board-status"
        env = mock.patch.dict(os.environ, {"TOWER_BOARD_STATUS_DIR": str(self.dir), "TOWER_AW_DONE": str(Path(tmp.name) / "aw-done.json")})
        env.start()
        self.addCleanup(env.stop)

    def say(self, text):
        """会话收尾说了一段话，照三家共用的写法落状态文件。"""
        try:
            st = self.status()
        except FileNotFoundError:
            st = bs.blank()
        bs.note_text(st, text)
        bs.note_state(st, text)
        bs.save(self.dir, SID, st)
        return self.status()

    def status(self):
        return json.loads((self.dir / f"{SID}.json").read_text(encoding="utf-8"))

    def tick(self, text, on=True):
        code, body = ad.post({"id": "p", "sid": SID}, {"key": ad.key(text), "on": on})
        self.assertEqual(code, 200)
        return json.loads(body)["done"]


class LoadTest(Base):
    def test_status_module_loads_and_filters_without_scripts_on_path(self):
        """每晚测试逐个模块单独跑：按路径载入 board_status，脚本目录不在导入路径里也要能导入、能过滤。"""
        self.say(TWO)
        self.tick("2. 你做：手机刷新看看")
        code = """import importlib.util, json, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("bs_alone", sys.argv[1])
bs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bs)
st = bs.blank()
bs.note_text(st, sys.argv[2])
bs.save(bs.status_dir(), "s-1", st)
print(json.dumps(json.loads((bs.status_dir() / "s-1.json").read_text())["awaiting_items"]))"""
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        r = subprocess.run([sys.executable, "-c", code, str(Path(bs.__file__).resolve()), TWO], cwd=self.dir, env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        self.assertEqual(json.loads(r.stdout), ["你拍 上线：可以（建议）/先不上"])

    def test_done_file_sits_beside_the_status_folder(self):
        for env in ({}, {"TOWER_BOARD_STATUS_DIR": str(self.dir)}):
            with mock.patch.dict(os.environ, env):
                for name in {"TOWER_AW_DONE", "TOWER_BOARD_STATUS_DIR"} - set(env):
                    os.environ.pop(name, None)
                self.assertEqual(ad.path(), bs.status_dir().parent / "aw-done.json")


class StatusTest(Base):
    def test_tick_removes_only_that_item_and_undo_restores(self):
        before = self.say(TWO)
        self.tick("2. 你做：手机刷新看看")
        st = self.status()
        self.assertEqual((st["awaiting_items"], st["awaiting"], st["state"]), (["你拍 上线：可以（建议）/先不上"], "你拍 上线：可以（建议）/先不上", "等用户"))
        self.assertEqual(self.tick("你做：手机刷新看看", on=False), [])
        self.assertEqual({k: v for k, v in self.status().items()}, before)

    def test_all_ticked_is_no_longer_waiting_for_the_user(self):
        self.say(TWO)
        self.tick("你拍 上线：可以（建议）/先不上")
        self.tick("你做：手机刷新看看")
        st = self.status()
        self.assertEqual((st["awaiting_items"], st["awaiting"], st["state"]), ([], "", "完成"))
        self.tick("你做：手机刷新看看", on=False)
        self.assertEqual((self.status()["awaiting"], self.status()["state"]), ("你做：手机刷新看看", "等用户"))

    def test_same_words_next_turn_stay_hidden_but_new_words_show(self):
        self.say(TWO)
        self.tick("你做：手机刷新看看")
        st = self.say("AWAITING:\n1. 你做：手机刷新看看\n2. 你拍 颜色：红/蓝")
        self.assertEqual(st["awaiting_items"], ["你拍 颜色：红/蓝"])
        self.assertEqual(self.say("AWAITING:\n1. 你做：手机刷新看看第二版")["awaiting_items"], ["你做：手机刷新看看第二版"])

    def test_asked_again_after_a_turn_without_it_shows_again(self):
        for between in ("AWAITING: 无", "AWAITING:\n1. 你拍 颜色：红/蓝"):
            self.say(TWO)
            self.tick("你做：手机刷新看看")
            self.say(between)
            self.assertIn("你做：手机刷新看看", self.say(TWO)["awaiting_items"], between)

    def test_mid_turn_chatter_does_not_expire_the_tick(self):
        self.say(TWO)
        self.tick("你做：手机刷新看看")
        self.say("我先看一下日志。")
        self.assertEqual(self.say(TWO)["awaiting_items"], ["你拍 上线：可以（建议）/先不上"])

    def test_waiting_since_is_kept_when_the_same_list_repeats(self):
        st = self.say(TWO)
        self.tick("你做：手机刷新看看")
        with mock.patch.object(bs, "local_iso", return_value="2030-01-01T00:00:00"):
            self.assertEqual(self.say(TWO)["awaiting_at"], st["awaiting_at"])

    def test_untouched_session_gets_no_extra_fields(self):
        self.assertFalse({"awaiting_raw", "_closing"} & set(self.say(TWO)))
        self.assertFalse(ad.path().exists())

    def test_items_written_on_one_line(self):
        self.say("AWAITING: 1. 批方案 2. 给资料")
        self.tick("1. 批方案")
        self.assertEqual(self.status()["awaiting_items"], ["2. 给资料"])

    def test_session_without_status_file_only_keeps_the_list(self):
        self.assertEqual(self.tick("批方案"), [ad.key("批方案")])
        self.assertFalse(self.dir.exists())

    def test_expired_marks_are_ignored(self):
        self.tick("批方案")
        with mock.patch.object(ad.time, "time", return_value=ad.time.time() + ad.TTL + 1):
            self.assertEqual(ad.marks(SID), set())


class PageTest(Base):
    def test_card_key_matches_the_status_file_key(self):
        self.assertIn(f'<li data-ak="{ad.key("你做：手机刷新看看")}">', mirror_awaiting.chat_cards("1. 你拍 上线\n2. 你做：手机刷新看看"))
        noted = mirror_awaiting.chat_cards("1. 你拍 上线\n   方案甲：快\n2. 等客户回复")
        self.assertEqual(noted.count("data-ak"), 1)  # 在等别人的那条不带

    def test_single_item_card_carries_the_key_too(self):
        self.assertIn(f'<span data-ak="{ad.key("你做：手机刷新看看")}">', mirror_awaiting.chat_cards("1. 你做：手机刷新看看"))
        self.assertNotIn("data-ak", mirror_awaiting.chat_cards("1. 等客户回复"))

    def test_background_sweep_expires_marks_without_opening_the_page(self):
        """Codex 没有状态文件、收尾整段没写 AWAITING 的，都靠后台轮询作废。"""
        k, listed = ad.key("批方案"), "AWAITING:\n1. 批方案\n2. 看图"
        def sweep(status, text):
            self.tick("批方案")
            ad.sweep([{"sid": SID, "status": status}], lambda pane: text)
            return ad.marks(SID)
        self.assertEqual(sweep("空闲", listed), {k})
        self.assertEqual(sweep("在跑", "我先看看"), {k})
        self.assertEqual(sweep("等确认", "我先看看"), {k})
        self.assertEqual(sweep("空闲", ""), {k})  # 正文读不到：不动
        self.assertEqual(sweep("空闲", "弄好了。\n\nAWAITING: 无"), set())
        self.assertEqual(sweep("做完", "弄好了。"), set())

    def test_sweep_reads_nothing_for_sessions_never_ticked(self):
        ad.sweep([{"sid": "s-2", "status": "空闲"}], lambda pane: self.fail("没划过东西的会话不该读正文"))

    def test_tick_does_not_write_back_over_a_newer_turn(self):
        """点按钮那一瞬会话刚好写了新一轮：用新内容过滤，不拿旧的盖回去。"""
        self.say(TWO)
        real, raced = ad.json.loads, []
        def loads(text, *a, **k):
            got = real(text, *a, **k)
            if isinstance(got, dict) and "awaiting_items" in got and not raced:
                raced.append(1)
                self.say("AWAITING:\n1. 你做：手机刷新看看\n2. 你拍 颜色：红/蓝")
            return got
        with mock.patch.object(ad.json, "loads", loads):
            self.tick("你做：手机刷新看看")
        self.assertEqual(self.status()["awaiting_items"], ["你拍 颜色：红/蓝"])

    def test_post_rejects_bad_input(self):
        pane, good = {"id": "p", "sid": SID}, ad.key("批方案")
        for body in (None, {}, {"key": good}, {"key": "../../etc", "on": True}, {"key": good, "on": 1}, {"key": good, "on": True, "x": 1}):
            self.assertEqual(ad.post(pane, body)[0], 400, body)
        self.assertEqual(ad.post(None, {"key": good, "on": True})[0], 404)
        self.assertFalse(ad.path().exists())

    def test_guests_cannot_tick(self):
        from tower_plugins.share import guest_feed, sandbox_proxy
        self.assertIn("aw-done", sandbox_proxy.KNOWN_ACTS - sandbox_proxy.DIRECT_ACTS)
        self.assertIn("awdone", guest_feed.FEED_DENY)


class BarkTest(Base):
    def test_ticking_one_does_not_push_again_and_ticking_all_goes_quiet(self):
        self.say(TWO)
        pane = {"id": "p", "sid": SID, "name": "#1 甲", "status": "已停"}
        with mock.patch.object(ev, "turn_text", return_value=(TWO, TWO)):
            first = ev.pick(pane)
            self.tick("你做：手机刷新看看")
            second = ev.pick(pane)
            self.assertEqual(first.fp, second.fp)
            self.assertNotIn("手机刷新", second.body)
            self.tick("你拍 上线：可以（建议）/先不上")
            self.assertIsNone(ev.pick(pane))


    def test_line_with_everything_ticked(self):
        """整条线：有后台任务的不再叫（每次后台唤醒都不推）；没有后台任务的只当「做完了」，同一轮不重复。"""
        from tower_plugins.notify import mirror_bark_line as bl
        def rest(line, stamp):
            pane = {"id": "p", "sid": SID, "line": line}
            with mock.patch.object(bl, "_awaiting", return_value=["你做：看看"]), mock.patch.object(bl, "_stamp", return_value=stamp), \
                 mock.patch.object(bl.live, "busy", return_value=False), mock.patch.object(bl.live, "asked_at", return_value="t0"):
                return bl._resting(pane, [pane], {"since_wall": 0, "bg_last": 1}, 10 ** 10)
        asked, _ = rest("you", "r1")
        self.assertEqual(rest("shell", "r1")[1].fp, rest("shell", "r2")[1].fp)
        self.tick("你做：看看")
        done, same = rest("you", "r1")
        self.assertEqual((done.fp, done.body, same), (asked.fp, "做完了，点开看结果", None))
        self.assertEqual((rest("shell", "r2"), rest("shell", "r3")), (None, None))

    def test_marked_up_item_stays_ticked_through_the_real_reader(self):
        """条目带加粗、代码，前一件的说明还带列点：页面按原文认，后台按去掉记号的正文认，两边得是同一件，不能过几秒弹回来。"""
        item = "你做：12-27 前执行 `claude auth login`，**别漏** __这步__"
        text = f"弄好了。\n\nAWAITING:\n1. 你拍 颜色：红/蓝\n   - 红：醒目\n   * 蓝：耐看\n2. {item}"
        path = self.dir.parent / "t.jsonl"
        path.write_text(json.dumps({"type": "assistant", "uuid": "u1", "timestamp": "2026-01-01T00:00:00Z", "message": {
            "role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}}, ensure_ascii=False) + "\n", encoding="utf-8")
        pane = {"id": "md", "sid": SID, "name": "#1 甲", "status": "空闲", "line_task": True}
        page_key = re.findall(r'data-ak="([0-9a-f]{12})"', mirror_awaiting.chat_cards(text.split("AWAITING:\n")[1]))[1]
        with mock.patch.object(ev.tr, "transcript_path", return_value=str(path)):
            self.assertNotEqual(ev.turn_text(pane)[0], text)  # 真的去掉过记号，这条测试才有意义
            self.assertEqual(ad.post(pane, {"key": page_key, "on": True})[0], 200)
            ad.sweep([pane], lambda p: ev.turn_text(p)[0])
            self.assertEqual(ad.marks(SID), {page_key})
            with mock.patch.object(ev, "status_of", return_value=None):
                self.assertIn("颜色", ev.pick(pane).body)
                self.assertNotIn("auth login", ev.pick(pane).body)

    def test_session_without_status_file_follows_the_ticks_too(self):
        pane = {"id": "p", "sid": SID, "name": "#1 甲", "status": "已停"}
        with mock.patch.object(ev, "turn_text", return_value=(TWO, TWO)), mock.patch.object(ev, "status_of", return_value=None):
            first = ev.pick(pane)
            self.tick("你做：手机刷新看看")
            second = ev.pick(pane)
            self.assertEqual((first.fp, "手机刷新" in second.body), (second.fp, False))
            self.tick("你拍 上线：可以（建议）/先不上")
            self.assertIsNone(ev.pick(pane))


if __name__ == "__main__":
    unittest.main()
