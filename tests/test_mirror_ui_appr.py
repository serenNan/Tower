"""用 Node 验证确认卡提交后的状态，不连接浏览器或真实会话。"""
import json
import shutil
import subprocess
import unittest
from unittest import mock

from tests.test_mirror_askq_review import REVIEW
from tests.test_mirror_askq_multi import MULTI, Q_SIZE, Q_EXTRA, TWO_Q1
from tests.test_mirror_askq_free import WHO, shot
from tests.test_mirror_approve import CLAUDE
from tests.test_mirror_remote import srv  # 初始化 scripts 导入路径
from tower_app.features.web.chat.mirror_ui_appr import APPR_JS
from tower_app.features.web.chat.mirror_ui_chat import EXT_JS

ASK = shot("typed")
DOM = r"""
var hooks=[],mounts=[],P="w1:p1",pdU=0,navigator={},polls=0;
function $(id){return null}
function element(){var e={children:[],dataset:{},appendChild:function(x){this.children.push(x)},
querySelectorAll:function(s){var t=s.split(",");return this.children.flatMap(function(x){return (t.indexOf(x.tagName)>=0?[x]:[]).concat(x.querySelectorAll(s))})},
setAttribute:function(){},style:{},find:function(t){return this.children.flatMap(function(x){return (x.tagName===t?[x]:[]).concat(x.find?x.find(t):[])})}};
Object.defineProperty(e,"textContent",{get:function(){return this.text||""},set:function(v){this.text=v;this.children=[]}});return e}
var document={createElement:function(t){var e=element();e.tagName=t;return e}};
function setTimeout(){}
function poll(){polls++;hooks[1]({appr:card})}
"""


