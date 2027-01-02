"""刻度条业务语义：只标「用户这一问有据地回了上一张在等你卡」的轮次，来源不同颜色不同。
引用了卡里的事项再追问=橙（quote），〔等你〕合成格式/整句选项正式回卡=蓝（reply）。
AI 后面出过卡不算（卡属于 AI 那一轮，不回头给上一问染色），也不按顺序给随后的普通聊天染色；
代码块/引述里提到的写法不算，碰上 peer 转达就断；点击一律回本人原文。
全部用真实 jsonl 回放（经 `_parse` 出与气泡同一份条目），不手搓条目元组。"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as sess  # noqa: E402
import tower_plugins.messages.say as say  # noqa: E402
import tower_app.features.web.chat.mirror_history as history  # noqa: E402
import tower_app.features.web.chat.mirror_question_marks as marks  # noqa: E402
from tower_app.features.web.chat.mirror_transcript_parse import _parse  # noqa: E402
from tests.test_mirror_ui_jump import SETUP  # noqa: E402
from tower_app.features.web.home.mirror_ui_jump import JUMP_CSS, JUMP_JS  # noqa: E402

NODE = shutil.which("node")

WAIT_RICH = """干活完了。看板正在等。

AWAITING:
1. 要不要合分支（建议）／先不合
2. 部署台什么时候发
"""
WAIT_ONE = "AWAITING: 1. 你拍 方案 A（建议）/方案 B"
NOTHING = "干完了，没有待拍。\nAWAITING: 无"
ECHO_TEXT = "〔等你〕第2条「要不要合」：先不合"


def user(uid, text, ts="2026-11-27T10:00:00Z"):
    return dict(type="user", uuid=uid, timestamp=ts, message=dict(content=[dict(type="text", text=text)]))


def ai(uid, text, ts="2026-11-27T10:00:01Z"):
    return dict(type="assistant", uuid=uid, timestamp=ts, message=dict(content=[dict(type="text", text=text)]))


def items_of(rows):
    return _parse([json.dumps(r) for r in rows], False, True, tools=False)


WAIT_NOTED = """干完了。

AWAITING:
1. 要不要合分支（建议）／先不合
   甲：会留两条历史
   乙：线性，但得重放
2. 部署台什么时候发
   今晚能发
