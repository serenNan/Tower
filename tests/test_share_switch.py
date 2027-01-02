"""分享中换 AI 工具：交接用选好的工具起新会话、分享改绑、旧对话接在前面、换的过程中客户的话不丢。"""
import json
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests import jsguard
from tests.test_share_sandbox import Base, FakeHandler
from tower_app.features.sessions import session_panes
from tower_app.features.web.core import mirror_plugins as plugins
from tower_app.plugin_api import Refused
import tower_plugins.handover.handover_ack as handover_ack
import tower_plugins.handover.handover_initiate as initiate
import tower_plugins.handover.handover_prompt as handover_prompt
import tower_plugins.handover.handover_runner as runner
import tower_plugins.handover.handover_store as jobs
import tower_plugins.handover.handover_switch as handover_switch
from tower_plugins.share import api, guest_page, guest_status, held, past, sandbox_http as sb, store, switch, trace, ui_modal

TOOLS = [{"key": "claude", "name": "Claude Code", "current": True, "models": []},
         {"key": "codex", "name": "Codex", "current": False, "models": [{"id": "m1", "label": "M1", "efforts": ["medium"], "effort": "medium"}]}]


def rows(msgs):
    """气泡 -> 整份会话记录的条目。"""
    return [(m["id"], re.search(r'class="b (\w+)"', m["html"])[1], re.sub("<[^>]+>", "", m["html"]), m) for m in msgs]


def b(mid, role, text):
    return {"id": mid, "v": "1", "html": f'<div class="b {role}" data-id="{mid}">{text}</div>'}


OLD_MSGS = [b("o1", "me", "核一下报价"), b("o2", "ai", "核过了"), b("o3", "me", past.LEAVE + " x）请你写交接"), b("o4", "ai", "正在写交接书")]
NEW_MSGS = [b("n1", "me", past.ENTER + " x）请先读"), b("n2", "ai", "我先读交接书"), b("n3", "ai", "HANDOVER-ACK g:s:n"), b("nd", "done", "用时 5 秒"), b("n4", "me", "继续"), b("n5", "ai", "好的")]


class Case(Base):
    def setUp(self):
        super().setUp()
        self.job = {"id": "j1", "stage": "launching", "busy": True, "tool": "codex", "reason": "", "old_pane": "w1:p1", "new_pane": "", "can_cancel": False, "can_retry": False}
        self.calls, real = [], plugins.ask

        def ask(hook, *a, **k):
            if hook.startswith("handover."):
                self.calls.append((hook, *a))
            return {"handover.switch_status": lambda: self.job, "handover.switch_tools": lambda: TOOLS, "handover.switch": lambda: (202, {"id": "j1", "state": "awaiting_doc"}),
                    "handover.switch_cancel": lambda: (200, {"id": "j1"}), "handover.switch_retry": lambda: (202, {"id": "j1"})}.get(hook, lambda: real(hook, *a, **k))()
        self.enterContext(mock.patch.object(plugins, "ask", ask))
        trace._cache.clear()
        self.records = {"sid-1": [], "sid-2": []}
        self.enterContext(mock.patch.object(trace, "read", lambda pane, wanted: rows(self.records[pane["sid"]])))
        self.enterContext(mock.patch.object(past, "_draw", lambda pane, items: list(items)))
        self.watch = self.enterContext(mock.patch.object(held, "_watch"))

    def find(self, _pid):
        return self.sess.pane

    def begin(self, **kw):
        share, tok = self.share(**{"style": "std", **kw})
        got = switch.act({"id": share["id"], "action": "start", "tool": "codex", "model": "m1"}, find_pane=self.find)
        self.assertEqual(got[0], 202, got)
        return share, tok

    def move(self, sid="sid-2", pane="w1:p2", **job):
        new = {"id": pane, "agent": "codex", "sid": sid, "status": "空闲", "title": "会话"}
        import tower_app.features.web.chat.mirror_sessions as sess
        with mock.patch.object(sess, "sessions", return_value=[("g", [new])]):
            got = switch.move_session({"id": "j1", "old_pane": "w1:p1", "old_session": "sid-1", "new_pane": pane, "new_session": sid, "runtime": "claude", "new_runtime": "codex", "cwd": "/w", **job})
        self.sess.pane = new
        self.job.update(busy=False, stage="done", new_pane=pane)
        return got

    def fetch(self, tok, sub="/s/m", feed=None):
        h = FakeHandler("GET", f"/share/{tok}{sub}")
        h.feed = {**self.feed, **(feed or {})}
        h._deliver = self.deliver
        sb.handle_get(h, sess=self.sess)
        return h.code, h.wfile.getvalue().decode(errors="replace")