@unittest.skipUnless(shutil.which("node"), "需要 node 验证确认卡状态")
class TestApprovalState(unittest.TestCase):
    def run_js(self, code, ok=True, screen=REVIEW, questions=None):
        card = srv.sess.appr.parse_prompt(screen)
        if questions:
            card = srv.sess.appr.askq.card(questions, screen, card)
        if screen == REVIEW:
            card["review"] = True
        script = DOM + EXT_JS + APPR_JS + "\nvar card=" + json.dumps(card) + ";"
        script += 'ap=element();ap.dataset.tok="token";note=element();appr(card);'
        script += "var fetch=function(){return Promise.resolve({ok:" + json.dumps(ok)
        script += ',text:function(){return Promise.resolve("result")}})};'
        script += "(async function(){" + code + "})().catch(function(e){console.error(e);process.exitCode=1});"
        r = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_success_hides_review_even_when_poll_returns_old_screen(self):
        got = self.run_js('pick({n:1});await new Promise(setImmediate);'
                          'console.log(JSON.stringify([ap.children.length,polls,note.textContent]));')
        self.assertEqual(got, [0, 1, "result"])

    def test_multi_success_hides_card_before_poll_and_ignores_stale_feed(self):
        got = self.run_js('poll=function(){polls++};pick({multi:[1,2,3,4]});await new Promise(setImmediate);'
                          'var immediate=ap.children.length;hooks[1]({appr:card});'
                          'console.log(JSON.stringify([immediate,ap.children.length,polls,note.textContent]));', screen=MULTI)
        self.assertEqual(got, [0, 0, 1, "result"])

    def test_multi_success_clears_card_when_session_is_running(self):
        got = self.run_js('poll=function(){polls++;hooks[1]({appr:null,status:"在跑"})};'
                          'pick({multi:[1,4]});await new Promise(setImmediate);'
                          'console.log(JSON.stringify(ap.children.length));', screen=MULTI)
        self.assertEqual(got, 0)

    def test_wizard_submit_uses_the_same_completion_path(self):
        got = self.run_js('var bs=ap.querySelectorAll("button");bs[0].onclick();'
                          'bs=ap.querySelectorAll("button");bs[bs.length-1].onclick();'
                          'bs=ap.querySelectorAll("button");bs[0].onclick();'
                          'bs=ap.querySelectorAll("button");bs[bs.length-2].onclick();'
                          'await new Promise(setImmediate);console.log(JSON.stringify([ap.children.length,polls]));',
                          screen=TWO_Q1, questions=[Q_SIZE, Q_EXTRA])
        self.assertEqual(got, [0, 1])

    SEND = 'var bodies=[];fetch=function(u,o){bodies.push(JSON.parse(o.body));return Promise.resolve({ok:OK,text:function(){return Promise.resolve("result")}})};'
    WRITE = 'function write(v){var x=ap.find("textarea")[0];x.value=v;x.oninput()}function labels(){return ap.querySelectorAll("button").map(function(b){return (b.text||b.children.map(function(c){return c.text}).join(""))+(b.disabled?"(灰)":"")})}'

    def test_last_option_is_an_input_and_sends_own_words(self):
        """最后一项之前点了只提示「去输入框回复」，而回复框在等确认时又不让发，等于没法答。"""
        got = self.run_js(self.SEND.replace("OK", "true") + self.WRITE + 'var before=labels();write("agy 吧，gemini");var after=labels();var bs=ap.querySelectorAll("button");bs[bs.length-1].onclick();'
                          'await new Promise(setImmediate);console.log(JSON.stringify([before,after,bodies,ap.children.length]));', screen=ASK, questions=[WHO])
        opts = ["Codex（建议）", "pi + DeepSeek", "这条仍用 Claude"]
        self.assertEqual(got, [opts + ["发送(灰)"], opts + ["发送"], [{"answers": [[]], "texts": ["agy 吧，gemini"], "q": WHO["question"]}], 0])

    def test_own_words_survive_a_failed_send(self):
        got = self.run_js(self.SEND.replace("OK", "false") + self.WRITE + 'write("写了半天");var bs=ap.querySelectorAll("button");bs[bs.length-1].onclick();await new Promise(setImmediate);'
                          'console.log(JSON.stringify([ap.find("textarea")[0].value,labels().pop()]));', screen=ASK, questions=[WHO])
        self.assertEqual(got, ["写了半天", "发送"])

    def test_input_is_locked_while_sending(self):
        """发送途中再打字会把发送键又点亮，同一份回答能交两次。"""
        got = self.run_js('var n=0;fetch=function(){n++;return new Promise(function(){})};' + self.WRITE + 'write("好");ap.querySelectorAll("button").pop().onclick();ap.querySelectorAll("button").pop().onclick();'
                          'console.log(JSON.stringify([n,ap.find("textarea")[0].disabled]));', screen=ASK, questions=[WHO])
        self.assertEqual(got, [1, True])

    def test_sent_words_are_forgotten(self):
        got = self.run_js(self.SEND.replace("OK", "true") + self.WRITE + 'delete card.id;ap.dataset.k="";appr(card);write("好");ap.querySelectorAll("button").pop().onclick();await new Promise(setImmediate);'
                          'hooks[1]({appr:null});hooks[1]({appr:card});console.log(JSON.stringify(ap.find("textarea")[0].value));', screen=ASK, questions=[WHO])
        self.assertEqual(got, "")

    def test_own_words_do_not_leak_into_the_next_question(self):
        got = self.run_js(self.WRITE + 'write("上一题的");appr(Object.assign({},card,{q:"另一题？"}));console.log(JSON.stringify(ap.find("textarea")[0].value));', screen=ASK, questions=[WHO])
        self.assertEqual(got, "")

    def test_wizard_mixes_choices_and_own_words(self):
        got = self.run_js(self.SEND.replace("OK", "true") + self.WRITE +
                          'var bs=ap.querySelectorAll("button");bs[0].onclick();write("中份");var one=labels();ap.querySelectorAll("button").pop().onclick();'
                          'bs=ap.querySelectorAll("button");bs[1].onclick();write("多加葱");var two=labels();bs[bs.length-2].onclick();await new Promise(setImmediate);'
                          'console.log(JSON.stringify([one,two,bodies]));', screen=TWO_Q1, questions=[Q_SIZE, Q_EXTRA])
        self.assertEqual(got[0], ["Small", "Large", "下一题"])  # 单选题写了字，前面选的就不算
        self.assertEqual(got[1], ["Salt", "✔ Pepper", "Chili", "提交（已选 3）", "上一题"])
        self.assertEqual(got[2], [{"answers": [[], [2]], "texts": ["中份", "多加葱"], "q": "Size?"}])

    def test_option_that_needs_typing_without_support_says_where_to_go(self):
        got = self.run_js('delete card.free;ap.dataset.k="";appr(card);ap.querySelectorAll("button")[3].onclick();console.log(JSON.stringify([ap.find("textarea").length,note.textContent]));',
                          screen=ASK, questions=[WHO])
        self.assertEqual(got, [0, "这个选项要打字，请到终端里写"])

    def test_multi_next_confirmation_can_appear(self):
        for same_question in (False, True):
            with self.subTest(same_question=same_question):
                change = 'hooks[1]({appr:null});' if same_question else 'card=Object.assign({},card,{q:"New question?"});'
                got = self.run_js('pick({multi:[1]});await new Promise(setImmediate);' + change +
                                  'hooks[1]({appr:card});console.log(JSON.stringify(ap.children.length>0));', screen=MULTI)
                self.assertTrue(got)

    def test_same_text_new_round_without_empty_feed_is_visible(self):
        got = self.run_js('card.id="t1";appr(card);pick({multi:[1]});await new Promise(setImmediate);'
                          'var stale=ap.children.length;card=Object.assign({},card,{id:"t2"});hooks[1]({appr:card});'
                          'console.log(JSON.stringify([stale,ap.children.length>0]));', screen=MULTI)
        self.assertEqual(got, [0, True])

    def test_completed_round_stays_hidden_when_stale_screen_changes(self):
        got = self.run_js('card.id="t1";appr(card);pick({multi:[1]});await new Promise(setImmediate);'
                          'card=Object.assign({},card,{cur:1});hooks[1]({appr:card});'
                          'console.log(JSON.stringify(ap.children.length));', screen=MULTI)
        self.assertEqual(got, 0)

    def test_completed_multi_stays_hidden_on_stale_review_feed(self):
        with mock.patch.object(srv.sess.appr.askq, "pending", return_value=("t1", [Q_SIZE, Q_EXTRA])):
            review = srv.sess.appr._build({}, REVIEW)
        got = self.run_js('card.id="t1";appr(card);pick({answers:[[2],[1,3]]});await new Promise(setImmediate);'
                          'hooks[1]({appr:' + json.dumps(review) + '});'
                          'console.log(JSON.stringify(ap.children.length));', screen=TWO_Q1, questions=[Q_SIZE, Q_EXTRA])
        self.assertEqual(got, 0)

    def test_multi_failure_keeps_retry_available(self):
        got = self.run_js('pick({multi:[1]});await new Promise(setImmediate);'
                          'console.log(JSON.stringify([ap.children.length>0,ap.querySelectorAll("button").some(function(b){return !b.disabled}),apDone]));',
                          screen=MULTI, ok=False)
        self.assertEqual(got, [True, True, None])

    def test_multi_late_response_does_not_clear_another_pane(self):
        got = self.run_js('pick({multi:[1]});P="other";await new Promise(setImmediate);'
                          'console.log(JSON.stringify([ap.children.length>0,polls,apDone]));', screen=MULTI)
        self.assertEqual(got, [True, 0, None])

    def test_failure_keeps_card_and_reenables_buttons(self):
        got = self.run_js('pick({n:1});await new Promise(setImmediate);'
                          'console.log(JSON.stringify([ap.children.length>0,ap.querySelectorAll("button").every(function(b){return !b.disabled})]));', ok=False)
        self.assertEqual(got, [True, True])

    def test_changed_feed_can_show_next_confirmation(self):
        got = self.run_js('pick({n:2});await new Promise(setImmediate);hooks[1]({appr:null});'
                          'hooks[1]({appr:card});console.log(JSON.stringify(ap.children.length>0));')
        self.assertTrue(got)

    def test_permission_box_behavior_is_unchanged(self):
        got = self.run_js('pick({n:1});await new Promise(setImmediate);console.log(JSON.stringify(ap.children.length>0));', screen=CLAUDE)
        self.assertTrue(got)

    def test_late_response_does_not_clear_another_pane(self):
        got = self.run_js('pick({n:1});P="other";await new Promise(setImmediate);'
                          'console.log(JSON.stringify([ap.children.length>0,polls]));')
        self.assertEqual(got, [True, 0])