3. 等 Codex 把日志跑完
"""
WAIT_OTHERS = "AWAITING:\n1. 等 Codex 跑完日志\n2. 待我审完再说\n"


class CardTest(unittest.TestCase):
    def test_waiting_card_counts_and_none_does_not(self):
        self.assertTrue(marks.waits(WAIT_RICH))
        self.assertTrue(marks.waits(WAIT_ONE))
        self.assertFalse(marks.waits(NOTHING))
        self.assertFalse(marks.waits("AWAITING:\n"))  # 空
        self.assertFalse(marks.waits("AWAITING: 无。"))
        self.assertFalse(marks.waits("普通回答，没有在等你"))
        self.assertFalse(marks.waits(""))

    def test_quoted_and_fenced_awaiting_are_not_a_card(self):
        self.assertFalse(marks.waits("> AWAITING:\n> 1. 引用来的旧待拍\n"))
        self.assertFalse(marks.waits("示例：\n```\nAWAITING:\n1. 代码块里的\n```\n"))

    def test_card_items_are_the_numbered_lines_after_the_header(self):
        self.assertEqual(marks.items(WAIT_RICH), ["要不要合分支（建议）／先不合", "部署台什么时候发"])
        self.assertEqual(marks.items(WAIT_ONE), ["你拍 方案 A（建议）/方案 B"])
        self.assertEqual(marks.items(NOTHING), [])
        self.assertEqual(marks.items("```\nAWAITING:\n1. 代码块里的\n```\n"), [])

    def test_indented_notes_do_not_swallow_the_later_items(self):
        """一项下面带缩进说明时，后面的编号项照样要拿到（复用 awaiting 的拆分）。"""
        self.assertEqual(marks.items(WAIT_NOTED), ["要不要合分支（建议）／先不合", "部署台什么时候发"])

    def test_items_waiting_on_others_are_not_the_users_card_items(self):
        """「等 Codex」「待我审」不是用户要拍的事：既不算卡里的事项，也不算一张卡。"""
        self.assertEqual(marks.items(WAIT_OTHERS), [])
        self.assertFalse(marks.waits(WAIT_OTHERS))
        self.assertEqual(marks.items(WAIT_NOTED), ["要不要合分支（建议）／先不合", "部署台什么时候发"])  # 第 3 项被排除

    def test_option_written_after_a_plain_label_is_still_found(self):
        """普通写法「你拍方案：甲／乙」也要能抽到「甲」。"""
        self.assertEqual(marks.kind("甲", marks.items("AWAITING: 1. 你拍方案：甲／乙")), marks.REPLY)
        self.assertEqual(marks.kind("乙", marks.items("AWAITING: 1. 你拍方案：甲／乙")), marks.REPLY)
        self.assertEqual(marks.kind("方案 A", marks.items(WAIT_ONE)), marks.REPLY)


class LinkTest(unittest.TestCase):
    """来源识别：只认可靠关联，其余一律不算；颜色按来源分橙（引用）/ 蓝（回卡）。"""

    def setUp(self):
        self.card = marks.items(WAIT_RICH)

    def test_compose_format_is_a_reply_by_itself(self):
        self.assertEqual(marks.kind(ECHO_TEXT, []), marks.REPLY)
        self.assertEqual(marks.kind("先看日志\n\n〔等你〕第1条「部署」：部", []), marks.REPLY)
        self.assertEqual(marks.kind("〔等你〕第1条：同意", []), marks.REPLY)  # 题干可选（awHead 认不出题头时不带引号）

    def test_compose_format_in_a_fence_or_quote_is_not_a_link(self):
        self.assertEqual(marks.kind("> " + ECHO_TEXT, self.card), "")
        self.assertEqual(marks.kind("```\n" + ECHO_TEXT + "\n```", self.card), "")
        self.assertEqual(marks.kind("〔等你〕合掉吧", self.card), "")  # 没有编号
        self.assertEqual(marks.kind("〔等你〕第1条 合", self.card), "")  # 缺冒号

    def test_quoting_an_item_and_following_up_is_a_quote_link(self):
        self.assertEqual(marks.kind("> 要不要合分支（建议）／先不合\n\n这个具体怎么合？", self.card), marks.QUOTE)
        self.assertEqual(marks.kind("> 部署台什么时候发\n今晚能发吗", self.card), marks.QUOTE)

    def test_quoting_something_else_is_not_a_link(self):
        self.assertFalse(marks.links("> 今天天气不错\n继续干活", self.card))

    def test_replying_with_an_option_the_card_gave_is_a_reply(self):
        self.assertEqual(marks.kind("先不合", self.card), marks.REPLY)
        self.assertEqual(marks.kind("选 B，先不合", self.card), marks.REPLY)
        self.assertEqual(marks.kind("方案 B", marks.items(WAIT_ONE)), marks.REPLY)

    def test_option_words_the_card_never_gave_are_not_a_link(self):
        self.assertFalse(marks.links("同意", self.card))
        self.assertFalse(marks.links("好", self.card))
        self.assertFalse(marks.links("日志", ["你做：打开 日志"]))
        self.assertFalse(marks.links("logs", ["你做：检查 /tmp/logs"]))

    def test_letter_that_does_not_match_the_text_is_not_a_reply(self):
        """字母后面还跟着对不上卡里选项的话，就不是「选了 B」：别把普通聊天当回卡。"""
        self.assertFalse(marks.links("B 我觉得再等等", self.card))
        self.assertFalse(marks.links("A 计划先放放，等下周", self.card))

    def test_plain_chat_is_not_a_link(self):
        self.assertFalse(marks.links("今天天气不错，继续吧", self.card))
        self.assertFalse(marks.links("先不合，另外还有个事", self.card))  # 整句不是那个选项
        self.assertFalse(marks.links("", self.card))


class TurnMarksTest(unittest.TestCase):
    def marks_of(self, rows):
        items = items_of(rows)
        got = marks.turn_marks(items)
        pane = dict(id="w1:p1", agent="claude")
        q_ids = [sess._bubbles([m], pane)[0][0] for m in items if m[0] == "me"]
        return got, q_ids, items

    def test_the_card_itself_does_not_colour_the_question(self):
        """AI 后面出卡不给上一问染色：那一问没有可回的东西。"""
        got, q_ids, _ = self.marks_of([user("u1", "问一句"), ai("a1", WAIT_RICH)])
        self.assertEqual(got, {})

    def test_owns_reply_in_the_compose_format_is_marked_and_points_at_itself(self):
        got, q_ids, _ = self.marks_of([user("u1", "问一句"), ai("a1", WAIT_RICH),
                                       user("u2", ECHO_TEXT), ai("a2", "好")])
        self.assertEqual(got, {q_ids[1]: {"mark": marks.REPLY}})  # 不带回答 id：点击回本人原文

    def test_plain_chat_after_the_card_is_not_marked(self):
        got, q_ids, _ = self.marks_of([user("u1", "问一句"), ai("a1", WAIT_RICH),
                                       user("u2", "今天天气不错，继续吧"), ai("a2", "嗯"),
                                       user("u3", "再继续"), ai("a3", "好")])
        self.assertEqual(got, {})

    def test_quote_and_option_replies_carry_different_colours(self):
        got, q_ids, _ = self.marks_of([user("u1", "问"), ai("a1", WAIT_RICH),
                                       user("u2", "> 要不要合分支（建议）／先不合\n这个怎么合？"), ai("a2", "好"),
                                       user("u3", "展开说说"), ai("a3", WAIT_RICH),
                                       user("u4", "先不合"), ai("a4", "好")])
        self.assertEqual(got, {q_ids[1]: {"mark": marks.QUOTE}, q_ids[3]: {"mark": marks.REPLY}})

    def test_one_card_marks_only_the_next_question(self):
        """一张卡只给紧接的那一问：同一张卡连着的两问只有第一问算。"""
        got, q_ids, _ = self.marks_of([user("u1", "问"), ai("a1", WAIT_RICH),
                                       user("u2", "先不合"), ai("a2", "好"),
                                       user("u3", "部署台什么时候发"), ai("a3", "好")])
        self.assertEqual(list(got), [q_ids[1]])

    def test_link_does_not_reach_past_an_intervening_turn(self):
        """上一张卡隔着一轮普通问答就断开：别按顺序给随后的普通聊天染色。"""
        got, q_ids, _ = self.marks_of([user("u1", "问"), ai("a1", WAIT_RICH),
                                       user("u2", "另一个事"), ai("a2", "普通回答"),
                                       user("u3", "先不合"), ai("a3", "好")])
        self.assertEqual(got, {})

    def test_peer_boundary_stops_the_link(self):
        rows = [
            user("u1", "问"),
            ai("a1", WAIT_RICH),
            dict(type="user", uuid="p1", timestamp="2026-11-27T10:00:02Z",
                 message=dict(content=[dict(type="text", text=say.envelope("执行者", "别的会话转达", "w9:p9"))])),
            user("u3", "先不合"),
            ai("a3", "好"),
        ]
        got, q_ids, _ = self.marks_of(rows)
        self.assertEqual(got, {})  # 转达把上一张卡隔开了：缺显式关联不往下猜

    def test_start_skips_earlier_turns(self):
        """只算最近 N 轮：早先的卡不参与（省掉全历史的正文渲染）。"""
        rows = [user("u0", "早"), ai("a0", WAIT_ONE), user("u1", "晚"), ai("a1", NOTHING)]
        items = items_of(rows)
        start = next(i for i, m in enumerate(items) if m[0] == "me" and m[2] == "晚")
        self.assertEqual(marks.turn_marks(items, start=start), {})


class QuestionsIndexTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "a.jsonl"
        self.pane = dict(id="w1:p1", sid="a", agent="claude")

    def write(self, rows):
        self.path.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def test_bubble_id_is_the_one_marks_and_directory_use(self):
        """标记/目录的键必须跟气泡 id 同一个口径：opencode 用第 5 项的稳定 id（气泡也用它），
        其余走 item_id。两处各算一套的话，符号永远挂不到气泡上。"""
        from tower_app.features.web.chat.mirror_bubbles import message_id
        me = ("me", "你", "问一句", "2026-11-27T10:00:00Z", [], "oc-stable-1")
        ai_row = ("ai", "", "答", "2026-11-27T10:00:01Z", [], "oc-stable-2")
        peer = ("peer", "别线", "转达", "2026-11-27T10:00:02Z", [], "w9:p9")
        oc, cl = dict(agent="opencode"), dict(agent="claude")
        for m in (me, ai_row):
            self.assertEqual(marks.item_id(m, oc), message_id(m[0], m[2], m[3], m[5], None))
        # claude 的条目就是 5 项，第 5 项都没有：跟气泡同一套 sha 算法
        for m in (me[:5], ai_row[:5]):
            self.assertEqual(marks.item_id(m, cl), message_id(m[0], m[2], m[3], None, None))
        # peer 的第 5 项是发送方 pane，不是稳定 id，绝不能拿它算
        self.assertEqual(marks.item_id(peer, oc), message_id(peer[0], peer[2], peer[3], None, None))

    def test_opencode_turn_marks_reach_the_directory(self):
        """opencode 会话照样出标记：目录的 id 能在气泡里点到那一问。"""
        items = [
            ("me", "你", "问一句", "2026-11-27T10:00:00Z", [], "oc-stable-1"),
            ("ai", "", WAIT_RICH, "2026-11-27T10:00:01Z", [], "oc-stable-2"),
            ("me", "你", "先不合", "2026-11-27T10:00:02Z", [], "oc-stable-3"),
        ]
        pane = dict(id="w1:p1", agent="opencode")
        got = marks.turn_marks(items, pane)
        q_id = marks.item_id(items[2], pane)
        self.assertEqual(got, {q_id: {"mark": marks.REPLY}})

    def test_opencode_directory_uses_the_bubble_id(self):
        from tower_app.features.web.chat.mirror_bubbles import message_id
        items = [
            ("me", "你", "问一句", "2026-11-27T10:00:00Z", [], "oc-stable-1"),
            ("ai", "", WAIT_RICH, "2026-11-27T10:00:01Z", [], "oc-stable-2"),
            ("me", "你", "先不合", "2026-11-27T10:00:02Z", [], "oc-stable-3"),
        ]
        pane = dict(id="w1:p1", agent="opencode")
        import tower_app.features.web.chat.mirror_sessions as sess_mod
        saved = sess_mod._messages
        sess_mod._messages = lambda path, limit=80, side=False: items
        try:
            qs = history.questions("opencode:whatever", pane)["questions"]
        finally:
            sess_mod._messages = saved
        self.assertEqual(len(qs), 2)
        self.assertEqual(qs[1]["id"], message_id("me", "先不合", "2026-11-27T10:00:02Z", "oc-stable-3", None))
        self.assertEqual(qs[1]["mark"], marks.REPLY)
        self.assertNotIn("ans", qs[1])  # 点击回本人原文，不再指向回答

    def test_questions_carry_marks_only_on_the_owners_reply(self):
        self.write([
            user("u0", "早先的问题"), ai("a0", WAIT_RICH),
            user("u1", "中间的"), ai("a1", NOTHING),
            user("u2", ECHO_TEXT), ai("a2", "好"),
        ])
        qs = history.questions(str(self.path), self.pane)["questions"]
        self.assertEqual([q["mark"] for q in qs], ["", "", marks.REPLY])
        self.assertEqual([q["text"] for q in qs], ["早先的问题", "中间的", ECHO_TEXT])
        for q in qs:
            self.assertNotIn("ans", q)

    def test_terminal_awaiting_with_no_card_leaves_the_turn_unmarked(self):
        self.write([user("u0", "问"), ai("a0", NOTHING), user("u1", "再问"), ai("a1", "答")])
        qs = history.questions(str(self.path), self.pane)["questions"]
        self.assertEqual([q["mark"] for q in qs], ["", ""])

    def test_only_recent_20_turns_are_evaluated(self):
        rows = []
        for n in range(24):
            rows += [user(f"u{n}", f"第{n}问"), ai(f"a{n}", WAIT_ONE if n == 0 else "普通回答")]
        self.write(rows)
        qs = history.questions(str(self.path), self.pane)["questions"]
        self.assertEqual(len(qs), 20)  # 仍只列最近 20 轮
        self.assertEqual([q["mark"] for q in qs], [""] * 20)  # 第 0 问早已滚出索引，不为它算

    def test_oldest_visible_reply_can_use_the_preceding_card(self):
        rows = [user("old", "进度？"), ai("card", WAIT_RICH), user("reply", "先不合")]
        rows.extend(user(f"u{i}", f"新问{i}") for i in range(19))
        self.write(rows)
        qs = history.questions(str(self.path), self.pane)["questions"]
        self.assertEqual((len(qs), qs[0]["mark"]), (20, marks.REPLY))

    def test_latest_turn_that_answered_the_card_is_marked(self):
        rows = []
        for n in range(21):
            rows += [user(f"u{n}", f"第{n}问"), ai(f"a{n}", WAIT_ONE if n == 20 else "普通回答")]
        rows += [user("u21", "选 方案 A"), ai("a21", "好")]
        self.write(rows)
        qs = history.questions(str(self.path), self.pane)["questions"]
        self.assertEqual(qs[-1]["mark"], marks.REPLY)


# 页内场景：四问（首屏只载入后两问），全量索引里第 1 问「引用追问」（橙）、第 3 问「回应了卡」（蓝）
SCENE = r"""
var P="pane";
var _SS={},sessionStorage={getItem:function(k){return k in _SS?_SS[k]:null},
 setItem:function(k,v){_SS[k]=String(v)},removeItem:function(k){delete _SS[k]}};