class Bind(Case):
    def test_same_link_follows_to_the_new_session(self):
        share, tok = self.begin(expires_hours=24)
        self.assertEqual(self.move(), {"ok": True, "moved": 1})
        row = store.get_by_token(tok)
        self.assertEqual((row["id"], row["pane_id"], row["session_identity"], row["expires_at"]), (share["id"], "w1:p2", "codex:sid-2", share["expires_at"]))
        self.assertEqual(switch.past(row)[0]["sid"], "sid-1")
        self.assertEqual(self.fetch(tok)[0], 200)
        self.assertEqual(self.move(), {"ok": True, "moved": 0})  # 续跑重来一遍不会再动

    def test_page_head_keeps_the_shares_own_title(self):
        share, _ = self.begin()
        page = '<html><head><title>x</title></head><body><b class="nm"><span class="lt-tx">读取交接文档</span></b><span class="nm">读取交接文档</span></body></html>'
        self.assertIn("读取交接文档", guest_page.build(page, share, "c", "n"))  # 没换过：照原样
        self.move()
        got = guest_page.build(page, store.get_by_id(share["id"]), "c", "n")
        self.assertNotIn("读取交接文档", got)
        self.assertEqual(got.count(">测试会话<"), 3)

    def test_other_sessions_shares_stay(self):
        other, _ = store.create_share("w1:p1", "claude:other", "别的", "readonly", "approve")
        self.begin()
        self.move()
        self.assertEqual(store.get_by_id(other["id"])["session_identity"], "claude:other")

    def test_new_session_not_visible_keeps_the_share(self):
        share, _ = self.begin()
        import tower_app.features.web.chat.mirror_sessions as sess
        with mock.patch.object(sess, "sessions", return_value=[]), mock.patch.object(switch, "FIND_WAIT", 0), self.assertRaises(Refused):
            switch.move_session({"id": "j1", "old_pane": "w1:p1", "old_session": "sid-1", "new_pane": "w1:p2", "runtime": "claude"})
        self.assertEqual(store.get_by_id(share["id"])["pane_id"], "w1:p1")

    def test_sandbox_share_needs_the_guard_in_the_new_session(self):
        share, _ = self.share(access="turn")
        from tower_plugins.share.guard import install
        with mock.patch.object(install, "share_block", return_value="守卫还没生效"), self.assertRaisesRegex(Refused, "守卫还没生效"):
            self.move()
        self.assertEqual(store.get_by_id(share["id"])["pane_id"], "w1:p1")

    def test_stale_list_is_checked_again_before_saying_gone(self):
        _, tok = self.share()
        fresh = self.sess.sessions
        with mock.patch.object(self.sess, "sessions", lambda *a, stale_ok=False, **k: [] if stale_ok else fresh()):
            self.assertEqual(self.fetch(tok)[0], 200)

    def test_waiting_page_is_told_to_reload_instead_of_dying(self):
        share, tok = self.begin()
        old = guest_status.meta(share)["rev"]
        pane, test = dict(self.pane), self

        class Slow(FakeHandler):
            def _get_session(self, path, t):  # 挂着的时候正好换完
                test.move()
                super()._get_session(path, t)
        h = Slow("GET", f"/share/{tok}/s/m?wait=20&since=0123456789abcdef")
        h.feed, h._deliver, self.sess.pane = self.feed, self.deliver, pane
        sb.handle_get(h, sess=self.sess)
        d = json.loads(h.wfile.getvalue())
        self.assertEqual((h.code, set(d)), (200, {"tok", "share"}))
        self.assertNotEqual(d["share"]["rev"], old)
        self.assertIn("s.rev!==rev", guest_status.JS)

    def test_owner_popup_on_the_old_session_points_to_the_new_one(self):
        self.begin()
        self.move()
        self.assertEqual(api.list_shares("w1:p1")[1]["moved"], {"pane": "w1:p2", "tool": "Codex"})
        row = api.list_shares("w1:p2")[1]["shares"][0]
        self.assertNotIn("past", row)


