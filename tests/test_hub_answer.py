"""总管处答题：问的是什么读得对、只送给自己的下属、对方问题变了不送、两台设备不重复送。"""
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

from tower_plugins.hub_answer import deliver, hooks, questions, told

BOSS = {"id": "w1:p1", "sid": "boss-session", "agent": "claude", "name": "个人总管", "hub": "personal", "status": "空闲"}
KID = {"id": "w1:p2", "sid": "s2", "agent": "claude", "name": "#3 列表页", "hub": "personal", "status": "空闲"}
OTHER = {"id": "w1:p3", "sid": "s3", "agent": "claude", "name": "#4 别处的线", "hub": "work", "status": "空闲"}
SAID = """**做好了。**

AWAITING:
1. 你拍 新样式：选 A（建议）/选 B
  选 A：手机上更省地方
  选 B：字更大
2. 你做：刷新页面
3. 等部署台合并
4. 你拍 带不带图片：带/不带
"""
CARD = {"id": "q1", "q": "要不要清缓存？", "opts": [{"n": 1, "t": "不清", "d": "也能修好"}, {"n": 2, "t": "清掉"}, {"n": 3, "t": "Type something", "type": True}], "free": True}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        env = {k: v for k, v in os.environ.items() if k not in ("TOWER_PREVIEW", "TOWER_PREVIEW_SEND")}
        self.enterContext(mock.patch.dict(os.environ, {**env, "TOWER_HUB_ANSWER_LOG": str(self.dir / "a.log"), "TOWER_AW_DONE": str(self.dir / "done.json"),
                                                       "TOWER_BOTS_FILE": str(self.dir / "bots.json")}, clear=True))
        self.said, self.kid = SAID, dict(KID)
        self.enterContext(mock.patch.object(questions.store, "load", lambda: {"bots": {}, "gone": []}))
        self.enterContext(mock.patch.object(questions, "last_reply", lambda pane: self.said))
        self.enterContext(mock.patch.object(questions.sess, "sessions", lambda **_: [("x", [BOSS, self.kid, OTHER])]))
        self.put = self.enterContext(mock.patch.object(deliver.receipt, "dispatch", return_value=(202, "", [])))
        self.enterContext(mock.patch.dict(questions._answered, clear=True))
        self.enterContext(mock.patch.object(questions, "CARD_TTL", 0))

    def body(self, n=0, say="选 A（建议）", **over):
        g = questions.read(self.kid)
        ask = g["asks"][n]
        return {"id": "ha-abcdef-123456", "boss": BOSS["id"], "pane": g["pane"], "identity": g["identity"], "turn": g["turn"],
                "answers": [{"key": ask["key"], "head": f"第{ask['n']}条「题」：", "say": say}], **over}