var LOADS=[],moreOld=false,FEED="/s/pane/m";
function loadUntil(id,done){LOADS.push(id);
 if(typeof LOAD_OK==="function")return LOAD_OK(id,done);
 var b=node("DIV",{class:"b me","data-id":id});b.top=-500;b.appendChild(node("DIV",{class:"in"})).textContent="更早提问";
 c.appendChild(b);done(b)}
// 首屏只载入后两问：第 1 问在索引里但没在页面上
var dom=[].slice.call(c.querySelectorAll(".b.me"));dom[2].remove();
var ids=["q2","q3"];
dom.slice(0,2).forEach(function(b,i){b.dataset.id=ids[i]});
function setIndex(){QINDEX=[{id:"q1",text:"更早提问",t:"11:00",shots:0,mark:"quote"},
 {id:"q2",text:"提问1",t:"12:00",shots:0,mark:""},
 {id:"q3",text:"提问2",t:"12:01",shots:0,mark:"reply"}];qrail()}
function marks(sel){return [].slice.call(document.querySelectorAll(sel)).map(function(b){return b.getAttribute("data-m")||""})}
"""


@unittest.skipUnless(NODE, "没有 node")
class RailMarkTest(unittest.TestCase):
    def run_js(self, script):
        src = SETUP + SCENE + JUMP_JS + "\nmounts.forEach(fn=>fn());\nrail(60);setIndex();\n" + script
        r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_rail_and_directory_show_marks_for_unloaded_turns(self):
        """未载入的轮次也照样带标记：刷新后不用先把那一轮翻出来才认得出颜色。"""
        got = self.run_js(r"""
