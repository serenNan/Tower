"""总指挥：确认了才派、不重派、排队不丢、中断不重发、回报汇进聊天、问题变了不送。"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_app.plugin_api import Request
from tower_plugins.command import brain, roster, runner, store, web
from tower_plugins.hub_answer import questions

VOICE = {"id": "w1:p1", "sid": "s1", "agent": "claude", "name": "语音助手", "hub": "personal", "status": "空闲", "line": "you", "sum": "先选一种"}
ORDER = {"id": "w1:p2", "sid": "s2", "agent": "codex", "name": "订单核对", "hub": "work", "status": "在跑", "line": "run", "sum": "还剩两笔"}
GUEST = {"id": "w1:p3", "sid": "s3", "agent": "codex", "name": "只读会话", "hub": "", "status": "空闲", "line": "idle", "readonly": True}
ASK = "两种都能用。\n\nAWAITING:\n1. 你拍 发送方式：直接发/先预览"
RID = "cc-0123456789abcdef"


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        env = {k: v for k, v in os.environ.items() if k not in ("TOWER_PREVIEW", "TOWER_PREVIEW_SEND")}
        self.enterContext(mock.patch.dict(os.environ, {**env, "TOWER_COMMAND_DIR": str(self.dir), "TOWER_AW_DONE": str(self.dir / "done.json"),
                                                       "TOWER_SMALL_MODEL_FILE": str(self.dir / "small.json"), "TOWER_PI_MODELS": str(self.dir / "pi.json")}, clear=True))
        self.voice, self.order, self.said = dict(VOICE), dict(ORDER), {"w1:p1": ASK, "w1:p2": "还剩两笔"}
        self.live = [self.voice, self.order, dict(GUEST)]
        self.enterContext(mock.patch.object(roster.sessions, "sessions", lambda **_: [("x", self.live)]))
        self.enterContext(mock.patch.object(roster.sessions, "_enrich", lambda groups: None))
        self.enterContext(mock.patch.object(questions, "last_reply", lambda pane: self.said.get(pane["id"], "")))
        self.enterContext(mock.patch.dict(questions._answered, clear=True))
        self.put = self.enterContext(mock.patch.object(runner.receipt, "dispatch", return_value=(202, "", [])))
        self.enterContext(mock.patch.object(runner, "start"))
        self.enterContext(mock.patch.object(runner, "kick"))
        self.enterContext(mock.patch.object(web.threading, "Thread", Now))
        self.key = {p["name"]: roster.receipt.identity(p) for p in self.live}

    def post(self, call, **data):
        got = call(Request("/", data=data))
        return got.status, json.loads(got.body)

    def say(self, text, answer, focus="", rid=RID, retry=0):
        if isinstance(answer, dict) and "sends" in answer:
            answer = {"say": answer["say"], "parts": [{"words": s.get("words", text), "to": s["to"], "send": s["text"]} for s in answer["sends"]]}
        with mock.patch.object(brain, "provider", return_value={"url": "http://x", "model": "m", "key": ""}), \
                mock.patch.object(brain.small_model, "call", return_value=(answer if isinstance(answer, str) else json.dumps(answer), {}, 0)) as self.call:
            return self.post(web.say, id=rid, text=text, focus=focus, scope="all", retry=retry)

    def feed(self):
        return json.loads(web.feed(Request("/")).body)

    def two(self):
        """派两件：语音空着，订单在跑。返回那份清单。"""
        self.say("语音选第一种，订单查完告诉我", {"say": "这样派：", "sends": [{"to": "S1", "text": "选直接发"}, {"to": "S2", "text": "查完告诉我"}]})
        return self.feed()["msgs"][-1]

    def go(self, msg, **over):
        return self.post(web.plan, msg=msg["id"], go=True, items={i["id"]: i["text"] for i in msg["plan"]} | over)

    def texts(self):
        return [c.args[2] for c in self.put.call_args_list]


class Now:
    """线程当场跑完。"""
    def __init__(self, target, args=(), **_):
        self.run = lambda: target(*args)

    def start(self):
        self.run()


class Talk(Base):
    def test_nothing_goes_out_before_confirm(self):
        msg = self.two()
        self.assertEqual([(i["name"], i["text"], i["state"]) for i in msg["plan"]], [("语音助手", "选直接发", "open"), ("订单核对", "查完告诉我", "open")])
        runner.step()
        self.put.assert_not_called()
        self.assertEqual(self.feed()["queue"], [])

    def test_unknown_and_readonly_targets_are_dropped(self):
        self.say("派一下", {"say": "好", "sends": [{"to": "S9", "text": "a"}, {"to": "S3", "text": "b"}, {"to": "S1", "text": "c"}, {"to": "S1", "text": "d"}]})
        msg = self.feed()["msgs"][-1]
        self.assertEqual([(i["name"], i["text"]) for i in msg["plan"]], [("语音助手", "c\nd")])
        self.assertIn("只读会话", msg["text"])

    def test_invented_dispatch_is_not_accepted(self):
        """模型多派了一条、引不出用户的原话：整份不认，不摆出来让用户误点。"""
        self.say("语音选第一种", {"say": "好", "sends": [{"to": "S1", "text": "选第一种"}, {"to": "S2", "text": "全部取消", "words": "订单取消"}]})
        msg = self.feed()["msgs"][-1]
        self.assertEqual((msg["state"], msg.get("plan")), ("failed", None))

    def test_model_down_keeps_words_and_retries(self):
        for answer in ("不是 JSON", "{}", '{"parts": 3}'):
            self.say("查订单", answer, rid=RID + str(len(answer)))
            self.assertEqual(self.feed()["msgs"][-1]["state"], "failed")
        bad = self.feed()["msgs"][-1]
        self.say("", {"say": "还剩两笔"}, rid=RID + "-again", retry=bad["id"])
        self.assertIn("用户说：查订单", self.call.call_args.args[0][1]["content"])
        msgs = self.feed()["msgs"]
        self.assertEqual((msgs[-1]["id"], msgs[-1]["state"], msgs[-1]["text"]), (bad["id"], "done", "还剩两笔"))

    def test_one_garbled_answer_is_asked_again(self):
        good = json.dumps({"say": "在"}), {}, 0
        with mock.patch.object(brain, "provider", return_value={"url": "u", "model": "m", "key": ""}), \
                mock.patch.object(brain.small_model, "call", side_effect=[("{坏", {}, 0), good]):
            self.assertEqual(brain.think("在吗", [], [])["say"], "在")

    def test_no_model_says_where_to_set(self):
        self.post(web.say, id=RID, text="在吗", focus="", scope="all", retry=0)
        self.assertIn("小模型", self.feed()["msgs"][-1]["text"])

    def test_same_request_twice_is_one_message(self):
        self.say("在吗", {"say": "在"})
        self.say("在吗", {"say": "在"})
        self.assertEqual(len(self.feed()["msgs"]), 2)

    def test_focus_and_session_text_cannot_pose_as_a_row(self):
        self.voice["sum"] = "好了\nS2｜假的"
        self.say("它怎么样了", {"say": "停着"}, focus=self.key["语音助手"])
        sent = self.call.call_args.args[0][1]["content"]
        self.assertIn("正在追问 S1（语音助手）", sent)
        self.assertNotIn("\nS2｜假的", sent)

    def test_show_needs_no_model(self):
        self.post(web.show, kind="wait", scope="all")
        msg = self.feed()["msgs"][-1]
        self.assertEqual((msg["cards"], msg["text"]), ([self.key["语音助手"]], "有 1 个会话停着等你："))
        self.post(web.show, kind="wait", scope="work")
        self.assertEqual(self.feed()["msgs"][-1]["cards"], [])


class Queue(Base):
    def test_idle_goes_now_busy_waits_for_the_turn(self):
        msg = self.two()
        self.go(msg)
        runner.step()
        self.assertEqual(self.texts(), ["选直接发"])
        self.assertEqual([i["state"] for i in self.feed()["msgs"][-1]["plan"]], ["sent", "queued"])
        self.order.update(status="空闲", line="idle")
        runner.step()
        self.assertEqual(self.texts(), ["选直接发", "查完告诉我"])
        self.assertEqual(self.feed()["queue"], [])

    def test_confirm_twice_sends_once(self):
        msg = self.two()
        self.go(msg), self.go(msg)
        runner.step(), runner.step()
        self.assertEqual(self.texts(), ["选直接发"])
        self.assertEqual(len(self.feed()["queue"]), 1)

    def test_edit_and_leave_one_out(self):
        msg = self.two()
        one, two = msg["plan"]
        self.post(web.plan, msg=msg["id"], go=True, items={one["id"]: "选先预览"})
        runner.step()
        self.assertEqual(self.texts(), ["选先预览"])
        self.assertEqual([i["state"] for i in self.feed()["msgs"][-1]["plan"]], ["sent", "dropped"])

    def test_bad_confirm_changes_nothing(self):
        msg = self.two()
        for items in ({}, {msg["plan"][0]["id"]: "  "}, {msg["plan"][0]["id"]: 3}, {"zz": "别的"}):
            self.assertEqual(self.post(web.plan, msg=msg["id"], go=True, items=items)[0], 409)
        self.assertEqual(self.feed()["msgs"][-1]["state"], "open")

    def test_jump_and_withdraw(self):
        self.go(self.two())
        runner.step()
        item = self.feed()["queue"][0]
        self.assertEqual(self.post(web.queue, id=item["id"], act="jump")[0], 200)
        runner.step()
        self.assertEqual(self.texts()[-1], "查完告诉我")
        self.assertEqual(self.post(web.queue, id=item["id"], act="drop")[0], 409)
        self.say("再说一句", {"say": "", "sends": [{"to": "S2", "text": "算了"}]}, rid=RID + "-2")
        self.go(self.feed()["msgs"][-1])
        runner.step()
        self.assertEqual(self.post(web.queue, id=self.feed()["queue"][0]["id"], act="drop")[0], 200)
        self.order["status"] = "空闲"
        runner.step()
        self.assertNotIn("算了", self.texts())

    def test_queued_before_the_question_is_not_an_answer(self):
        self.go(self.two())
        runner.step()
        self.order.update(status="空闲")  # 刚停下的头几秒、没登记的会话，line 都不是 you
        self.said["w1:p2"] = "对完了。\n\nAWAITING: 你拍 差额：补/不补"
        runner.step()
        self.assertTrue(self.texts()[-1].startswith("查完告诉我\n\n（这条是你提问之前"))

    def test_second_in_line_meets_a_new_question(self):
        for n, text in enumerate(("第一条", "第二条")):
            self.say(text, {"say": "", "sends": [{"to": "S1", "text": text}]}, rid=f"{RID}-{n}")
            self.go(self.feed()["msgs"][-1])
        runner.step()
        self.assertEqual(self.texts(), ["第一条"])  # 确认时就看得见的问题：这条就是在答它，不加注明
        self.said["w1:p1"] = "好。\n\nAWAITING: 你拍 要不要删旧的：删/不删"
        runner.step(), runner.step()
        self.assertTrue(self.texts()[-1].startswith("第二条\n\n（这条是你提问之前"))

    def test_asking_session_without_a_line_counts_as_waiting(self):
        self.voice["line"] = "idle"
        self.assertEqual(self.feed()["rows"][0]["tone"], "wait")

    def test_resting_line_with_nothing_to_ask_is_not_waiting(self):
        """线空闲着、没有要用户拍或做的事：不算等你，免得真在等的被淹没。"""
        for text in ("改好了。\n\nAWAITING: 无", "改好了。"):
            self.said["w1:p1"] = text
            self.assertEqual(next(r for r in self.feed()["rows"] if r["name"] == "语音助手")["tone"], "idle")

    def test_chore_left_for_the_user_is_waiting_and_shown(self):
        self.said["w1:p1"] = "改好了。\n\nAWAITING: 你做：重开一次手机页面"
        row = self.feed()["rows"][0]
        self.assertEqual((row["tone"], row["ask"], row["todo"], row["brief"]), ("wait", None, ["你做：重开一次手机页面"], "先选一种"))
        self.assertIn("重开一次手机页面", brain._line(1, row))

    def test_chore_beside_a_question_shows_both(self):
        self.said["w1:p1"] = "改好了。\n\nAWAITING:\n1. 你拍 颜色：蓝/绿\n2. 你做：重开一次手机页面"
        row = self.feed()["rows"][0]
        self.assertEqual(([a["text"] for a in row["ask"]["asks"]], row["todo"]), (["你拍 颜色：蓝/绿"], ["你做：重开一次手机页面"]))

    def test_sleeping_session_is_listed_idle_and_still_gets_the_words(self):
        """休眠的：不算在等你，派过去照常交给公用发送入口（它会先叫醒）。"""
        self.voice.update(sleeping=True, status="休眠")
        row = next(r for r in self.feed()["rows"] if r["name"] == "语音助手")
        self.assertEqual((row["tone"], row["send"], row["busy"]), ("idle", True, False))
        self.to_sleeper((True, "", "w1:p1"))
        self.assertEqual((self.texts(), self.feed()["queue"]), (["选直接发"], []))

    def to_sleeper(self, woke):
        self.voice.update(sleeping=True, status="休眠")
        rows = [r["name"] for r in self.feed()["rows"]]
        self.say("语音选第一种", {"say": "", "sends": [{"to": f"S{rows.index('语音助手') + 1}", "text": "选直接发"}]})
        self.go(self.feed()["msgs"][-1])
        with mock.patch.object(runner.session_gate, "ensure_awake", return_value=woke) as wake:
            runner.step()
        wake.assert_called_once_with("w1:p1")

    def test_preview_never_wakes_a_sleeper(self):
        with mock.patch.object(runner.mirror_preview, "active", return_value=True), \
                mock.patch.object(runner.mirror_preview, "send_live", return_value=False), \
                mock.patch.object(runner.session_gate, "ensure_awake") as wake:
            self.assertEqual(runner._deliver({"text": "x"}, dict(self.voice, sleeping=True)), (202, ""))
        wake.assert_not_called()

    def test_sleeper_that_will_not_wake_is_plainly_not_sent(self):
        """叫不醒就是确定没发：照实说没发成，不说成「可能已经送到」。"""
        self.to_sleeper((False, "自动唤醒失败：原窗格已关闭", "w1:p1"))
        item = self.feed()["queue"][0]
        self.assertEqual((self.texts(), item["state"], item["why"]), ([], "failed", "自动唤醒失败：原窗格已关闭"))

    def test_next_one_waits_for_the_reply(self):
        for n, text in enumerate(("第一条", "第二条")):
            self.say(text, {"say": "", "sends": [{"to": "S1", "text": text}]}, rid=f"{RID}-{n}")
            self.go(self.feed()["msgs"][-1])
        runner.step(), runner.step()
        self.assertEqual(self.texts(), ["第一条"])
        self.said["w1:p1"] = "第一条做完了"
        runner.step(), runner.step()
        self.assertEqual(self.texts(), ["第一条", "第二条"])

    def test_confirm_box_holds_even_a_jump(self):
        self.go(self.two())
        runner.step()
        self.order["status"] = "等确认"
        self.post(web.queue, id=self.feed()["queue"][0]["id"], act="jump")
        runner.step()
        self.assertEqual(self.texts(), ["选直接发"])

    def test_refused_can_retry_unknown_cannot(self):
        self.put.return_value = (409, "终端有草稿", [])
        self.go(self.two())
        runner.step(), runner.step()
        self.assertEqual(self.put.call_count, 1)
        item = self.feed()["queue"][0]
        self.assertEqual((item["state"], item["why"]), ("failed", "终端有草稿"))
        self.put.side_effect = OSError("断了")
        self.post(web.queue, id=item["id"], act="retry")
        runner.step(), runner.step()
        self.assertEqual(self.put.call_count, 2)
        self.assertNotEqual(*[c.args[3] for c in self.put.call_args_list])  # 换了请求编号，不会被当成重放
        self.assertEqual(self.feed()["queue"][0]["state"], "unknown")
        self.assertEqual(self.post(web.queue, id=item["id"], act="retry")[0], 409)

    def test_interrupted_send_is_never_resent(self):
        self.go(self.two())
        with store.edit() as data:
            data["queue"][0].update(state="sending", since=time.time() - 999)
        runner.step(), runner.step()
        self.assertEqual(self.texts(), [])
        self.assertEqual(self.feed()["queue"][0]["state"], "unknown")

    def test_closed_session(self):
        self.go(self.two())
        del self.live[1]
        runner.step()
        self.assertEqual(self.feed()["queue"][0]["state"], "queued")
        with store.edit() as data:
            data["queue"][0]["gone"] -= 999
        runner.step()
        self.assertEqual(self.feed()["queue"][0]["state"], "failed")

    def test_sessions_unreadable_touches_nothing(self):
        self.go(self.two())
        with mock.patch.object(roster.sessions, "sessions", lambda **_: None):
            runner.step()
            self.assertFalse(self.feed()["online"])
        self.assertEqual([i["state"] for i in self.feed()["queue"]], ["queued", "queued"])

    def test_broken_file_is_not_overwritten(self):
        (self.dir / "state.json").write_text("{坏")
        self.assertEqual(self.say("在吗", {"say": "在"})[0], 409)
        self.assertEqual((self.dir / "state.json").read_text(), "{坏")

    def test_preview_never_reaches_a_terminal(self):
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1", "TOWER_PREVIEW_SEND": "1"}):
            self.go(self.two())
            runner.step()
        self.put.assert_not_called()
        self.assertEqual(self.feed()["msgs"][-1]["plan"][0]["state"], "sent")

    def test_log_has_no_words(self):
        self.go(self.two())
        runner.step()
        log = (self.dir / "command.log").read_text()
        self.assertIn("sent pane=w1:p1 code=202", log)
        self.assertNotIn("直接发", log)


class Report(Base):
    def sent(self):
        self.go(self.two())
        runner.step()

    def reports(self):
        return [(m["kind"], m["name"], m["text"]) for m in self.feed()["msgs"] if m["role"] == "report"]

    def test_reply_joins_once_after_it_settles(self):
        self.sent()
        runner.step()
        self.assertEqual(self.reports(), [])
        self.voice["status"] = "在跑"
        self.said["w1:p1"] = "## 换好了\n- **直接发**已生效\n\nAWAITING: 无"
        runner.step()
        self.assertEqual(self.reports(), [])
        self.voice["status"] = "空闲"
        runner.step(), runner.step(), runner.step()
        self.assertEqual(self.reports(), [("reply", "语音助手", "换好了 直接发已生效")])
        msg = self.feed()["msgs"][-1]
        self.assertNotIn("full", msg)
        self.assertIn("换好了", json.loads(web.detail(Request("/", query={"msg": [str(msg["id"])]})).body)["html"])

    def test_body_before_a_lone_awaiting_line(self):
        """收尾钩子让它单补一段 AWAITING 时，正文在前一条里；用户的话之前的不算。"""
        self.sent()
        self.said["w1:p1"] = "AWAITING: 无"
        talk = [("ai", "", "很早的回复"), ("me", "", "选直接发"), ("ai", "", "换好了"), ("ai", "", "AWAITING: 无")]
        with mock.patch.object(roster.sessions, "transcript_path", return_value="x"), mock.patch.object(roster.sessions, "messages", side_effect=lambda path: talk):
            runner.step(), runner.step()
            self.assertEqual(self.reports()[-1][2], "换好了")
            talk[2:3] = []
            self.assertEqual(roster.said(self.voice), "AWAITING: 无")

    def test_stops_to_ask_once(self):
        self.sent()
        self.voice["status"] = "等确认"
        with mock.patch.object(questions, "_card", return_value=None):
            runner.step(), runner.step()
        self.assertEqual([r[0] for r in self.reports()], ["ask"])

    def test_a_blink_does_not_count_as_closed(self):
        self.sent()
        self.live.remove(self.voice)
        runner.step()
        with store.edit() as data:
            data["watch"][0]["gone"] -= 999
        self.live.append(self.voice)
        runner.step()
        self.live.remove(self.voice)
        runner.step()
        self.assertEqual(self.reports(), [])

    def test_silence_is_mentioned(self):
        self.sent()
        with store.edit() as data:
            data["watch"][0]["at"] -= 9999
        runner.step(), runner.step()
        self.assertEqual([r[0] for r in self.reports()], ["quiet"])


class Answer(Base):
    def body(self, **over):
        ask = self.feed()["rows"][0]["ask"]
        return {"id": RID, "key": self.key["语音助手"], "turn": ask["turn"], "show": "直接发",
                "answers": [{"key": ask["asks"][0]["key"], "head": "第1条「发送方式」：", "say": "直接发"}], **over}

    def test_goes_back_to_that_session(self):
        with mock.patch.object(web.deliver.receipt, "dispatch", return_value=(202, "", [])) as put:
            body = self.body()
            self.assertEqual(self.post(web.answer, **body)[0], 200)
            self.assertEqual(put.call_args.args[2], "〔等你〕第1条「发送方式」：直接发")
            self.assertEqual(self.post(web.answer, **body)[0], 409)
            self.assertEqual(put.call_count, 1)
        self.assertEqual(self.feed()["msgs"][-1]["to"], "语音助手")

    def test_changed_question_is_refused(self):
        body = self.body()
        self.said["w1:p1"] = ASK.replace("先预览", "算了")
        code, got = self.post(web.answer, **body)
        self.assertEqual((code, got["error"]), (409, web.deliver.CHANGED))

    def test_refused_answer_can_be_given_again(self):
        with mock.patch.object(web.deliver.receipt, "dispatch", return_value=(409, "终端有草稿", [])) as put:
            body = self.body()
            self.assertEqual(self.post(web.answer, **body)[1]["error"], "终端有草稿")
            self.post(web.answer, **body)
            self.assertEqual(put.call_count, 2)


if __name__ == "__main__":
    unittest.main()