class History(Case):
    def setUp(self):
        super().setUp()
        self.records = {"sid-1": list(OLD_MSGS), "sid-2": list(NEW_MSGS)}

    def ids(self, tok, feed, sub="/s/m"):
        return [re.sub("<[^>]+>", "", m["html"]) for m in json.loads(self.fetch(tok, sub, feed)[1])["msgs"]]

    def test_markers_match_what_the_handover_really_sends(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"TOWER_HANDOVER_JOBS_DIR": d, "TOWER_HANDOVER_DIR": d, "TOWER_HANDOVER_LOG": d + "/l"}):
            hid = jobs.new_id()
            jobs.write_job(hid, {"id": hid, "generation": "g1", "doc": {"body_sha256": "a" * 64}, "nonce": "n", "old_pane": "w1:p1", "new_pane": "w1:p2"})
            self.assertIn(past.LEAVE, handover_prompt.text(hid))
            job = jobs.read_job(hid)
            with mock.patch.object(runner, "_both_live"), mock.patch.object(runner, "_transcript_once", return_value=""), mock.patch.object(session_panes, "prompt") as sent, \
                    mock.patch.object(handover_ack, "wait", return_value=True):
                runner._ack(hid, job)
            self.assertIn(past.ENTER, sent.call_args[0][1])
            self.assertTrue(handover_ack.marker_of(job).startswith(past.ACK))

    def test_guest_sees_one_conversation_without_the_handover_chatter(self):
        _, tok = self.begin()
        self.assertEqual(self.ids(tok, {"msgs": OLD_MSGS}), ["核一下报价", "核过了"])  # 准备期间也不露
        self.move()
        feed = {"msgs": NEW_MSGS, "order": [m["id"] for m in NEW_MSGS]}
        self.assertEqual(self.ids(tok, feed), ["核一下报价", "核过了", past.NOTE, "继续", "好的"])
        order = json.loads(self.fetch(tok, feed=feed)[1])["order"]
        self.assertEqual([order[0], order[-1], "n1" in order], ["o1", "n5", False])

    def test_note_only_when_asked_and_old_part_only_at_the_start(self):
        share, tok = self.share(style="chat")
        switch.act({"id": share["id"], "action": "start", "tool": "codex", "tell": False}, find_pane=self.find)
        self.move()
        self.assertNotIn(past.NOTE, self.ids(tok, {"msgs": NEW_MSGS}))
        self.assertEqual(self.ids(tok, {"msgs": NEW_MSGS[4:]}), ["继续", "好的"])  # 还没翻到新会话开头：不接，免得中间缺一截

    def test_older_pages_continue_into_the_old_session(self):
        _, tok = self.begin()
        self.move()
        import tower_app.features.web.chat.mirror_history as history
        page = {"msgs": [b("o0", "me", "更早的话")], "order": ["o0"], "more": False}
        with mock.patch.object(history, "page", return_value=page) as asked:
            got = self.ids(tok, {"msgs": [], "error": "历史定位已变化，请刷新", "reload": True}, "/s/m?before=o1")
        self.assertEqual(got, ["更早的话"])
        self.assertEqual((asked.call_args[0][1]["sid"], asked.call_args[0][2]), ("sid-1", "o1"))
        self.assertTrue(json.loads(self.fetch(tok, "/s/m?before=n5", {"msgs": NEW_MSGS[:4], "more": False})[1])["more"])

    def test_full_text_and_pictures_of_the_old_part(self):
        share, tok = self.begin()
        self.move()
        old = [b("0123456789ab", "ai", "长回答")]

        class Gone(FakeHandler):
            def _get_session(self, path, t):
                return super()._get_session(path, t) if path.endswith("/m") else self.reply(404, "{}", "application/json")

        def ask(sub):
            h = Gone("GET", f"/share/{tok}{sub}")
            h.feed, h._deliver = {**self.feed, "msgs": NEW_MSGS}, self.deliver
            sb.handle_get(h, sess=self.sess)
            return h.code, h.wfile.getvalue()
        import tower_app.features.web.chat.mirror_content_api as content_api
        import tower_app.features.web.chat.mirror_sessions as sess
        with mock.patch.dict(self.records, {"sid-1": old}), mock.patch.object(content_api, "get", return_value=(200, '{"text":"全文"}', "")) as got, \
                mock.patch.object(sess, "image", return_value=(200, "image/png", b"PNG")):
            self.assertEqual(ask("/s/m")[0], 200)
            code, body = ask("/s/content?kind=text&ref=0123456789ab")
            self.assertEqual((code, "全文" in body.decode(), got.call_args[0][0]["sid"]), (200, True, "sid-1"))
            self.assertEqual(ask("/s/img/0123456789ab/0"), (200, b"PNG"))
            self.assertEqual(ask("/s/content?kind=text&ref=ffffffffffff")[0], 404)  # 没给看过的照样不给

    def test_questions_and_typed_history_hide_the_prompts(self):
        _, tok = self.begin()
        got = self.fetch(tok, "/s/m?qindex=1", {"msgs": None, "questions": [{"id": "a", "text": past.ENTER + " x）"}, {"id": "b", "text": "真问题"}]})[1]
        self.assertNotIn("接管", got)
        self.assertIn("真问题", got)


    def long(self, n=40):
        """旧会话写交接、新会话读交接都很长：提示词早滚出了最近 30 条。"""
        self.records["sid-1"] = OLD_MSGS + [b(f"w{i}", "ai", f"交接正文{i}") for i in range(n)]
        self.records["sid-2"] = NEW_MSGS[:2] + [b(f"r{i}", "ai", f"读交接{i}") for i in range(n)] + NEW_MSGS[2:]

    def test_long_handover_stays_hidden_when_the_prompt_is_out_of_the_window(self):
        for style in ("chat", "std", "dev"):
            with self.subTest(style):
                trace._cache.clear()
                self.long()
                share, tok = self.begin(style=style)
                self.assertEqual(self.ids(tok, {"msgs": self.records["sid-1"][-30:]}), ["核一下报价", "核过了"])
                pane = self.sess.pane
                self.move()
                self.assertEqual(self.ids(tok, {"msgs": self.records["sid-2"][-30:]}), ["核一下报价", "核过了", past.NOTE, "继续", "好的"])
                self.assertEqual(self.ids(tok, {"msgs": self.records["sid-2"][10:20], "more": True}, "/s/m?before=r9"), ["核一下报价", "核过了", past.NOTE])
                import tower_app.features.web.chat.mirror_history as history
                with mock.patch.object(history, "page", return_value={"msgs": self.records["sid-1"][2:20], "more": False}):
                    self.assertEqual(self.ids(tok, {"msgs": [], "error": "x"}, "/s/m?before=w30"), [])
                switch._set([share["id"]], revoked=1)
                self.sess.pane = pane
                self.job.update(busy=True, stage="launching", new_pane="")

    def test_cancelled_handover_stays_hidden_but_later_talk_shows(self):
        self.long()
        share, tok = self.begin()
        switch.act({"id": share["id"], "action": "cancel"}, find_pane=self.find)
        self.records["sid-1"] = self.records["sid-1"] + [b("z1", "me", "接着聊"), b("z2", "ai", "好")]
        self.assertEqual(self.ids(tok, {"msgs": self.records["sid-1"][-30:]}), ["核一下报价", "核过了", "接着聊", "好"])

    def test_second_cancel_hides_its_own_part(self):
        share, tok = self.begin()
        for n in ("1", "2"):
            if n == "2":
                self.assertEqual(switch.act({"id": share["id"], "action": "start", "tool": "codex"}, find_pane=self.find)[0], 202)
            self.records["sid-1"] = self.records["sid-1"] + [b("p" + n, "me", past.LEAVE + " y）请写交接")] + [b(f"w{n}{i}", "ai", "交接正文") for i in range(40)]
            switch.act({"id": share["id"], "action": "cancel"}, find_pane=self.find)
            self.records["sid-1"] = self.records["sid-1"] + [b("q" + n, "me", "聊" + n)]
            self.assertNotIn("交接正文", self.ids(tok, {"msgs": self.records["sid-1"][-30:]}))
        self.assertEqual(self.ids(tok, {"msgs": self.records["sid-1"][-30:]})[-2:], ["聊1", "聊2"])

    def test_talk_after_a_failure_survives_the_retry(self):
        share, tok = self.begin()
        self.job.update(busy=False, stage="failed", can_cancel=True, can_retry=True, model="m1", new_pane="w1:p9")
        self.records["sid-1"] = OLD_MSGS + [b("q1", "me", "先聊着"), b("q2", "ai", "好的先聊")]
        self.assertEqual(self.ids(tok, {"msgs": self.records["sid-1"]}), ["核一下报价", "核过了", "先聊着", "好的先聊"])
        self.calls.clear()
        code, got = switch.act({"id": share["id"], "action": "retry"}, find_pane=self.find)
        self.assertEqual((code, "还留着" in got["note"]), (202, True))  # 上次开出的窗口提醒主人收
        self.assertEqual([c[0] for c in self.calls if c[0] in ("handover.switch", "handover.switch_cancel", "handover.switch_retry")], ["handover.switch_cancel", "handover.switch"])
        self.assertIn(("handover.switch", "w1:p1", "codex", "m1"), self.calls)
        self.job.update(busy=True, stage="launching")
        self.records["sid-1"] = self.records["sid-1"] + [b("p2", "me", past.LEAVE + " y）请写交接"), b("w2", "ai", "交接正文")]
        self.assertEqual(self.ids(tok, {"msgs": self.records["sid-1"]}), ["核一下报价", "核过了", "先聊着", "好的先聊"])
        self.move()
        self.assertEqual(self.ids(tok, {"msgs": NEW_MSGS}), ["核一下报价", "核过了", "先聊着", "好的先聊", past.NOTE, "继续", "好的"])

    def test_paging_forward_gets_nothing_put_in_front(self):
        self.long()
        _, tok = self.begin()
        self.move()
        self.assertEqual(self.ids(tok, {"msgs": self.records["sid-2"][20:]}, "/s/m?after=r17"), ["继续", "好的"])

    def test_talk_typed_by_the_owner_meanwhile_does_not_reopen_the_window(self):
        self.records["sid-1"] = OLD_MSGS + [b("z1", "me", "快点写"), b("z2", "ai", "交接正文写到哪哪")]
        _, tok = self.begin()
        self.assertEqual(self.ids(tok, {"msgs": self.records["sid-1"]}), ["核一下报价", "核过了"])

    def test_other_exits_hide_the_handover_too(self):
        share, tok = self.begin(style="dev", exec_policy="direct")
        self.assertEqual(self.fetch(tok, "/s/screen")[0], 403)
        from tower_plugins.share import sandbox_proxy
        cap = sandbox_proxy._Capture()
        for body, code in (({"items": [{"id": 1, "text": past.ENTER + " x）"}, {"id": 2, "text": "真问题"}]}, 200), ({"file": "/x/handover/1/body.md"}, 403), ({"file": "/x/报价.txt"}, 200)):
            cap(200, json.dumps(body), "application/json")
            got = sandbox_proxy._shape(cap, store.get_by_id(share["id"]), "/share/t", "w1:p1", feed=False, pending=0)
            self.assertEqual(got[0], code)
            self.assertNotIn("接管", got[1])
        self.assertIn("真问题", self.shape_items(share))

    def test_side_panels_do_not_talk_about_the_handover(self):
        _, tok = self.begin(style="dev")
        self.move()
        got = json.loads(self.fetch(tok, feed={"msgs": NEW_MSGS, "goals": "<div>刚接管，已读完交接文档</div>", "plan": {"todo": {"status": "刚接管"}}, "sleep": {"name": "读取交接文档"}})[1])
        self.assertEqual((got["goals"], got["plan"], got["sleep"]), ("", None, None))
        got = json.loads(self.fetch(tok, feed={"msgs": NEW_MSGS, "goals": "<div>核报价</div>"})[1])
        self.assertIn("核报价", got["goals"])
        got = past.stitch({"msgs": [], "arts": [{"name": "货物交接单.xlsx"}, {"name": "x/body.md"}], "docs": [], "goals": "<div>核货物交接单</div>"}, {"past": "[]", "swap": "j1"})
        self.assertEqual((got["arts"], got["goals"]), ([{"name": "货物交接单.xlsx"}], "<div>核货物交接单</div>"))

    def shape_items(self, share):
        from tower_plugins.share import sandbox_proxy
        cap = sandbox_proxy._Capture()
        cap(200, json.dumps({"items": [{"id": 2, "text": "真问题"}]}), "application/json")
        return sandbox_proxy._shape(cap, share, "/share/t", "w1:p1", feed=False, pending=0)[1]


