"""执行真实pending前端函数；DOM、存储和fetch均为本地假对象。"""
import json
import subprocess
import unittest

from tests.test_mirror_esc_ui_state import DOM
from tower_app.features.web.chat.mirror_ui_chat import EXT_JS
from tower_app.features.web.chat.mirror_ui_esc import ESC_JS
from tower_app.features.web.chat.mirror_transcript_parse import _parse
from tower_app.features.web.chat.mirror_bubbles import _bubble
from html.parser import HTMLParser


class SendStateTest(unittest.TestCase):
    def run_js(self, body):
        script = DOM + EXT_JS + ESC_JS + '\nmounts[0]();mounts[1]();\n'
        script += '(async function(){' + body + '})().catch(e=>{console.error(e);process.exit(1)});'
        r = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_failed_reservation_leaves_input_without_ghost_card_or_request(self):
        got = self.run_js('type("未投递原文");sessionStorage.setItem=function(){throw Error("quota")};'
                          'var r=scReserve(txt.value,[]);scFeed({});'
                          'console.log(JSON.stringify([r,scAll(P).length,bubbles.length,txt.value,calls.length]));')
        self.assertEqual(got, [None, 0, 0, '未投递原文', 0])

    def test_failed_same_text_reservation_does_not_pollute_existing_pending(self):
        got = self.run_js('var first=scReserve("相同原文",[]);type("相同原文");'
                          'sessionStorage.setItem=function(){throw Error("quota")};'
                          'var r=scReserve(txt.value,[]);scFeed({});var rows=scRead(scIdentity());'
                          'console.log(JSON.stringify([r,rows.length,rows[0].id===first.id,rows[0].ambiguous,bubbles.length,txt.value]));')
        self.assertEqual(got, [None, 1, True, False, 1, '相同原文'])

    def test_failed_readback_rolls_back_persisted_reservation_as_well(self):
        got = self.run_js('var first=scReserve("已有原文",[]),read=sessionStorage.getItem,count=0;'
                          'sessionStorage.getItem=function(k){if(k.startsWith(SC_PREFIX)&&++count===2)throw Error("verify");return read(k)};'
                          'var r=scReserve("未投递新原文",[]);sessionStorage.getItem=read;scMemory={};scFault="";'
                          'var rows=scRead(scIdentity());console.log(JSON.stringify([r,rows.length,rows[0].id===first.id,rows[0].ambiguous]));')
        self.assertEqual(got, [None, 1, True, False])

    def test_reserve_twenty_records_then_rejects_without_clearing_input(self):
        got = self.run_js('for(var i=0;i<20;i++)if(!scReserve("原文"+i,[]))throw Error("early reject");'
                          'type("第21条保留输入");var r=scReserve(txt.value,[]);'
                          'console.log(JSON.stringify([r,scRead(scIdentity()).length,txt.value,calls.length,say.textContent.includes("20条")]));')
        self.assertEqual(got, [None, 20, '第21条保留输入', 0, True])

    def test_reserve_without_ready_identity_rejects_without_dispatch(self):
        got = self.run_js('type("身份变化后待就绪原文");c.dataset.sendSid="";'
                          'var r=scReserve(txt.value,[]);console.log(JSON.stringify([r,scAll(P).length,txt.value,calls.length]));')
        self.assertEqual(got, [None, 0, '身份变化后待就绪原文', 0])

    def match_setup(self):
        return ('var old=el("b me");old.dataset={id:"old",sendKey:"full-key"};bubbles=[old];'
                'var r=scReserve("新原文",[]);scCard(r);var real=el("b me");'
                'real.dataset={id:"new",sendKey:"full-key"};bubbles.push(real);'
                'var receipt={state:"correlated",key:"full-key",before:["old"],cursor:"old",match:"new"};')

    def test_queued_card_without_server_receipt_is_dropped_but_others_stay(self):
        """看板重启后回执丢了：本地「排队中」的卡片要收掉；没标排队的照旧留着等用户处理。"""
        out = self.run_js("""t.value='排队的';var q=scReserve('排队的',[]);t.value='普通的';var n=scReserve('普通的',[]);
scUpdate(q,{state:'delivered',diagnostic:'queued'});scUpdate(n,{state:'delivered'});
scFeed({send_identity:{key:scIdentity()},send_receipts:[]});var left=scAll(P).map(function(r){return r.text});
scFeed({});console.log(JSON.stringify({left:left,after:scAll(P).length}))""")
        self.assertEqual(out['left'], ['普通的'])
        self.assertEqual(out['after'], 1)


    def recovered_setup(self, kind="attachment", text="忙时补充的问题"):
        # 真实 2.1.323 queued_command / 普通 user 的脱敏形状；图片不影响文字证明。
        prompt = '[Image #13] [Image #14]\n\n<pasted_content id="715b">\n' + text + '\n[附 2 个文件]\n</pasted_content id="715b">'
        content = [dict(type="text", text=prompt), dict(type="image", source=dict(type="base64", media_type="image/png", data="QUJD"))]
        rec = dict(type=kind, uuid="fixture", timestamp="2026-11-14T04:56:36.118Z")
        if kind == "attachment":
            rec["attachment"] = dict(type="queued_command", prompt=content, humanTurn=True,
                                     origin=dict(kind="human"), commandMode="prompt")
        elif kind == "user":
            rec["message"] = dict(role="user", content=content)
        elif kind == "codex":
            rec = dict(type="response_item", timestamp=rec["timestamp"],
                       payload=dict(type="message", role="user", content=[dict(type="input_text", text=prompt)]))
        elif kind == "pi":
            rec = dict(type="message", timestamp=rec["timestamp"], message=dict(role="user", content=content))
        else:
            rec["type"] = "user"
            rec["message"] = dict(role="user", content=[dict(type="tool_result", content="The user sent a new message while you were working:\n" + text)])
        parsed = _parse([json.dumps(rec)])
        attrs = []
        class Attrs(HTMLParser):
            def handle_starttag(self, tag, attributes):
                if tag == "div" and dict(attributes).get("data-id"):
                    attrs.append(dict(attributes))
        for m in parsed:
            if m[0] == "me":
                Attrs().feed(_bubble(*m[:4])[1])
        dataset = {k[5:]: v for k, v in (attrs[0] if attrs else {}).items() if k.startswith("data-")}
        # HTML dataset 转为浏览器的 camelCase。
        dataset = {''.join([k.split('-')[0]] + [v.title() for v in k.split('-')[1:]]): v for k, v in dataset.items()}
        return ('var old=el("b me");old.dataset={id:"old"};bubbles=[old];'
                'var r=scReserve(' + json.dumps(text) + ',[]);'
                'scUpdate(r,{state:"unknown",at:Date.parse("2026-11-14T04:56:35Z")});scCard(r);'
                'var real=el("b me");real.dataset=' + json.dumps(dataset) + ';bubbles.push(real);'
                'sessionStorage.key=i=>Object.keys(saved)[i];Object.defineProperty(sessionStorage,"length",{get:()=>Object.keys(saved).length});'
                'scMemory={};Date.now=function(){return Date.parse("2026-11-14T05:56:36Z")};')

    def test_restart_recovers_real_queued_and_regular_user_messages(self):
        for kind in ("attachment", "user", "codex", "pi"):
            with self.subTest(kind=kind):
                got = self.run_js(self.recovered_setup(kind) +
                    'scFeed({send_identity:{key:scIdentity()},send_receipts:[]});'
                    'console.log(JSON.stringify([scAll(P).length,bubbles.includes(real),calls.length]));')
                self.assertEqual(got, [0, True, 0])

    def test_user_proof_is_present_at_utf8_byte_limit(self):
        for text in ("x" * 16384, "中" * 5461 + "x"):
            with self.subTest(utf8_bytes=len(text.encode("utf-8")), chars=len(text)):
                self.assertEqual(len(text.encode("utf-8")), 16384)
                markup = _bubble("me", "", text, "2026-11-14T04:56:36Z")[1]
                self.assertIn(' data-send-text="', markup)
                self.assertIn(' data-send-at="2026-11-14T04:56:36Z"', markup)

    def test_user_proof_is_absent_above_utf8_byte_limit(self):
        for text in ("x" * 16385, "中" * 5461 + "xx"):
            with self.subTest(utf8_bytes=len(text.encode("utf-8")), chars=len(text)):
                self.assertEqual(len(text.encode("utf-8")), 16385)
                markup = _bubble("me", "", text, "2026-11-14T04:56:36Z")[1]
                self.assertFalse(' data-send-text="' in markup)
                self.assertFalse(' data-send-at="' in markup)

    def test_restart_recovery_keeps_unproven_or_ambiguous_messages(self):
        changes = ['real.dataset.sendAt="2000-01-01T00:00:00Z"',
                   'delete real.dataset.sendAt', 'scUpdate(r,{cursor:null})',
                   'scUpdate(r,{before:null})', 'scUpdate(r,{at:null})',
                   'scUpdate(r,{at:Date.parse("2000-01-01T00:00:00Z")})',
                   'real.dataset.sendText="其他文本"', 'bubbles=bubbles.filter(x=>x!==old)',
                   'c.dataset.sendIdentity="changed"', 'c.dataset.sendSid="changed"',
                   'c.dataset.historyRev="changed"', 'scUpdate(r,{state:"rejected"})',
                   'scUpdate(r,{ambiguous:true})',
                   'var extra=el("b me");extra.dataset=Object.assign({},real.dataset,{id:"extra"});bubbles.push(extra)',
                   'scReserve(r.text,[])', 'scReserve(r.text+"\\n[附 1 个文件]\\n/tmp/other.png",[])']
        for change in changes:
            with self.subTest(change=change):
                got = self.run_js(self.recovered_setup() + change + ';'
                    'scFeed({send_identity:{key:scIdentity()},send_receipts:[]});'
                    'console.log(JSON.stringify(scAll(P).length));')
                self.assertGreaterEqual(got, 1)

    def test_restart_recovery_compares_full_unmasked_text(self):
        for text, other in [("x" * 220 + "a", "x" * 220 + "b"), ("password=one", "password=two"),
                            ("核对[附 1 个文件]甲", "核对[附 1 个文件]乙")]:
            got = self.run_js(self.recovered_setup(text=text) +
                'real.dataset.sendText=' + json.dumps(other) + ';'
                'scFeed({send_identity:{key:scIdentity()},send_receipts:[]});'
                'console.log(JSON.stringify(scAll(P).length));')
            self.assertEqual(got, 1)

    def test_tool_result_midturn_phrase_is_not_delivery_evidence(self):
        got = self.run_js(self.recovered_setup("tool") +
            'scFeed({send_identity:{key:scIdentity()},send_receipts:[]});'
            'console.log(JSON.stringify(scAll(P).length));')
        self.assertEqual(got, 1)

    def test_queued_card_is_one_line_with_send_now_button(self):
        out = self.run_js("""var k=scIdentity();var base={id:'send-q1',pane:P,identity:k,text:'hi',at:Date.now(),state:'delivered',attachments:['a.png']};
var q=scCard(Object.assign({},base,{diagnostic:'queued',runtime:'claude'})),qs=q.querySelector('.pst');
var qa=scCard(Object.assign({},base,{id:'send-q2',diagnostic:'queued',runtime:'agy',send_now:true})),qas=qa.querySelector('.pst');
var w=scCard(Object.assign({},base,{id:'send-w1'})),ws=w.querySelector('.pst');
var n=scCard(Object.assign({},base,{id:'send-n1',at:Date.now()-65000})),ns=n.querySelector('.pst');
console.log(JSON.stringify({q:q.classList.contains('queued'),qt:scStateText(q._sc),qb:qs.children.map(function(x){return x.textContent}),
qab:qas.children.map(function(x){return x.textContent}),
w:w.classList.contains('queued'),wacts:!!ws.querySelector('.send-actions'),
n:n.classList.contains('queued'),nb:ns.children.length}))""")
        self.assertTrue(out['q'])
        self.assertIn('排队中', out['qt'])
        self.assertEqual(out['qb'], ['立即发送'])
        self.assertEqual(out['qab'], ['立即发送'])
        self.assertTrue(out['w'])
        self.assertFalse(out['wacts'])
        self.assertFalse(out['n'])
        self.assertGreaterEqual(out['nb'], 2)

    def test_try_match_closes_only_pending_and_preserves_canonical(self):
        got = self.run_js(self.match_setup() + 'var ok=scTryMatch(r,receipt);'
                          'console.log(JSON.stringify([ok,scRead(scIdentity()).length,bubbles.includes(old),bubbles.includes(real),bubbles.length,calls.length]));')
        self.assertEqual(got, [True, 0, True, True, 2, 0])

    def test_try_match_success_adds_no_confirmation_label(self):
        got = self.run_js(self.match_setup() + 'scTryMatch(r,receipt);'
                          'console.log(JSON.stringify([real.querySelectorAll(".pst").length,'
                          'real.textContent.indexOf("会话已出现同内容")>=0,real.querySelectorAll("div").length]));')
        self.assertEqual(got, [0, False, 0])

    def test_try_match_rejects_identity_change(self):
        got = self.run_js(self.match_setup() + 'c.dataset.sendIdentity="another-identity";'
                          'console.log(JSON.stringify([scTryMatch(r,receipt),scRead(r.identity).length,bubbles.includes(real)]));')
        self.assertEqual(got, [False, 1, True])

    def test_try_match_rejects_multiple_new_same_content_items(self):
        got = self.run_js(self.match_setup() + 'var extra=el("b me");extra.dataset={id:"new2",sendKey:"full-key"};bubbles.push(extra);'
                          'console.log(JSON.stringify([scTryMatch(r,receipt),scRead(r.identity).length]));')
        self.assertEqual(got, [False, 1])

    def test_queue_head_groups_multiple_queued_items_and_clears_when_empty(self):
        """多条排队消息顶部自动生成 Alma 风格汇总头栏（条数 + 立即发送），队列清空后自动移除。"""
        out = self.run_js("""
c.insertBefore=function(node,ref){
  var old=bubbles.indexOf(node);if(old>=0)bubbles.splice(old,1);
  var at=bubbles.indexOf(ref);if(at>=0)bubbles.splice(at,0,node);else bubbles.push(node);
  node.parentNode=c;return node;
};
c.querySelector=function(q){return q==='.sc-qhead'?(bubbles.find(function(x){return x.className==='sc-qhead'})||null):null};
var origQsa=c.querySelectorAll;
c.querySelectorAll=function(q){
  if(q==='.pend.queued')return bubbles.filter(function(x){return x.classList.contains('pend')&&x.classList.contains('queued')});
  return origQsa(q);
};
var r1=scReserve('第一条排队',[]),r2=scReserve('第二条排队',[]);
var receipts=[
  {id:r1.id,identity:r1.identity,state:'delivered',diagnostic:'queued',send_now:true},
  {id:r2.id,identity:r2.identity,state:'delivered',diagnostic:'queued',send_now:true}
];
scFeed({send_identity:{key:scIdentity()},send_receipts:receipts});
var head=bubbles.find(function(x){return x.className==='sc-qhead'});
var headIdx=bubbles.indexOf(head);
var qCards=bubbles.filter(function(x){return x.classList.contains('queued')});
var inGroup=qCards.every(function(x){return x.classList.contains('in-qgroup')});
var tx=head&&head._tx?head._tx.textContent:'';
var goText=head&&head._go?head._go.textContent:'';
if(head&&head._go)head._go.onclick();
scFeed({send_identity:{key:scIdentity()},send_receipts:[
  {id:r1.id,identity:r1.identity,state:'delivered',diagnostic:'read',send_now:true},
  {id:r2.id,identity:r2.identity,state:'delivered',diagnostic:'read',send_now:true}
]});
var headAfter=bubbles.find(function(x){return x.className==='sc-qhead'})||null;
console.log(JSON.stringify({headIdx:headIdx,tx:tx,goText:goText,inGroup:inGroup,qCount:qCards.length,keyCalls:calls.filter(function(x){return x.url.endsWith('/key')}),headAfter:headAfter}));
""")
        self.assertEqual(out['headIdx'], 0)
        self.assertEqual(out['qCount'], 2)
        self.assertTrue(out['inGroup'])
        self.assertIn('2 条排队中', out['tx'])
        self.assertEqual(out['goText'], '立即发送')
        self.assertEqual(len(out['keyCalls']), 1)
        self.assertEqual(out['keyCalls'][0]['body'], {'key': 'send_now'})
        self.assertIsNone(out['headAfter'])

    def test_queue_css_keeps_dashed_border_and_mobile_touch_target(self):
        from tower_app.features.web.chat.mirror_ui_send_state import SEND_CSS
        from tower_app.features.web.core.mirror_ui_chatstyle import CSS as CHATSTYLE_CSS
        self.assertIn('1px dashed', SEND_CSS)
        self.assertIn('.sc-qhead', SEND_CSS)
        self.assertIn('html:not(#_s):not(#_t):not(#_u) body .chat>.b.me.pend.queued', SEND_CSS)
        self.assertIn('min-height:30px', SEND_CSS)
        self.assertIn('min-height:40px', SEND_CSS)
        self.assertIn('1px dashed', CHATSTYLE_CSS)

    def test_queue_head_hides_send_now_when_unsupported(self):
        """非 claude 且 send_now=false 时，汇总头栏只显条数，不渲染立即发送按钮。"""
        out = self.run_js("""
c.dataset.sendRuntime='other';
c.insertBefore=function(node,ref){
  var old=bubbles.indexOf(node);if(old>=0)bubbles.splice(old,1);
  var at=bubbles.indexOf(ref);if(at>=0)bubbles.splice(at,0,node);else bubbles.push(node);
  node.parentNode=c;return node;
};
c.querySelector=function(q){return q==='.sc-qhead'?(bubbles.find(function(x){return x.className==='sc-qhead'})||null):null};
var origQsa=c.querySelectorAll;
c.querySelectorAll=function(q){
  if(q==='.pend.queued')return bubbles.filter(function(x){return x.classList.contains('pend')&&x.classList.contains('queued')});
  return origQsa(q);
};
var r1=scReserve('排队一条',[]);
scFeed({send_identity:{key:scIdentity()},send_receipts:[{id:r1.id,identity:r1.identity,state:'delivered',diagnostic:'queued',send_now:false}]});
var head=bubbles.find(function(x){return x.className==='sc-qhead'});
console.log(JSON.stringify({tx:head&&head._tx?head._tx.textContent:'',hasGo:!!(head&&head._go)}));
""")
        self.assertIn('1 条排队中', out['tx'])
        self.assertFalse(out['hasGo'])

    def test_all_ai_plugins_declare_send_now_key(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent / 'tower_plugins'
        for name in ('ai_claude', 'ai_agy', 'ai_codex', 'ai_opencode', 'ai_pi'):
            text = (root / name / 'tool.py').read_text(encoding='utf-8')
            self.assertIn('SEND_NOW_KEY', text, f'{name} missing SEND_NOW_KEY')