class Read(Base):
    def test_only_questions_with_notes_and_numbers(self):
        """「你做」和等别人的不算在问；编号照原文，说明跟着自己那条走。"""
        asks = questions.read(KID)["asks"]
        self.assertEqual([(a["n"], a["text"]) for a in asks], [(1, "你拍 新样式：选 A（建议）/选 B"), (4, "你拍 带不带图片：带/不带")])
        self.assertEqual([len(a["notes"]) for a in asks], [2, 0])

    def test_todo_items_only_when_asked_for(self):
        """右栏要能回「做完了」：开了开关才带「你做」，编号照原文；没开时跟以前一样。"""
        self.assertEqual([(a["n"], a.get("todo", False)) for a in hooks.asked(KID)["asks"]], [(1, False), (2, True), (4, False)])
        self.assertFalse(any("todo" in a for a in questions.read(KID)["asks"]))
        self.assertEqual(hooks.asked({**KID, "status": "在跑"}), {})
        self.said = "AWAITING: 你做：刷新页面"
        self.assertIsNone(questions.read(KID))
        self.assertEqual(len(hooks.asked(KID)["asks"]), 1)

    def test_one_line_and_inline_numbers(self):
        self.said = "AWAITING: 1. 你拍 甲：做/不做 2. 你拍 乙：合/不合"
        self.assertEqual([a["n"] for a in questions.read(KID)["asks"]], [1, 2])
        self.said = "AWAITING: 你拍 甲：做/不做\n  做：马上开始"
        self.assertEqual([(a["n"], a["notes"]) for a in questions.read(KID)["asks"]], [(1, ["做：马上开始"])])

    def test_nothing_to_ask(self):
        for said in ("AWAITING: 无", "做好了", "", "AWAITING:\n1. 无需你操作"):
            self.said = said
            self.assertIsNone(questions.read(KID), said)
        self.said = SAID
        for over in ({"status": "在跑"}, {"sleeping": True}, {"readonly": True}, {"sid": ""}):
            self.assertIsNone(questions.read({**KID, **over}), over)

    def test_numbers_follow_the_text(self):
        """从 2 开始、跳号、圈号都照原文；缩进的「1. 2.」是上一条的说明，不是另一件事。"""
        self.said = "AWAITING:\n2. 你拍 甲：做/不做\n  1. 做：马上\n  2. 不做：放着\n3. 你拍 乙：合/不合\n3. 你拍 乙：合/不合"
        self.assertEqual([(a["n"], len(a["notes"])) for a in questions.read(KID)["asks"]], [(2, 2), (3, 0)])
        self.said = "AWAITING:\n9. 你拍 甲：做/不做\n10. 你做：刷新\n11. 你拍 乙：合/不合"
        self.assertEqual([(a["n"], a["text"]) for a in questions.read(KID)["asks"]], [(9, "你拍 甲：做/不做"), (11, "你拍 乙：合/不合")])
        self.said = "AWAITING:\n  1. 你拍 甲：做/不做\n  2. 你拍 乙：合/不合"
        self.assertEqual([a["n"] for a in questions.read(KID)["asks"]], [1, 2])
        self.said = "AWAITING: ① 你拍 甲：做/不做 ② 你拍 乙：合/不合"
        self.assertEqual([a["n"] for a in questions.read(KID)["asks"]], [1, 2])

    def test_ticked_item_is_gone(self):
        key = questions.read(KID)["asks"][0]["key"]
        with mock.patch.object(questions.awaiting_done, "marks", return_value={key}):
            self.assertEqual([a["n"] for a in questions.read(KID)["asks"]], [4])

    def test_blocked_kinds(self):
        pane = {**KID, "status": "等确认"}
        with mock.patch.object(questions.appr, "card", return_value=CARD):
            ask = questions.read(pane)["asks"][0]
            self.assertEqual(([o["n"] for o in ask["opts"]], ask["free"], ask["visit"]), ([1, 2], True, False))
        for over in ({"id": None}, {"multi": True}, {"qs": [{}, {}]}, {"review": True}, {"opts": []}):
            with mock.patch.object(questions.appr, "card", return_value={**CARD, **over}):
                ask = questions.read(pane)["asks"][0]
                self.assertEqual((ask["opts"], ask["free"], ask["visit"]), ([], False, True), over)

    def test_listing_keeps_hubs_apart(self):
        tasks = [{"id": p["id"], "hub": p["hub"], "waiting": True} for p in (KID, OTHER)]
        with mock.patch.object(questions.snapshot, "snapshot", return_value={"tasks": tasks}):
            self.assertEqual([r["pane"] for r in questions.listing("personal")], [KID["id"]])
            self.assertEqual([r["pane"] for r in questions.listing("work")], [OTHER["id"]])

    def test_listing_includes_todo_and_other_waiting_items(self):
        """总管「下属在问」要把你拍、你做、等指令/别的会话完成全部放进去，只拦无/无需操作。"""
        tasks = [{"id": KID["id"], "hub": "personal", "waiting": True}]
        with mock.patch.object(questions.snapshot, "snapshot", return_value={"tasks": tasks}):
            rows = questions.listing("personal")
            self.assertEqual(len(rows), 1)
            self.assertEqual(
                [(a["n"], a.get("todo", False)) for a in rows[0]["asks"]],
                [(1, False), (2, True), (3, False), (4, False)],
            )
            # 纯「你做：」会话也要出现在总管列表里
            self.said = "AWAITING:\n1. 你做：刷新已开页面\n2. 无需你操作"
            rows2 = questions.listing("personal")
            self.assertEqual(len(rows2), 1)
            self.assertEqual([(a["n"], a["text"], a.get("todo", False)) for a in rows2[0]["asks"]], [(1, "你做：刷新已开页面", True)])

            # 纯「等别的会话完成」（snapshot 判 waiting=False, state="idle"）也必须放进总管列表，running/sleeping 除外
            self.said = "AWAITING:\n1. 等部署台合并"
            with mock.patch.object(questions.snapshot, "snapshot", return_value={"tasks": [{"id": KID["id"], "hub": "personal", "waiting": False, "state": "idle"}]}):
                rows3 = questions.listing("personal")
                self.assertEqual(len(rows3), 1)
                self.assertEqual([(a["n"], a["text"]) for a in rows3[0]["asks"]], [(1, "等部署台合并")])
            for skip_state in ("running", "sleeping"):
                with mock.patch.object(questions.snapshot, "snapshot", return_value={"tasks": [{"id": KID["id"], "hub": "personal", "waiting": False, "state": skip_state}]}):
                    self.assertEqual(questions.listing("personal"), [])

    def test_deliver_accepts_other_and_todo_items(self):
        """总管处可直接送出「你做」的「做完了」与「等别的会话完成」的指导回复。"""
        g = questions.read(KID, todo=True, include_other=True)
        todo_ask = next(a for a in g["asks"] if a["n"] == 2)
        other_ask = next(a for a in g["asks"] if a["n"] == 3)
        body = {
            "id": "ha-todo-other-1234",
            "boss": BOSS["id"],
            "pane": g["pane"],
            "identity": g["identity"],
            "turn": g["turn"],
            "answers": [
                {"key": todo_ask["key"], "head": "第2条「刷新页面」：", "say": "做完了"},
                {"key": other_ask["key"], "head": "第3条「等部署台合并」：", "say": "先不用等了，直接往下做"},
            ],
        }
        self.assertEqual(deliver.send(body), (200, {"ok": True}))
        self.assertIn("做完了", self.put.call_args.args[2])
        self.assertIn("先不用等了，直接往下做", self.put.call_args.args[2])

    def test_bar_only_for_boss_owner(self):
        self.assertIn("haBar", hooks.chat_notice(BOSS, {}, "tok", False))
        for args in ((KID, {}, "tok", False), (BOSS, {}, "tok", True), (BOSS, {}, "", False)):
            self.assertEqual(hooks.chat_notice(*args), "")