class Sending(Case):
    def test_cancel_sends_what_was_held_back_to_the_old_session(self):
        share, tok = self.begin()
        self.say(share, tok, "第一句")
        switch.act({"id": share["id"], "action": "cancel"}, find_pane=self.find)
        self.sess.pane = {**self.sess.pane, "status": "空闲"}
        self.fetch(tok)
        self.assertEqual([c[0][3] for c in self.deliver.call_args_list], ["claude:sid-1"])
        self.fetch(tok)
        self.assertEqual(self.deliver.call_count, 1)

    def test_after_cancel_waits_for_the_old_session_to_stop_writing(self):
        share, tok = self.begin()
        self.say(share, tok, "第一句")
        switch.act({"id": share["id"], "action": "cancel"}, find_pane=self.find)
        self.sess.pane = {**self.sess.pane, "status": "在跑"}
        self.fetch(tok)
        self.deliver.assert_not_called()
        self.assertEqual(held.hold(store.get_by_id(share["id"]), "第二句", self.deliver, self.find)[0], 202)
        self.sess.pane = {**self.sess.pane, "status": "空闲"}
        self.fetch(tok)
        self.assertEqual(self.deliver.call_count, 2)

    def test_sent_even_if_the_guest_left(self):
        share, tok = self.begin()
        self.say(share, tok, "第一句")
        self.assertEqual(self.watch.call_args[0][0], share["id"])
        self.move()
        with mock.patch.object(held, "WATCH_EVERY", 0):
            held._wait_and_send(share["id"], self.deliver, self.find)
        self.assertEqual([c[0][3] for c in self.deliver.call_args_list], ["codex:sid-2"])

    def test_owner_changes_meanwhile_are_respected(self):
        share, tok = self.begin()
        self.say(share, tok, "第一句")
        self.move()
        switch._set([share["id"]], paused=1)
        self.fetch(tok)
        self.deliver.assert_not_called()
        switch._set([share["id"]], paused=0, exec_policy="approve")
        self.fetch(tok)
        self.deliver.assert_not_called()
        self.assertEqual(len(api.list_shares("w1:p2")[1]["queue"]), 1)  # 交给主人定

    def test_sleeping_session_is_left_to_the_owner(self):
        from tower_app.features.sessions import session_wake
        share, tok = self.begin()
        self.say(share, tok, "第一句")
        self.job.update(busy=False, stage="failed")
        with mock.patch.object(session_wake, "would_stray", return_value=True):
            self.fetch(tok)
        self.deliver.assert_not_called()
        self.assertEqual(len(api.list_shares("w1:p1")[1]["queue"]), 1)

    def test_two_pages_at_once_send_once_and_in_order(self):
        share, tok = self.begin()
        for t in ("第一句", "第二句"):
            self.say(share, tok, t)
        self.move()
        real = self.deliver.side_effect or (lambda *a, **k: self.deliver.return_value)
        sent = []

        def slow(pane, text, *a):
            sent.append("第一句" in text)
            held.settle(store.get_by_id(share["id"]), self.sess.pane, slow)  # 另一个页面同时来
            return real(pane, text, *a)
        held.settle(store.get_by_id(share["id"]), self.sess.pane, slow)
        self.assertEqual(sent, [True, False])

    def test_finishing_does_not_wipe_a_newer_switch(self):
        share, _ = self.begin()
        old = store.get_by_id(share["id"])
        switch._set([share["id"]], swap="j2")
        held._clear(old)
        self.assertEqual(store.get_by_id(share["id"])["swap"], "j2")

    def say(self, share, tok, text):
        return self.post(share, tok, "send", {"text": text})

    def test_messages_sent_meanwhile_arrive_after_the_switch(self):
        share, tok = self.begin()
        for t in ("第一句", "第二句"):
            r = self.say(share, tok, t)
            self.assertEqual((r.code, r.text), (202, held.HELD))
        self.deliver.assert_not_called()
        self.assertEqual(api.list_shares("w1:p1")[1]["queue"], [])  # 不占主人的待审批
        self.fetch(tok)
        self.deliver.assert_not_called()  # 还在换
        self.move()
        self.fetch(tok)
        self.assertEqual([("第一句" in c[0][1], c[0][0]["id"], c[0][3]) for c in self.deliver.call_args_list], [(True, "w1:p2", "codex:sid-2"), (False, "w1:p2", "codex:sid-2")])
        self.assertEqual(store.get_by_id(share["id"])["swap"], "")
        self.fetch(tok)
        self.assertEqual(self.deliver.call_count, 2)

    def test_when_it_fails_they_go_to_the_old_session(self):
        share, tok = self.begin()
        self.say(share, tok, "第一句")
        self.job.update(busy=False, stage="failed", reason="起不来")
        self.fetch(tok)
        self.assertEqual(self.deliver.call_args[0][3], "claude:sid-1")
        self.assertEqual(api.list_shares("w1:p1")[1]["shares"][0]["swap"]["reason"], "起不来")
        self.assertEqual(self.say(share, tok, "第二句").code, 202)
        self.assertEqual(self.deliver.call_count, 2)

    def test_unapproved_messages_are_never_sent_automatically(self):
        share, tok = self.begin(exec_policy="approve")
        self.say(share, tok, "要审批的")
        item = store.list_queue(share_id=share["id"])[0]
        self.assertEqual(api.approve({"queue_id": item["id"], "action": "approve"}, deliver=self.deliver, find_pane=self.find)[0], 409)
        self.move()
        self.fetch(tok)
        self.deliver.assert_not_called()

    def test_other_controls_wait(self):
        share, tok = self.begin()
        self.assertEqual(self.post(share, tok, "stop", {}).code, 409)