click('[data-q="d"]');
console.log(JSON.stringify({rail:marks('.qrb button'),dir:marks('.qd button')}));
""")
        self.assertEqual(got["rail"], ["quote", "", "reply"])
        self.assertEqual(got["dir"], ["quote", "", "reply"])

    def test_marks_are_explained_by_title_and_aria_only(self):
        """只加 title / aria-label，不往线和目录里塞文字、图标、徽标。"""
        got = self.run_js(r"""
var t=document.querySelectorAll('.qrb button');
var tt=[].map.call(t,function(b){return b.getAttribute("title")||""});
var ll=[].map.call(t,function(b){return b.getAttribute("aria-label")});
console.log(JSON.stringify({titles:tt,labels:ll,
 texts:[].map.call(t,function(b){return b.textContent}),
 dirText:(click('[data-q="d"]'),[].map.call(document.querySelectorAll('.qd button'),function(b){return b.textContent}))}));
""")
        self.assertEqual(got["titles"], ["引用了在等你的事项追问", "", "回应了在等你的卡"])
        self.assertIn("引用了在等你的事项追问", got["labels"][0])
        self.assertEqual(got["texts"], ["", "", ""])  # 线上没有文字
        for t in got["dirText"]:
            self.assertNotIn("等你", t)  # 目录行也不加字

    def test_marked_tick_jumps_to_the_owners_question_not_the_answer(self):
        """标记只说明这一问回了卡：点击回本人原文，不再往哪条 AI 回答上带。"""
        got = self.run_js(r"""