class LastReply(unittest.TestCase):
    def test_reads_again_only_when_file_changes(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as f, mock.patch.dict(questions._texts, clear=True), \
                mock.patch.object(questions.sess, "transcript_path", return_value=f.name), \
                mock.patch.object(questions.sess, "messages", return_value=[("me", "", "问", 1), ("ai", "", "答", 2)]) as read:
            self.assertEqual([questions.last_reply(KID) for _ in range(3)], ["答"] * 3)
            self.assertEqual(read.call_count, 1)
            f.write("x")
            f.flush()
            read.return_value = [("ai", "", "答", 2), ("me", "", "好", 3)]  # 用户已经回过它
            self.assertEqual(questions.last_reply(KID), "")

    def test_failed_read_is_not_remembered(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl") as f, mock.patch.dict(questions._texts, clear=True), \
                mock.patch.object(questions.sess, "transcript_path", return_value=f.name), \
                mock.patch.object(questions.sess, "messages", side_effect=[None, [("ai", "", "答", 2)]]):
            self.assertEqual([questions.last_reply(KID), questions.last_reply(KID)], ["", "答"])


class Send(Base):
    def test_delivers_in_the_usual_wording(self):
        self.assertEqual(deliver.send(self.body()), (200, {"ok": True}))
        args = self.put.call_args.args
        self.assertEqual((args[1]["id"], args[2], args[4]), (KID["id"], "〔等你〕第1条「题」：选 A（建议）", questions.receipt.identity(KID)))

    def test_choice_and_todo_go_together(self):
        body = self.body()
        todo = hooks.asked(KID)["asks"][1]
        body["answers"].append({"key": todo["key"], "head": "第2条「你做：刷新页面」：", "say": "做完了"})
        self.assertEqual(deliver.send(body)[0], 200)
        self.assertEqual(self.put.call_args.args[2], "〔等你〕第1条「题」：选 A（建议）\n〔等你〕第2条「你做：刷新页面」：做完了")
        self.assertEqual(deliver.send({**body, "id": "ha-abcdef-888888", "answers": body["answers"][1:]})[0], 409)  # 同一件不送第二遍

    def test_second_device_is_too_late(self):
        body = self.body()
        deliver.send(body)
        self.assertEqual(deliver.send({**body, "id": "ha-abcdef-999999"})[0], 409)
        self.assertEqual(self.put.call_count, 1)

    def test_changed_question_is_not_sent(self):
        body = self.body()
        self.said = SAID.replace("新样式", "新颜色")
        code, got = deliver.send(body)
        self.assertEqual((code, got["changed"]), (409, True))
        self.said = SAID
        self.kid["status"] = "在跑"
        self.assertEqual(deliver.send(body)[0], 409)
        self.put.assert_not_called()

    def test_only_own_subordinates(self):
        body = self.body()
        for over in ({"pane": OTHER["id"]}, {"boss": KID["id"]}, {"pane": "w1:p9"}):
            self.assertEqual(deliver.send({**body, **over})[0], 404, over)
        self.put.assert_not_called()

    def test_failed_can_retry_but_unsure_cannot(self):
        self.put.return_value = (409, "输入框里有没发的字", [])
        self.assertEqual(deliver.send(self.body())[1], {"error": "输入框里有没发的字", "changed": False})
        for code in (502, 504, 500):
            questions._answered.clear()
            self.put.reset_mock()
            self.put.return_value = (code, "没响应", [])
            body = self.body()
            self.assertEqual(deliver.send(body), (502, {"error": deliver.UNSURE, "changed": False}))
            self.assertEqual(deliver.send({**body, "id": "ha-abcdef-777777"})[1].get("changed"), True)
            self.assertEqual(self.put.call_count, 1, code)
        questions._answered.clear()
        self.put.side_effect = RuntimeError("断了")
        body = self.body()
        with self.assertRaises(RuntimeError):
            deliver.send(body)
        self.assertEqual(deliver.send(body)[0], 409)

    def test_picks_in_the_prompt(self):
        self.kid["status"] = "等确认"
        with mock.patch.object(questions.appr, "card", return_value=CARD), \
                mock.patch.object(deliver.appr, "choose", return_value=(202, "")) as choose, \
                mock.patch.object(deliver.askq_send, "submit", return_value=(202, "")) as submit:
            g = questions.read(self.kid)
            body = {"id": "ha-abcdef-123456", "boss": BOSS["id"], "pane": g["pane"], "identity": g["identity"], "turn": g["turn"],
                    "answers": [{"key": g["asks"][0]["key"], "pick": 2}]}
            self.assertEqual(deliver.send(body)[0], 200)
            choose.assert_called_once_with(self.kid, 2, ("q1", "清掉"))
            questions._answered.clear()
            body["answers"] = [{"key": g["asks"][0]["key"], "head": "第1条：", "say": " 先别清 "}]
            self.assertEqual(deliver.send(body)[0], 200)
            self.assertEqual(submit.call_args.args[1], {"q": CARD["q"], "answers": [[]], "texts": ["先别清"]})
        self.put.assert_not_called()

    def test_permission_prompt_popping_up_late_is_not_pressed(self):
        """核对完到按键之间，原会话答完并弹出了权限确认：编号和文字对不上，一个键都不按。"""
        perm = {"q": "Do you want to proceed?", "opts": [{"n": 1, "t": "Yes"}, {"n": 2, "t": "No"}]}
        appr = questions.appr
        pane = {**KID, "status": appr.BLOCKED}
        with mock.patch.object(appr, "read_screen", return_value="Do you want to proceed?\n1. Yes\n2. No"), mock.patch.object(appr, "_build", return_value=perm), \
                mock.patch.object(appr.subprocess, "run", return_value=mock.Mock(returncode=0)) as press:
            self.assertEqual(appr.choose(pane, 1, ("q1", "不清"))[0], 409)
            self.assertEqual(appr.choose(pane, 1, ("q1", "Yes"))[0], 409)
            press.assert_not_called()
            self.assertEqual(appr.choose(pane, 1)[0], 202)  # 会话页自己点的照旧

    def test_hub_is_told_quietly_and_once(self):
        """送到了给总管留一笔：不另投递；钩子取一次就没了；没送到的不留。"""
        self.put.return_value = (409, "在忙", [])
        deliver.send(self.body())
        self.assertEqual(told.take("boss-session"), "")
        self.put.reset_mock(return_value=True)
        self.put.return_value = (202, "", [])
        self.assertEqual(deliver.send(self.body())[0], 200)
        self.assertEqual([c.args[1]["id"] for c in self.put.call_args_list], [KID["id"]])  # 只发给下属
        self.assertIn("#3 列表页：第1条「题」：选 A（建议）", told.take("boss-session"))
        self.assertEqual(told.take("boss-session"), "")
        self.assertEqual([p.name for p in (self.dir / "hub-answer").iterdir()], [".lock"])

    def test_note_failure_does_not_look_unsent(self):
        with mock.patch.object(told, "note", side_effect=ValueError):
            self.assertEqual(deliver.send(self.body())[0], 200)

    def test_long_batches_say_what_was_cut(self):
        told.note("boss-session", "#3", ["长" * 400, *(f"第{n}题" for n in range(1, 25)), "坏字符\ud800"])
        text = told.take("boss-session")
        self.assertTrue("更早的 6 条略" in text and "第24题" in text and "坏字符" in text)
        told.note("boss-session", "#3", ["长" * 400, "后一题"])
        text = told.take("boss-session")
        self.assertTrue("已截短" in text and "#3：后一题" in text)

    def test_abandoned_notes_are_swept(self):
        told.note("gone-session", "#3", ["做"])
        os.utime(self.dir / "hub-answer/gone-session", (1, 1))
        told.note("boss-session", "#3", ["做"])
        self.assertEqual(sorted(p.name for p in (self.dir / "hub-answer").iterdir()), [".lock", "boss-session"])

    def test_nothing_lost_or_doubled_when_racing(self):
        got, stop = [], threading.Event()

        def reader():
            while not stop.is_set():
                got.append(told.take("boss-session"))
        readers = [threading.Thread(target=reader) for _ in range(2)]
        writers = [threading.Thread(target=lambda k=k: [told.note("boss-session", "#3", [f"<{k}-{n}>"]) for n in range(150)]) for k in "ab"]
        with mock.patch.object(told, "LINES", 1000):
            for t in readers + writers:
                t.start()
            for t in writers:
                t.join()
            stop.set()
            for t in readers:
                t.join()
            got.append(told.take("boss-session"))
        self.assertEqual(sorted(re.findall(r"<[ab]-\d+>", "".join(got))), sorted(f"<{k}-{n}>" for k in "ab" for n in range(150)))

    def test_old_notes_are_dropped(self):
        with mock.patch.object(told.time, "time", return_value=1000):
            told.note("boss-session", "#3", ["做"])
        self.assertEqual(told.take("boss-session"), "")
        self.assertEqual((told.note("../../x", "a", ["b"]), told.take("../../x")), (False, ""))

    def test_preview_never_touches_terminal(self):
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1", "TOWER_PREVIEW_SEND": "1"}):
            self.assertEqual(deliver.send(self.body())[0], 200)
        self.put.assert_not_called()

    def test_bad_bodies(self):
        good = self.body()
        self.assertIsNotNone(deliver.parse(json.loads(json.dumps(good))))
        one = good["answers"][0]
        for over in ({"id": "x"}, {"answers": []}, {"answers": [one, one]}, {"answers": [{**one, "head": "随便写"}]}, {"answers": [{**one, "say": " "}]},
                     {"answers": [{"key": "a", "pick": "1"}]}, {"answers": [{"key": "a", "pick": True}]}, {"more": 1}, {"turn": None}):
            self.assertIsNone(deliver.parse({**good, **over}), over)
        self.assertIsNone(deliver.parse(None))

    def test_log_has_no_words(self):
        deliver.send(self.body(say="这句不许进日志"))
        log = (self.dir / "a.log").read_text()
        self.assertIn("code=202", log)
        self.assertNotIn("不许进日志", log)


class UiReliability(unittest.TestCase):
    def test_ui_js_syntax_and_leave_resume_and_enter_and_error_toast(self):
        import subprocess
        from tower_plugins.hub_answer import ui
        chk = subprocess.run(["node", "--check", "-"], input=ui.JS, text=True, capture_output=True, timeout=15)
        self.assertEqual(chk.returncode, 0, chk.stderr)
        self.assertNotIn("dashed", ui.CSS)
        self.assertIn(".ha-avs", ui.CSS)
        driver = r"""
const assert = require('assert');
const sStore = {};
const lStore = { 'tower-hub-ask-open': '1' };
const sentBodies = [];
let nextResp = { ok: true, status: 200, text: async () => '{"ok":true}' };

function makeEl(tag) {
  const el = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '', id: '', hidden: false, disabled: false, value: '', type: '',
    dataset: {}, style: {}, attrs: {}, children: [], listeners: {}, parentNode: null,
    _text: '', _html: '', scrollTop: 0, selectionStart: 0, selectionEnd: 0,
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k] || null; },
    removeAttribute(k) { delete this.attrs[k]; },
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
    insertBefore(c, ref) { c.parentNode = this; const i = this.children.indexOf(ref); if (i >= 0) this.children.splice(i, 0, c); else this.children.push(c); return c; },
    removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); c.parentNode = null; return c; },
    insertAdjacentHTML() {},
    addEventListener(ev, fn) { (this.listeners[ev] = this.listeners[ev] || []).push(fn); },
    dispatch(ev, e) { (this.listeners[ev] || []).forEach(fn => fn(e || {})); },
    focus() {}, setSelectionRange() {},
    contains(n) { let c = n; while (c) { if (c === this) return true; c = c.parentNode; } return false; },
    closest(sel) { let c = this; while (c) { if (sel.startsWith('.') && c.className.split(/\s+/).includes(sel.slice(1))) return c; c = c.parentNode; } return null; },
    querySelectorAll(sel) {
      const out = [];
      const walk = n => { for (const c of n.children || []) {
        if (sel === 'input' && c.tagName === 'INPUT') out.push(c);
        else if (sel === 'button' && c.tagName === 'BUTTON') out.push(c);
        else if (sel === 'button[type="submit"]' && c.tagName === 'BUTTON' && c.type === 'submit') out.push(c);
        else if (sel.startsWith('.') && (c.className || '').split(/\s+/).includes(sel.slice(1))) out.push(c);
        else if (sel === '[aria-pressed]' && c.attrs && 'aria-pressed' in c.attrs) out.push(c);
        walk(c);
      }};
      walk(this); return out;
    },
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; },
    get childNodes() { return this.children; },
    get textContent() { return this._text + this.children.map(c => c.textContent).join(''); },
    set textContent(v) { this._text = String(v); this.children = []; },
  };
  return el;
}

function boot(pane, rowsResp) {
  const body = makeEl('body'); body.dataset.csrf = 'tok1';
  const haBar = makeEl('section'); haBar.id = 'haBar'; haBar.dataset.pane = 'w1:p1';
  const say = makeEl('form'); say.id = 'say'; say.dataset.tok = 'tok1';
  say.classList = { _s: new Set(), add(c){this._s.add(c)}, remove(c){this._s.delete(c)}, contains(c){return this._s.has(c)} };
  const txt = makeEl('textarea'); txt.id = 'txt'; txt.placeholder = '回复这个会话…';
  const sub = makeEl('button'); sub.type = 'submit'; sub.setAttribute('type', 'submit');
  say.appendChild(txt); say.appendChild(sub);
  body.appendChild(haBar); body.appendChild(say);
  const winL = {}, docL = {};
  global.window = global;
  global.P = pane;
  global.mounts = [];
  global.gap = () => 0;
  global.down = () => {};
  global.grow = () => {};
  global.awStrip = s => s;
  global.awOpts = s => s && s.startsWith('你做') ? { stem: s, opts: [] } : ({ stem: '方案', opts: ['选A（建议）', '选B'] });
  global.awUnmark = s => s;
  global.awBare = () => false;
  global.awLabel = (x, i) => ({ k: i === 0 ? 'A' : 'B', text: x, say: x });
  global.awRecIndex = () => 0;
  global.awStem = s => s;
  global.$ = id => id === 'haBar' ? (pane === 'w1:p1' ? haBar : null) : id === 'say' ? say : id === 'txt' ? txt : null;
  global.localStorage = { getItem: k => lStore[k] || null, setItem: (k, v) => { lStore[k] = String(v); } };
  global.sessionStorage = {
    getItem: k => (k in sStore ? sStore[k] : null),
    setItem: (k, v) => { sStore[k] = String(v); },
    removeItem: k => { delete sStore[k]; }
  };
  global.document = {
    body, hidden: false, activeElement: null,
    createElement: makeEl,
    createTextNode: t => ({ textContent: String(t), children: [] }),
    addEventListener: (ev, fn) => { (docL[ev] = docL[ev] || []).push(fn); }
  };
  global.addEventListener = (ev, fn) => { (winL[ev] = winL[ev] || []).push(fn); };
  let lastUpStatus = null;
  global.up = async (it, s) => { lastUpStatus = s; assert.ok(s && typeof s.textContent === 'string', 'up() status arg must be non-null object'); s.textContent = '上传中'; return ['/tmp/demo.png']; };
  global.fetch = async (u, opt) => {
    if (u.startsWith('/hub-answer/list')) return { ok: true, json: async () => ({ rows: rowsResp }) };
    if (u === '/hub-answer/send' || u.endsWith('/send')) {
      sentBodies.push({ url: u, body: JSON.parse(opt.body), keepalive: !!opt.keepalive });
      return typeof nextResp === 'function' ? nextResp() : nextResp;
    }
    return { ok: false, status: 404, text: async () => '{}' };
  };
  eval(process.env.HA_JS);
  return { body, haBar, say, txt, sub, winL };
}

async function main() {
  const rowOne = {
    pane: 'w1:p2', name: '#P 调研', identity: 'id2', turn: 't1', blocked: false,
    asks: [{ key: 'k1', n: 1, text: '你拍 方案：选A（建议）/选B', notes: [] }]
  };
  // 1) 卡片内无旧小框也无冗余「写一句」按钮；单下属合为一层顶栏；点题目行直接接管主输入框（变色 + 紧贴 #say 的目标条 + 发送键改名）
  const env1 = boot('w1:p1', [rowOne]);
  await new Promise(r => setTimeout(r, 20));
  assert.strictEqual(env1.haBar.querySelectorAll('input').length, 0, 'card should not have old inline input');
  assert.strictEqual(env1.haBar.querySelectorAll('.wr').length, 0, 'should not render redundant write button');
  assert.strictEqual(env1.haBar.querySelectorAll('.ha-gh').length, 0, 'single kid should merge header into one row');
  const q1 = env1.haBar.querySelector('.ha-q');
  q1.onclick({ target: q1.querySelector('.ha-tx') });
  assert.ok(env1.say.classList.contains('ha-targeting'), 'main composer should be highlighted');
  assert.strictEqual(env1.sub.getAttribute('data-ha-send'), '发给 #P', 'submit button should rename to kid');
  assert.ok(env1.body.querySelector('.ha-tbar'), 'target banner should be inserted right before #say');

  // 2) Esc 退回给总管（不弹多余成功提示）
  (env1.winL.keydown || []).forEach(fn => fn({ key: 'Escape', preventDefault(){}, stopImmediatePropagation(){} }));
  assert.ok(!env1.say.classList.contains('ha-targeting'), 'Esc should clear target');
  assert.strictEqual(env1.sub.getAttribute('data-ha-send'), null);
  assert.ok(!env1.body.querySelector('.ha-toast'), 'clearing target should not show toast');

  // 3) 再次点题目行并用主输入框发纯文字 -> 走 /hub-answer/send 并自动切回总管，不弹成功 toast
  env1.haBar.querySelector('.ha-q').onclick({ target: env1.haBar.querySelector('.ha-tx') });
  let cleared = 0;
  const took = global.tnHubTargetSubmit('按方案A改，顺便补单测', [], () => { cleared++; });
  assert.strictEqual(took, true);
  assert.strictEqual(cleared, 1, 'should clear composer after handoff');
  assert.ok(!env1.say.classList.contains('ha-targeting'), 'should auto-reset back to boss');
  await new Promise(r => setTimeout(r, 20));
  assert.strictEqual(sentBodies.length, 1);
  assert.strictEqual(sentBodies[0].url, '/hub-answer/send');
  assert.strictEqual(sentBodies[0].body.answers[0].say, '按方案A改，顺便补单测');
  assert.ok(!env1.body.querySelector('.ha-toast'), 'text send success should not show toast');

  // 4) 带附件发送 -> 复用 up() 传图（校验 status 对象非空）并直发 /s/<kid>/send，不弹成功 toast
  sentBodies.length = 0;
  nextResp = { ok: true, status: 202, text: async () => '' };
  env1.haBar.querySelector('.ha-q').onclick({ target: env1.haBar.querySelector('.ha-tx') });
  global.tnHubTargetSubmit('看图', [{ f: { name: 'a.png' } }], () => {});
  await new Promise(r => setTimeout(r, 20));
  assert.strictEqual(sentBodies.length, 1);
  assert.strictEqual(sentBodies[0].url, '/s/w1%3Ap2/send');
  assert.ok(sentBodies[0].body.text.includes('[附 1 个文件]'));
  assert.ok(!env1.body.querySelector('.ha-toast'), 'attachment send success should not show toast');

  // 4b) blocked+附件被拦截，不清空原文；失败时若已切会话不把原文写进新会话输入框
  sentBodies.length = 0;
  const rowBlocked = { ...rowOne, blocked: true, asks: [{ key: 'k1', n: 1, text: '要不要清？', notes: [], opts: [{ n: 1, t: '清' }], free: true }] };
  const envB = boot('w1:p1', [rowBlocked]);
  await new Promise(r => setTimeout(r, 20));
  envB.haBar.querySelector('.ha-q').onclick({ target: envB.haBar.querySelector('.ha-tx') });
  let bCleared = 0;
  global.tnHubTargetSubmit('附个图', [{ f: { name: 'x.png' } }], () => { bCleared++; });
  assert.strictEqual(bCleared, 0, 'blocked+atts must not clear composer');
  assert.strictEqual(sentBodies.length, 0);

  // 失败时切走会话不串框
  nextResp = () => new Promise(res => setTimeout(() => res({ ok: false, status: 409, text: async () => '{"error":"变了","changed":false}' }), 25));
  const envF = boot('w1:p1', [rowOne]);
  await new Promise(r => setTimeout(r, 20));
  envF.haBar.querySelector('.ha-q').onclick({ target: envF.haBar.querySelector('.ha-tx') });
  envF.txt.value = '';
  global.tnHubTargetSubmit('重要原文', [], () => { envF.txt.value = ''; });
  global.P = 'w1:p9'; // 发送途中切走会话
  await new Promise(r => setTimeout(r, 45));
  assert.strictEqual(envF.txt.value, '', 'failed restore must not leak text into another pane');
  const errToast = envF.body.querySelector('.ha-toast');
  assert.ok(errToast && !errToast.hidden && errToast.className.includes('bad') && errToast.textContent.includes('变了'), 'send failure must still show error toast');

  // pointerdown 期间不重绘 DOM
  const envP = boot('w1:p1', [rowOne]);
  await new Promise(r => setTimeout(r, 20));
  const fc = envP.haBar.children[0];
  envP.haBar.dispatch('pointerdown');
  assert.strictEqual(envP.haBar.children[0], fc);
  (envP.winL.pointerup || []).forEach(fn => fn());

  // 7) 重叠编号头像：多会话时顶栏出重叠头像筛选、退化为单会话合为一层头、emoji 首字不截断
  const rowEmoji = { pane: 'w1:p3', name: '🚀 发版检查', identity: 'id3', turn: 't3', blocked: false, asks: [{ key: 'k9', n: 1, text: '你拍 发不发：发/不发', notes: [] }] };
  let dynRows = [rowOne, rowEmoji];
  const envAv = boot('w1:p1', dynRows);
  global.fetch = async (u) => u.startsWith('/hub-answer/list') ? { ok: true, json: async () => ({ rows: dynRows }) } : { ok: true, status: 200, text: async () => '{"ok":true}' };
  await new Promise(r => setTimeout(r, 20));
  const avs = envAv.haBar.querySelectorAll('.ha-avb');
  assert.deepStrictEqual(avs.map(a => a.textContent), ['P', '🚀'], 'should extract P without # and full emoji');
  avs[0].onclick(); // 选中只看 P
  assert.strictEqual(envAv.haBar.querySelectorAll('.ha-g').length, 1);
  assert.strictEqual(envAv.haBar.querySelectorAll('.ha-avb')[0].getAttribute('aria-pressed'), 'true');
  // 另一个会话消失，退化为单会话时合为一层头（不再显示顶栏头像堆）
  dynRows = [rowOne];
  global.mounts.forEach(fn => fn());
  await new Promise(r => setTimeout(r, 20));
  assert.strictEqual(envAv.haBar.querySelectorAll('.ha-avb').length, 0);
  assert.strictEqual(envAv.haBar.querySelectorAll('.ha-gh').length, 0);

  // 8) 整行可点触发写一句：点题目文字接管主输入框；点按钮/附件/选中文字不误触；blocked+!free 不可点
  const envRc = boot('w1:p1', [rowOne]);
  await new Promise(r => setTimeout(r, 20));
  const qRow = envRc.haBar.querySelector('.ha-q');
  assert.ok(qRow.className.includes('can-wr'), 'writable row should have can-wr');
  const qTxt = qRow.querySelector('.ha-tx');
  // 模拟选中文字不误触
  global.getSelection = () => '选中了一段话';
  qRow.onclick({ target: qTxt });
  assert.ok(!envRc.say.classList.contains('ha-targeting'), 'text selection must not trigger row click');
  // 取消选区后点行内按钮不重复触发
  global.getSelection = () => '';
  const fakeBtn = { closest: s => s.includes('button') ? {} : null };
  qRow.onclick({ target: fakeBtn });
  assert.ok(!envRc.say.classList.contains('ha-targeting'), 'clicking button inside row must not trigger row handler');
  // 点题目文字 -> 接管主输入框
  qRow.onclick({ target: qTxt });
  assert.ok(envRc.say.classList.contains('ha-targeting'), 'clicking row text should activate composer target');
  // 再点一次 -> 取消接管
  envRc.haBar.querySelector('.ha-q').onclick({ target: envRc.haBar.querySelector('.ha-tx') });
  assert.ok(!envRc.say.classList.contains('ha-targeting'), 'second row click should toggle off');
  // blocked && !free 不可整行点
  const rowNoFree = { ...rowOne, blocked: true, asks: [{ key: 'k1', n: 1, text: '只能选', notes: [], opts: [{ n: 1, t: '好' }], free: false }] };
  const envNf = boot('w1:p1', [rowNoFree]);
  await new Promise(r => setTimeout(r, 20));
  const nfRow = envNf.haBar.querySelector('.ha-q');
  assert.ok(!nfRow.className.includes('can-wr') && !nfRow.onclick, 'non-free blocked row must not be row-clickable');

  // 9) optBtn 去括号角标 + 3 秒倒计时条撤回 + 触屏 pointerenter 不暂停
  const envW = boot('w1:p1', [rowOne]);
  await new Promise(r => setTimeout(r, 20));
  const priBtn = envW.haBar.querySelector('.pri');
  assert.ok(!priBtn.textContent.includes('（建议）') && priBtn.querySelector('.ha-rec'), 'optBtn should split （建议） into .ha-rec');
  priBtn.onclick();
  const stEl = envW.haBar.querySelector('.ha-st');
  assert.ok(stEl && envW.haBar.querySelector('.ha-st-bar'), 'should render 2px countdown status row');
  stEl.dispatch('pointerenter', { pointerType: 'touch' });
  const undoBtn = envW.haBar.querySelectorAll('button').find(b => b.textContent === '撤回');
  assert.ok(undoBtn, 'should show undo button during wait');
  undoBtn.onclick();
  assert.ok(!envW.haBar.querySelector('.ha-st'), 'undo should cancel wait and restore question');
  assert.ok(!sStore['tower-hub-ask-pending'], 'undo should drop pending record');

  // 5) 快捷选项点选后 3 秒内 SPA 切走 -> 立刻冲刷，失败弹 toast；且整页离开由 resumePend 补发
  sentBodies.length = 0;
  nextResp = { ok: false, status: 409, text: async () => '{"error":"对方问题变了","changed":false}' };
  const env3 = boot('w1:p1', [rowOne]);
  await new Promise(r => setTimeout(r, 20));
  env3.haBar.querySelector('.pri').onclick();
  const pend = JSON.parse(sStore['tower-hub-ask-pending'] || '[]');
  assert.strictEqual(pend.length, 1);
  global.P = 'w1:p9';
  global.$ = () => null;
  global.mounts.forEach(fn => fn());
  await new Promise(r => setTimeout(r, 30));
  assert.strictEqual(sentBodies.length, 1, 'SPA switch should flush wait immediately');
  const toast = env3.body.querySelector('.ha-toast');
  assert.ok(toast && !toast.hidden && toast.textContent.includes('对方问题变了'), 'failure after leaving boss must show toast');

  // 6) resumePend 并发去重 + 409 changed:true 静默清理不弹错
  sentBodies.length = 0;
  sStore['tower-hub-ask-pending'] = JSON.stringify([{
    id: 'ha-dedup-12345678', boss: 'w1:p1', pane: 'w1:p2', identity: 'id2', turn: 't1',
    name: '#P 调研', show: '「选A」', answers: [{ key: 'k1', head: '第1条：', say: '选A' }], at: Date.now()
  }]);
  nextResp = () => new Promise(res => setTimeout(() => res({ ok: false, status: 409, text: async () => '{"error":"变了","changed":true}' }), 30));
  const env4 = boot('w1:p2', []);
  global.mounts.forEach(fn => fn());
  await new Promise(r => setTimeout(r, 60));
  assert.strictEqual(sentBodies.length, 1, 'resumePend must deduplicate in-flight id');
  assert.ok(!sStore['tower-hub-ask-pending'], '409 changed:true must clear pending');
  const toast4 = env4.body.querySelector('.ha-toast');
  assert.ok(!toast4 || toast4.hidden, '409 changed:true must clear silently without error toast');

  // 10) 「你做：」条目配「做完了」一键按钮（带勾图标），同时整行仍可点接管主输入框
  const rowTodo = {
    pane: 'w1:p5', name: '#P 调研', identity: 'id5', turn: 't5', blocked: false,
    asks: [{ key: 'kt1', n: 1, text: '你做：刷新已开的电脑页面', notes: [], opts: [], todo: true }]
  };
  const envTd = boot('w1:p1', [rowTodo]);
  await new Promise(r => setTimeout(r, 20));
  const tdRow = envTd.haBar.querySelector('.ha-q');
  assert.ok(tdRow && tdRow.className.includes('can-wr'), 'todo row must be row-clickable');
  const doneBtn = envTd.haBar.querySelectorAll('button').find(b => b.textContent === '做完了');
  const chkEl = doneBtn && doneBtn.querySelector('.ha-chk');
  assert.ok(doneBtn && doneBtn.className.includes('ha-todo') && chkEl && chkEl.innerHTML.includes('<svg'), 'todo item should render .ha-todo 做完了 button with check icon');
  // 点文字接管主输入框
  tdRow.onclick({ target: tdRow.querySelector('.ha-tx') });
  assert.ok(envTd.say.classList.contains('ha-targeting'), 'clicking todo row should target composer');
  // 点「做完了」直接进入 3 秒倒计时准备送出「做完了」
  doneBtn.onclick();
  const tdSt = envTd.haBar.querySelector('.ha-st');
  assert.ok(tdSt && tdSt.textContent.includes('做完了'), 'clicking 做完了 should start countdown to send 做完了');
  const tdUndo = envTd.haBar.querySelectorAll('button').find(b => b.textContent === '撤回');
  if (tdUndo) tdUndo.onclick();

  // 11) 多题场景：建议选项带 .rec 区分普通选项，做完了带 .todo
  const rowMultiHier = {
    pane: 'w1:p6', name: '#M 规则整理', identity: 'id6', turn: 't6', blocked: false,
    asks: [
      { key: 'km1', n: 1, text: '你拍 方案：选A（建议）/选B', notes: [], opts: [] },
      { key: 'km2', n: 2, text: '你做：确认效果', notes: [], opts: [], todo: true },
    ]
  };
  const envMh = boot('w1:p1', [rowMultiHier]);
  await new Promise(r => setTimeout(r, 20));
  const recBtn = envMh.haBar.querySelector('.rec');
  const tdMultiBtn = envMh.haBar.querySelector('.ha-todo');
  assert.ok(recBtn && recBtn.querySelector('.ha-rec'), 'multi-question recommended button should have .rec class');
  assert.ok(tdMultiBtn && tdMultiBtn.textContent === '做完了', 'multi-question todo button should have .ha-todo class');

  console.log('HA_UI_OK');
  process.exit(0);
}
main().catch(e => { console.error(e); process.exit(1); });
"""
        env = dict(os.environ, HA_JS=ui.JS)
        res = subprocess.run(["node", "-e", driver], text=True, capture_output=True, env=env, timeout=15)
        self.assertEqual(res.returncode, 0, res.stdout + "\n" + res.stderr)
        self.assertIn("HA_UI_OK", res.stdout)


if __name__ == "__main__":
    unittest.main()