class Start(Case):
    def test_bad_requests_and_refusals(self):
        share, _ = self.share()
        box, _ = self.share(access="session")
        for body, code in (({"id": share["id"], "action": "x"}, 400), ({"id": "zz", "action": "start"}, 404), ({"id": share["id"], "action": "start", "evil": 1}, 400),
                           ({"id": share["id"], "action": "cancel"}, 400), ({"id": box["id"], "action": "start", "tool": "codex"}, 409)):
            self.assertEqual(switch.act(body, find_pane=self.find)[0], code, body)
        self.assertNotIn("handover.switch", [c[0] for c in self.calls])

    def test_sandbox_checks_the_new_tool_first(self):
        share, _ = self.share(access="turn")
        with mock.patch.object(api, "sandbox_not_ready", return_value="Codex 的守卫没装"):
            code, got = switch.act({"id": share["id"], "action": "start", "tool": "codex"}, find_pane=self.find)
        self.assertEqual((code, got["error"]), (409, "Codex 的守卫没装"))

    def test_cancel_frees_the_share(self):
        share, _ = self.begin()
        self.assertEqual(switch.act({"id": share["id"], "action": "cancel"}, find_pane=self.find)[0], 200)
        self.assertFalse(switch.busy(store.get_by_id(share["id"])))
        self.assertEqual(switch.act({"id": share["id"], "action": "cancel"}, find_pane=self.find)[0], 400)
        self.assertEqual(switch.act({"id": share["id"], "action": "start", "tool": "codex"}, find_pane=self.find)[0], 202)

    def test_second_start_and_failed_start(self):
        share, _ = self.share()
        go = lambda: switch.act({"id": share["id"], "action": "start", "tool": "codex"}, find_pane=self.find)
        real, seen = plugins.ask, []

        def ask(hook, *a, **k):
            if hook != "handover.switch":
                return real(hook, *a, **k)
            seen.append((go()[0], held.hold(store.get_by_id(share["id"]), "这几秒里发的")[0]))  # 提示词正在发：再点不行，客户的话先收下
            return 409, {"reason": "会话在忙"}
        with mock.patch.object(plugins, "ask", ask):
            self.assertEqual(go(), (409, {"ok": False, "error": "会话在忙"}))
        self.assertEqual((seen, store.get_by_id(share["id"])["swap"]), ([(409, 202)], ""))
        held.settle(store.get_by_id(share["id"]), self.sess.pane, self.deliver)
        self.assertEqual(self.deliver.call_count, 1)

    @unittest.skipUnless(shutil.which("node"), "no node")
    def test_popup_script_parses(self):
        jsguard.check_syntax(ui_modal.JS)
        jsguard.check_syntax(guest_status.JS)
        for word in ("换工具", "告诉客户换了助手", "备好后自动切过去"):
            self.assertIn(word, ui_modal.JS)
        self.assertNotIn("innerHTML", ui_modal.JS)