fire("click", document.querySelectorAll('.qrb button')[0]);
console.log(JSON.stringify({loads:LOADS,id:QINDEX[0].id}));
""")
        self.assertEqual(got["loads"], ["q1"])  # 按提问 id 翻历史，不找回答
        self.assertEqual(got["id"], "q1")

    def test_hover_and_current_do_not_take_the_semantic_color_away(self):
        """悬停/当前轮只改长度、提亮同色相，不改色：语义色规则排在 .cur/.hov 之后且带属性选择器。"""
        css = JUMP_CSS
        for sel in (".qrb button[data-m=quote]::before", ".qrb button[data-m=reply]::before"):
            self.assertGreater(css.index(sel), css.index(".qrb button.hov::before"))
            self.assertGreater(css.index(sel), css.index(".qrb button.cur::before"))
        self.assertIn(".qrb button[data-m=quote]::before{background:var(--wait)}", css)  # 引用追问=橙
        self.assertIn(".qrb button[data-m=reply]::before{background:var(--oth)}", css)  # 正式回卡=蓝
        self.assertIn(".qrb button[data-m=quote].hov::before", css)
        self.assertIn(".qrb button[data-m=reply].hov::before", css)
        self.assertIn("color-mix(in srgb,var(--wait) 72%,var(--fg))", css)  # 悬停只是提亮，不换色相
        self.assertIn("color-mix(in srgb,var(--oth) 72%,var(--fg))", css)
        self.assertIn(".qd button[data-m=quote]{box-shadow:inset 2px 0 var(--wait)}", css)
        self.assertIn(".qd button[data-m=reply]{box-shadow:inset 2px 0 var(--oth)}", css)
        self.assertNotIn("data-m=wait", css)  # 「AI 后面出过卡」的橙色已删
        self.assertNotIn("data-m=echo", css)  # 旧的分档名已删
        self.assertNotIn("data-m=aw", css)  # 单色档已换成两种来源两色
        got = self.run_js(r"""
