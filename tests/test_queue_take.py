"""取回一条排队消息的整条流程：假终端 + 真回执存储，不碰 herdr。"""
import importlib
import json
import threading
import types
import unittest
from unittest.mock import Mock, patch

from tests import test_mirror_remote  # noqa: F401 它把历史脚本目录放进导入路径
import tower_app.features.web.chat.mirror_queue_take as qt

ATT = "看图\n\n[附 1 个文件]\n/tmp/up/101112-a.png"


class Agent:
    """假终端：排队、按键整批退回、输入框。"""
    KEY = "up"

    def __init__(self):
        self.queue, self.draft, self.keys, self.eaten, self.cut, self.stuck = [], "", 0, 0, False, False

    def waiting(self, screen, path):
        return [(t[:2], True) if self.cut else (t, False) for t in self.queue]

    def box(self, screen):
        return self.draft

    def mark(self, screen, path, items):
        return 0

    def given(self, screen, path, items, at):
        return self.back, True

    def press(self, pane_id, verb, value):
        if verb == "send-text":
            self.draft = "" if not self.stuck else self.draft
        else:
            self.keys += 1
            self.back = list(range(self.eaten, len(self.queue)))
            self.draft, self.queue = "\n".join(self.queue[self.eaten:]), []
        return True


class TakeTest(unittest.TestCase):
    def setUp(self):
        self.r = importlib.import_module("tower_app.features.web.chat.mirror_send_receipts")
        self.r.clear()
        qt._done.clear()
        qt._stuck.clear()
        self.agent = Agent()
        self.p = dict(id="w1:p2", sid="sid", terminal_id="t", agent="claude", status="在跑")
        self.api = Mock()
        self.api.transcript_path.return_value = None
        self.api._messages.return_value = []
        self.api.send.side_effect = self.deliver
        self.sent = []
        fact = qt.ai.fact
        self.enterContext(patch.object(qt.ai, "fact", lambda who, what, d=None: self.agent if what == "QUEUE" else fact(who, what, d)))
        self.enterContext(patch.object(qt, "_screen", return_value=""))
        self.enterContext(patch.object(qt, "_herdr", side_effect=self.agent.press))
        self.prompting = self.enterContext(patch.object(qt.mirror_send, "prompting", return_value=False))
        self.enterContext(patch.object(qt.time, "sleep"))
        self.enterContext(patch.object(self.r.proof, "save"))

    def deliver(self, pid, text, files=(), **kw):
        self.agent.queue.append(text)
        self.sent.append(text)
        return 202, "ok"

    def queue(self, *texts):
        ids = []
        for i, t in enumerate(texts):
            ids.append(f"request-0000000{i}")
            self.r.dispatch(self.api, self.p, t, ids[-1], self.r.identity(self.p))
        self.sent.clear()
        return ids

    def take(self, rid, ident=None):
        code, body = qt.take(self.r, self.api, self.p, rid, ident or self.r.identity(self.p))
        for one in threading.enumerate():
            if one.name == "queue-take":
                one.join(5)  # 原文先交还，其余的在后面补排
        return code, json.loads(body) if code == 200 else body

    def ids(self):
        return [r["id"] for r in self.r.queued(self.api, self.p)[0]]

    def test_middle_one_comes_back_and_others_requeue_in_order(self):
        a, b, c = self.queue("第一条", ATT, "第三条")
        code, got = self.take(b)
        self.assertEqual((code, got), (200, {"text": "看图", "files": ["/tmp/up/101112-a.png"], "lost": [], "note": ""}))
        self.assertEqual(self.sent, ["第一条", "第三条"])
        self.assertEqual(self.ids(), [a, c])
        self.assertEqual({r["diagnostic"] for r in self.r.snapshot(self.p)}, {"queued"})

    def test_text_comes_back_before_others_finish_requeueing(self):
        a, b = self.queue("第一条", "第二条")
        gate, real = threading.Event(), self.deliver
        self.api.send.side_effect = lambda *x, **k: (gate.wait(5), real(*x, **k))[1]
        code, _ = qt.take(self.r, self.api, self.p, a, self.r.identity(self.p))
        self.assertEqual((code, self.sent), (200, []))
        self.assertEqual([r["diagnostic"] for r in self.r.snapshot(self.p)], ["queued"])
        gate.set()
        self.take(a)
        self.assertEqual(self.sent, ["第二条"])

    def test_crash_answers_instead_of_hanging(self):
        a, = self.queue("第一条")
        with patch.object(qt, "_take", side_effect=RuntimeError("x")), patch.object(qt.fail_log, "note"):
            self.assertEqual(self.take(a)[0], 502)

    def test_repeat_returns_first_result_without_pressing(self):
        a, _ = self.queue("第一条", "第二条")
        first = self.take(a)
        self.assertEqual(self.take(a), first)
        self.assertEqual((self.agent.keys, self.sent), (1, ["第二条"]))

    def test_read_meanwhile_is_neither_returned_nor_resent(self):
        a, b, c = self.queue("第一条", "第二条", "第三条")
        self.agent.eaten = 1
        self.assertEqual(self.take(a), (409, qt.GONE))
        self.assertEqual(self.sent, ["第二条", "第三条"])

    def test_already_gone_presses_nothing(self):
        a, = self.queue("第一条")
        self.agent.queue.clear()
        self.assertEqual(self.take(a), (409, qt.GONE))
        self.assertEqual(self.agent.keys, 0)

    def test_message_not_known_in_full_presses_nothing(self):
        a, = self.queue("第一条")
        self.agent.queue.append("终端里直接打的长消息")
        self.agent.cut = True
        code, why = self.take(a)
        self.assertEqual((code, self.agent.keys), (409, 0))
        self.assertIn("看不到全文", why)

    def test_message_typed_in_terminal_is_requeued_or_handed_back(self):
        a, = self.queue("第一条")
        self.agent.queue.append("终端里打的")
        self.assertEqual(self.take(a)[1]["lost"], [])
        self.assertEqual(self.sent, ["终端里打的"])

    def test_terminal_message_that_cannot_requeue_is_handed_back(self):
        a, = self.queue("第一条")
        self.agent.queue.append("终端里打的")
        self.api.send.side_effect = lambda *x, **k: (409, "no")
        self.assertEqual(self.take(a)[1]["lost"], ["终端里打的"])

    def test_failed_requeue_keeps_card_as_not_sent(self):
        a, b = self.queue("第一条", "第二条")
        self.api.send.side_effect = lambda *x, **k: (409, "等确认")
        self.assertEqual(self.take(a)[0], 200)
        row, = self.r.snapshot(self.p)
        self.assertEqual((row["id"], row["state"], row["diagnostic"]), (b, "rejected", "unknown"))

    def test_unrecognised_box_is_left_alone(self):
        a, b = self.queue("第一条", "第二条")
        self.agent.given = lambda *x: (None, False)
        self.agent.waiting = lambda screen, path: [("第一条", False), ("第二条", False)]
        with patch.object(qt, "WAIT", 0):
            code, why = self.take(a)
        self.assertEqual((code, self.sent), (502, []))
        self.assertIn(qt.LEFT, why)
        self.assertEqual(self.agent.draft, "第一条\n第二条")
        self.assertEqual({r["diagnostic"] for r in self.r.snapshot(self.p)}, {"unknown"})  # 不再装作还在排队
        # 原文还在终端：再点、再发都拦住，说实话；清掉以后恢复正常
        code, why, _ = self.r.dispatch(self.api, self.p, "新消息", "request-99999999", self.r.identity(self.p))
        self.assertEqual((code, why, self.sent), (409, qt.LEFT, []))
        self.agent.draft = ""
        self.assertEqual(self.r.dispatch(self.api, self.p, "新消息", "request-99999999", self.r.identity(self.p))[0], 202)

    def test_box_that_cannot_be_cleared_stops_requeue(self):
        a, b, c = self.queue("第一条", "第二条", "第三条")
        self.agent.stuck = True
        code, got = self.take(b)
        self.assertEqual((code, got["text"], got["note"], self.sent), (200, "第二条", qt.LEFT, []))
        self.assertEqual([(r["id"], r["state"]) for r in self.r.snapshot(self.p)], [(a, "rejected"), (c, "rejected")])

    def test_unsure_requeue_is_not_offered_for_resend(self):
        a, b, c = self.queue("第一条", "第二条", "第三条")
        for fail in ({"side_effect": RuntimeError("x")}, {"side_effect": lambda *x, **k: (504, "结果未确认")}):
            with self.subTest(fail):
                self.setUp_again(a, b, c)
                self.api.send.configure_mock(**fail)
                with patch.object(qt.fail_log, "note"), patch.object(self.r.fail_log, "note"):
                    self.assertEqual(self.take(self.ids[0])[0], 200)
                self.assertEqual([r["state"] for r in self.r.snapshot(self.p)], ["unknown", "rejected"])

    def setUp_again(self, *_):
        self.r.clear()
        qt._done.clear()
        qt._stuck.clear()
        self.agent.queue, self.agent.draft = [], ""
        self.api.send.side_effect = self.deliver
        self.ids = self.queue("第一条", "第二条", "第三条")

    def test_terminal_message_with_unsure_result_is_only_mentioned(self):
        a, = self.queue("第一条")
        self.agent.queue.append("终端里打的")
        self.api.send.side_effect = RuntimeError("x")
        with patch.object(qt.fail_log, "note"):
            code, got = self.take(a)
        self.assertEqual((code, got["text"], got["lost"], got["note"]), (200, "第一条", [], qt.MAYBE + "终端里打的"))

    def test_residue_after_failed_requeue_blocks_every_sender(self):
        a, b = self.queue("第一条", "第二条")

        def refuse(*x, **k):
            self.agent.draft = "第二条"
            return 409, "未发送"
        self.api.send.side_effect = refuse
        self.assertEqual(self.take(a)[0], 200)
        self.assertEqual(self.r.snapshot(self.p)[0]["state"], "rejected")
        with patch.object(qt.mirror_send, "_box_screen") as read:
            self.assertEqual(qt.mirror_send._send_to_pane(self.p, "语音发来的", Mock()), (409, qt.LEFT))
        read.assert_not_called()
        self.assertEqual(self.agent.draft, "第二条")

    def test_requeued_text_still_in_box_is_never_wiped(self):
        a, b, c = self.queue("第一条", "第二条", "第三条")

        def lag(pane_id, text, files=(), **k):
            self.agent.draft = text
            return 202, ""
        self.api.send.side_effect = lag
        with patch.object(qt, "WAIT", 0.02):
            qt_given, qt._wait_given = qt._wait_given, lambda *x: ([0, 1, 2], True)
            try:
                self.assertEqual(self.take(a)[0], 200)
            finally:
                qt._wait_given = qt_given
        self.assertEqual(self.agent.draft, "第二条")
        self.assertEqual([(r["id"], r["state"]) for r in self.r.snapshot(self.p)], [(b, "unknown"), (c, "rejected")])
        self.assertEqual(qt.stuck(self.p), qt.LEFT)

    def test_clicked_one_without_known_fate_says_so(self):
        a, b = self.queue("第一条", "第二条")
        with patch.object(qt, "_wait_given", return_value=([1], False)):
            self.assertEqual(self.take(a), (409, qt.LOST_TRACK))
        self.assertEqual({r["id"]: r["diagnostic"] for r in self.r.snapshot(self.p)}, {a: "unknown", b: "queued"})

    def test_waiting_message_recorded_as_unsure_is_still_recognised(self):
        """发送那一刻没看出它在忙，记成了未确认；终端队伍里明明有它，就按全文补排。"""
        long = "第一条" + "很长" * 40
        a, b = self.queue(long, "第二条")
        self.r._records[a]["diagnostic"] = "unknown"
        self.agent.waiting = lambda *x: [(t[:9], True) for t in self.agent.queue]
        self.assertEqual(self.take(b)[0], 200)
        self.assertEqual(self.sent, [long])
        self.assertEqual([(r["id"], r["diagnostic"]) for r in self.r.snapshot(self.p)], [(a, "queued")])

    def test_same_beginning_with_an_unsure_one_is_not_guessed(self):
        a, b = self.queue("同一个开头\n前文", "同一个开头\n后文")
        self.r._records[a]["diagnostic"] = "unknown"
        self.agent.waiting = lambda *x: [("同一个开头", True) for _ in self.agent.queue]
        self.assertEqual(self.take(b)[0], 409)
        self.assertEqual(self.agent.keys, 0)

    def test_item_without_known_fate_is_marked_unsure(self):
        a, b = self.queue("第一条", "第二条")
        with patch.object(qt, "_wait_given", return_value=([0], False)):
            self.assertEqual(self.take(a)[0], 200)
        self.assertEqual([(r["id"], r["state"]) for r in self.r.snapshot(self.p)], [(b, "unknown")])

    def test_draft_in_terminal_is_not_wiped(self):
        a, = self.queue("第一条")
        self.agent.draft = "没写完"
        self.assertEqual(self.take(a)[0], 409)
        self.assertEqual((self.agent.keys, self.agent.draft), (0, "没写完"))

    def test_recalled_history_is_cleared(self):
        a, = self.queue("第一条")
        self.agent.given = lambda *x: ([], True)
        self.assertEqual(self.take(a), (409, qt.GONE))
        self.assertEqual(self.agent.draft, "")

    def test_session_is_checked_again_after_waiting_for_the_lock(self):
        a, = self.queue("第一条")
        ident = self.r.identity(self.p)
        for now in (None, dict(self.p, sid="new"), dict(self.p, status="等确认")):
            self.assertEqual(qt.take(self.r, self.api, self.p, a, ident, lambda: now)[0], 409)
        self.prompting.return_value = True
        self.assertEqual(self.take(a)[0], 409)
        self.assertEqual(self.agent.keys, 0)

    def test_guards(self):
        a, = self.queue("第一条")
        self.assertEqual(self.take(a, "wrong")[0], 409)
        self.p["status"] = "等确认"
        self.assertEqual(self.take(a)[0], 409)
        with patch.object(qt.ai, "fact", return_value=None):
            self.assertEqual(self.take(a)[0], 403)
        self.assertEqual(self.agent.keys, 0)

    def test_full_text_never_reaches_page_or_disk(self):
        self.queue("只在内存")
        self.assertNotIn("只在内存", json.dumps(self.r.snapshot(self.p), ensure_ascii=False))
        self.assertNotIn("只在内存", str(self.r.proof.save.call_args_list and [list(c.args[0]) for c in self.r.proof.save.call_args_list]))


class SupportTest(unittest.TestCase):
    def test_only_tools_that_give_the_queue_back_register(self):
        for name, want in dict(claude=True, agy=True, pi=True, codex=False, opencode=False).items():
            with self.subTest(name=name):
                tool = importlib.import_module(f"tower_plugins.ai_{name}.tool")
                self.assertEqual(isinstance(getattr(tool, "QUEUE", None), types.ModuleType), want)

    def test_visitors_are_refused(self):
        from tower_plugins.share import sandbox_proxy as sp
        self.assertIn("queue-take", sp.KNOWN_ACTS - sp.DIRECT_ACTS)