class RealRecord(unittest.TestCase):
    """真的按记录文件读一遍：标记表的编号和页面上气泡的编号是同一套。"""

    def test_long_record_ids_match_the_page(self):
        import tower_app.features.web.chat.mirror_feed_delta as delta
        import tower_app.features.web.chat.mirror_sessions as sess
        said = [("user", "核一下报价"), ("assistant", "核过了"), ("user", past.LEAVE + " x）请写交接")] + [("assistant", f"交接正文 {i}") for i in range(700)]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.jsonl"
            path.write_text("".join(json.dumps({"type": role, "uuid": f"u{i}", "timestamp": f"2026-01-01T00:{i // 60:02d}:{i % 60:02d}.000Z",
                                                "message": {"role": role, "content": [{"type": "text", "text": text}]}}, ensure_ascii=False) + "\n" for i, (role, text) in enumerate(said)))
            pane = {"id": "w1:p1", "agent": "claude", "sid": "s", "status": "空闲", "cwd": d}
            with mock.patch.object(sess, "transcript_path", return_value=str(path)):
                page = delta.messages(sess._msgs(pane)[1])
                marks = trace.spans(pane, entered=False, left=True, locked=True)
                self.assertEqual(len(page), sess.INITIAL_MSGS)
                self.assertTrue(all(m["id"] in marks for m in page))
                self.assertEqual(past._clean(page, marks)[0], [])
                shown, _ = past._tail(pane, marks, False)
        text = "".join(m["html"] for m in shown)
        self.assertEqual(("核一下报价" in text, "核过了" in text, "交接" in text), (True, True, False))