var b=document.querySelectorAll('.qrb button');
b[2].classList.add("hov");b[0].classList.add("cur");b[0].classList.add("hov");
console.log(JSON.stringify({m0:b[0].getAttribute("data-m"),m2:b[2].getAttribute("data-m"),
 hov:b[2].className,cur:b[0].className}));
""")
        self.assertEqual(got["m0"], "quote")  # 加了 cur/hov 之后语义还在，颜色由 CSS 保证不被覆盖
        self.assertEqual(got["m2"], "reply")
        self.assertIn("hov", got["hov"])
        self.assertIn("cur", got["cur"])

    def test_no_answer_jump_path_is_left_in_the_rail_script(self):
        """跳回答的路径整条删掉（常驻小条连它自己一起被删了）：刻度/目录只回本人原文，没有重复版面。"""
        self.assertNotIn("x.mark===", JUMP_JS)  # 没有「按标记改目标」的分支
        self.assertNotIn('"ans"', JUMP_JS)
        got = self.run_js(r"""
console.log(JSON.stringify({pins:c.parentNode.querySelectorAll('.qpin').length,
 qj:c.parentNode.querySelectorAll('.qj').length, rail:c.parentNode.querySelectorAll('.qrb').length}));
""")
        self.assertEqual(got, {"pins": 0, "qj": 1, "rail": 1})  # 小条已删，右栏没有另开一块重复版面


# 索引新鲜度场景：用真 Promise 模拟 fetch，答案由测试在「请求途中」再塞新回答之后才回
FETCH_SCENE = r"""
var FETCH=[];
function fetch(url){var rec={url:url,end:qend(),resolve:null}
rec.p=new Promise(function(res){rec.resolve=res});FETCH.push(rec);return rec.p}
function reply(i,data){FETCH[i].resolve({ok:true,json:function(){return Promise.resolve(data)}})}
function laterAi(id){var b=c.appendChild(node("DIV",{class:"b ai","data-id":id}))
b.appendChild(node("DIV",{class:"in"})).textContent="新来的回答";return b}
function laterMe(id){var b=c.appendChild(node("DIV",{class:"b me","data-id":id}))
b.appendChild(node("DIV",{class:"in"})).textContent="新来的提问";return b}
function flush(){var p=Promise.resolve();for(var i=0;i<8;i++)p=p.then(function(){});return p}
"""


@unittest.skipUnless(NODE, "没有 node")
class IndexFreshnessTest(unittest.TestCase):
    """索引落后判定：同一提问下新来的回答也算变化；空索引算拿到过；切会话清干净。"""

    def run_js(self, script, scene=SCENE):
        # 挂载时本身会拉一次索引：先把那一发应掉，脚本里的 FETCH 下标才指的是自己的请求
        src = (SETUP + scene + FETCH_SCENE + JUMP_JS + "\nmounts.forEach(fn=>fn());\n"
               "reply(0,{questions:[]});\nflush().then(function(){\n" + script + "\n});\n")
        r = subprocess.run([NODE, "-e", src], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_request_snapshot_is_used_so_answers_during_the_request_are_not_lost(self):
        """发请求时抓末尾快照：请求途中新来的回答不算这份索引已包含，回来后仍判「落后」再拉一次。"""
        got = self.run_js(r"""