class Handover(unittest.TestCase):
    def setUp(self):
        d = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_HANDOVER_JOBS_DIR": d + "/jobs", "TOWER_HANDOVER_DIR": d + "/h", "TOWER_HANDOVER_LOG": d + "/l", "TOWER_SHARE_DB": d + "/s.sqlite3"}))
        self.info = {"ok": True, "runtime": "claude", "cwd": "/w", "workspace": "w1", "session": "s1", "model": "opus", "effort": "high", "role": "r", "provider": "", "profile": "", "task": {}}
        self.enterContext(mock.patch.object(initiate, "check", lambda *a: (202, dict(self.info))))
        self.enterContext(mock.patch.object(handover_prompt, "inject", return_value={"ok": True}))
        self.enterContext(mock.patch.object(initiate.owner, "ask", side_effect=lambda hook, *a, default=None, **k: default))
        self.enterContext(mock.patch.object(handover_switch.state, "_pane", return_value={"id": "w1:p1", "agent": "claude", "sid": "s1"}))
        self.enterContext(mock.patch.object(handover_switch, "tools", return_value=TOOLS))
        self.enterContext(mock.patch.object(handover_switch.tool_args, "args", return_value=["-m", "m1"]))

    def test_new_session_starts_with_the_chosen_tool(self):
        code, got = handover_switch.begin("w1:p1", "codex", "m1")
        self.assertEqual(code, 202, got)
        job = jobs.read_job(got["id"])
        self.assertEqual((job["runtime"], job["new_runtime"], job["model"], job["role"]), ("claude", "codex", "m1", ""))
        with mock.patch.object(session_panes, "new_pane", return_value="w1:p2"), mock.patch.object(session_panes, "start") as start, \
                mock.patch.object(session_panes, "session_of", return_value="s2"):
            runner._launch(got["id"], job)
        self.assertEqual(start.call_args[0][:3], ("w1:p2", "codex", ["-m", "m1"]))
        st = handover_switch.status(got["id"])
        self.assertEqual((st["tool"], st["old_pane"], st["new_pane"]), ("codex", "w1:p1", "w1:p2"))

    def test_codex_identity_comes_from_the_title_before_its_first_message(self):
        sid = "01a2cba5-0089-7a73-9eb4-8f2fbd70bdd4"
        row = {"pane_id": "w1:p2", "agent": "codex", "terminal_title_stripped": "proj | " + sid, "agent_status": "idle"}
        with mock.patch.object(session_panes, "herdr_result", return_value={"agent": row}):
            self.assertEqual(session_panes.session_of("w1:p2"), sid)
        from tower_app.features.sessions import session_live
        with mock.patch.object(session_live, "panes", return_value=[row]):
            self.assertEqual(jobs.side_state({"new_pane": "w1:p2", "new_session": sid}, "new")["where"], jobs.LIVE)
            self.assertEqual(jobs.side_state({"new_pane": "w1:p2", "new_session": "x"}, "new")["where"], jobs.OTHER)

    def test_waits_for_the_new_window_shell(self):
        ready = {"agent": {"interactive_ready": True, "pane_id": "w1:p2"}}
        with mock.patch.object(session_panes, "SHELL_EVERY", 0), mock.patch.object(session_panes, "herdr_result", side_effect=[session_panes.Refused('{"code":"agent_pane_busy"}'), ready]) as ran:
            session_panes.start("w1:p2", "codex", [], "n")
        self.assertEqual(ran.call_count, 2)

    def test_new_tool_waiting_for_a_confirmation_says_so(self):
        err = session_panes.Refused('{"code":"agent_start_timeout"}')
        with mock.patch.object(session_panes, "_start_when_ready", side_effect=err), mock.patch.object(session_panes, "herdr_result", return_value={"agent": {"agent_status": "blocked"}}), \
                self.assertRaisesRegex(session_panes.Refused, "停在确认框"):
            session_panes.start("w1:p2", "agy", [], "n")

    def test_agy_gets_one_opening_line_to_create_its_session(self):
        sid, sent = "11111111-2222-3333-4444-555555555555", []
        real = runner.ai.call

        def call(tool, what, *a, **k):
            return {"live_sid": sid if sent else "", "find": "/x"}[what] if tool == "agy" and what in ("live_sid", "find") else real(tool, what, *a, **k)
        with mock.patch.object(runner.ai, "call", call), mock.patch.object(runner, "AGY_QUIET", 0), mock.patch.object(session_panes, "prompt", lambda pane, text: sent.append(text)):
            self.assertEqual(runner._session_of("w1:p2", "agy", "h1"), sid)
            from tower_app.features.sessions import session_live
            self.assertEqual(session_live.row_session({"pane_id": "w1:p2", "agent": "agy"}), sid)
        self.assertEqual((len(sent), past.ENTER in sent[0]), (1, True))  # 带着交接标识，客户看不到

    def test_codex_uses_the_profile_set_on_this_machine(self):
        from tower_plugins.ai_codex import tool
        with mock.patch.dict(os.environ, {"TOWER_CODEX_PROFILE": "pool"}):
            self.assertEqual(tool.with_profile(["-m", "x"]), ["-p", "pool", "-m", "x"])
            self.assertEqual(tool.with_profile(["-p", "other"]), ["-p", "other"])
        with mock.patch.dict(os.environ, {"TOWER_CODEX_PROFILE": ""}):
            self.assertEqual(tool.with_profile(["-m", "x"]), ["-m", "x"])

    def test_handing_over_is_not_mistaken_for_stuck(self):
        hid = handover_switch.begin("w1:p1", "codex")[1]["id"]
        jobs.update_job(hid, state=jobs.LAUNCHING, doc={"at": jobs.now()})
        self.assertTrue(handover_switch.status(hid)["busy"])
        jobs.update_job(hid, doc={"at": "2020-01-01T00:00:00"})
        st = handover_switch.status(hid)
        self.assertEqual((st["busy"], st["can_retry"], st["reason"]), (False, True, "中途停住了"))

    def test_refuses_same_tool_unknown_tool_and_hubs(self):
        self.assertEqual(handover_switch.begin("w1:p1", "claude")[0], 409)
        self.assertEqual(handover_switch.begin("w1:p1", "nope")[0], 400)
        self.assertEqual(handover_switch.begin("w1:p1", "codex", "nope")[0], 400)
        self.info["task"] = {"is_hub": True}
        self.assertEqual(handover_switch.begin("w1:p1", "codex")[0], 409)

    def test_cancel_only_before_anything_moved(self):
        hid = handover_switch.begin("w1:p1", "codex")[1]["id"]
        self.assertTrue(handover_switch.status(hid)["can_cancel"])
        self.assertEqual(handover_switch.cancel(hid)[0], 200)
        with self.assertRaises(ValueError):  # 取消后旧会话再交正文会被拒
            runner.submit_body(hid, jobs.read_job(hid)["generation"], __file__)
        again = handover_switch.begin("w1:p1", "codex")
        self.assertEqual(again[0], 202)
        jobs.update_job(again[1]["id"], state=jobs.FAILED, migrated={"shares": {"ok": True}})
        self.assertEqual(handover_switch.cancel(again[1]["id"])[0], 409)


if __name__ == "__main__":
    unittest.main()