qloadIndex();
var sent=FETCH[1].end;              // 发请求那一刻的末尾
laterAi("a-new");                   // 请求途中来了新回答（提问 id 不变）
reply(1,{questions:[{id:"q1",text:"更早提问",mark:"aw"}]});
flush().then(function(){console.log(JSON.stringify({sent:sent,now:qend(),end:QIDX_END,
 stale:qindexStale(),n:QINDEX.length,mark:QINDEX[0].mark}))});
""")
        self.assertNotEqual(got["sent"], got["now"])  # 途中真的长出了新回答
        self.assertEqual(got["end"], got["sent"])  # 索引记的是发请求那一刻的末尾，不是回来那一刻
        self.assertTrue(got["stale"])  # 所以还判落后，会再拉一次（新回答带来的标记不会被漏掉）
        self.assertEqual(got["mark"], "aw")

    def test_successful_empty_index_counts_as_fresh(self):
        """拿到空索引也算「拿过」：空会话不会每 1.5 秒无脑重拉；真来了新消息才重拉。"""
        got = self.run_js(r"""
qloadIndex();reply(1,{questions:[]});
flush().then(function(){
 var empty={stale:qindexStale(),ok:QIDX_OK};
 laterMe("q-new");
 console.log(JSON.stringify({empty:empty,after:qindexStale()}));
});
""")
        self.assertEqual(got["empty"], {"stale": False, "ok": True})
        self.assertTrue(got["after"])

    def test_throttled_refresh_reloads_once_and_skips_when_fresh(self):
        """新消息到来只排队刷一次（1500ms 节流），并且只有真落后才发请求。"""
        got = self.run_js(r"""
qloadIndex();reply(1,{questions:[]});
flush().then(function(){
 qindexSoon();qindexSoon();laterMe("q-new");qindexSoon();
 var timersBefore=timers.size;
 tick(1500);
 flush().then(function(){console.log(JSON.stringify({timersBefore:timersBefore,fetch:FETCH.length}))});
});
""")
        self.assertEqual(got["timersBefore"], 1)  # 连着叫三次只排一个计时器
        self.assertEqual(got["fetch"], 3)  # 挂载一发 + 本用例一发 + 节流到点补一发

    def test_switching_session_drops_index_and_pending_timer(self):
        """切会话：旧索引、旧末尾快照、等着的计时器一起清掉，别让上一场替这一场去刷。"""
        got = self.run_js(r"""
qloadIndex();reply(1,{questions:[{id:"q1",text:"老会话的提问",mark:"aw"}]});
flush().then(function(){
 var before=QINDEX.length;
 qindexSoon();                       // 排了一个计时器
 qindexDrop();
 var after={n:QINDEX.length,end:QIDX_END,ok:QIDX_OK,stale:qindexStale(),fetched:FETCH.length};
 tick(1500);                         // 计时器已被清掉，不该再发请求
 flush().then(function(){console.log(JSON.stringify({before:before,after:after,fetched:FETCH.length}))});
});
""")
        self.assertEqual(got["before"], 1)
        self.assertEqual(got["after"]["n"], 0)
        self.assertEqual(got["after"]["end"], "")
        self.assertFalse(got["after"]["ok"])
        self.assertTrue(got["after"]["stale"])
        self.assertEqual(got["after"]["fetched"], got["fetched"])  # 被清掉的计时器没有偷偷再发请求


if __name__ == "__main__":
    unittest.main()
