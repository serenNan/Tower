"""发送 + Esc 取回的前端行为：跑真实 POST_JS / ESC_JS / REW_JS + 假 DOM（node，不启浏览器）。

只锁这条闭环：投递后按 Esc，按键那一刻快照的那条才可能被取回；已有输出、又发了新的、
取消/失败、失败请求、有新草稿这几种都不许假报「已放回」。
"""
import unittest

from tests.rewind_modal_harness import ESC_JS, HAS_NODE, REW_JS, run_chain

POST_JS = "var scFlights=[];var esBusy2=0;\n" + """
function scHasFlight(p){return scFlights.some(function(x){return !x.done&&x.p===p})}
var scJustSentAt=0;
function scJustSent(p){return false}
function scClearSent(p){}
function scCancelInflight(p){
var list=scFlights.filter(function(x){return !x.done&&x.p===p});
if(!list.length)return null;
var how=false;list.forEach(function(fl){if(!fl.submitted){how="restored";if(!t.value)t.value=fl.v;fl.done=true;scFlights=scFlights.filter(function(x){return x!==fl})}});
if(!how)return {kind:"wait",sent:Promise.resolve(true)};
return {kind:"cancelled",how:how}}
function post(b,v,it){
var st=b._sc&&b._sc.state;
var fl={p:P,b:b,v:v,it:it||[],submitted:st!=="requesting",done:false};scFlights.push(fl);
esTrack(b,v,it);
fl.sent=Promise.resolve(true);
b._sent=fl.sent;
return fl}
"""


def run(expr, parts=None):
    return run_chain(expr, parts if parts is not None else [POST_JS, ESC_JS, REW_JS])


def undos(calls):
    return [c for c in calls if c["u"].endswith("/undo")]


@unittest.skipUnless(HAS_NODE, "没有 node")
class TestSendThenEscReclaims(unittest.TestCase):
    def test_inflight_send_is_cancelled_and_text_comes_back(self):
        got = run("""(async function(){
var b=sent("刚发的话","s1","requesting");post(b,"刚发的话",[]);
esc();await flush();return {tv:t.value,und:0,note:note.textContent,calls:calls}})()""")
        self.assertEqual(got["tv"], "刚发的话", got)
        self.assertEqual([c for c in got["calls"] if c["u"].endswith("/stop")], [], got)  # 先取消上传，不误停
        self.assertIn("已放回", got["note"])

    def test_delivered_send_stops_then_reclaims(self):
        got = run("""(async function(){
var b=sent("刚发的话","s1","delivered");post(b,"刚发的话",[]);
LAST.status="在跑";esc();await flush();await flush();
return {tv:t.value,stops:calls.filter(function(c){return /\\/stop$/.test(c.u)}).length,
undos:calls.filter(function(c){return /\\/undo$/.test(c.u)}).map(function(c){return c.body}),note:note.textContent}})()""")
        self.assertEqual(got["stops"], 1, got)
        self.assertEqual(got["undos"], [{"text": "刚发的话", "claimed": True}], got)
        self.assertEqual(got["tv"], "刚发的话", got)

    def test_existing_output_left_alone(self):
        got = run("""(async function(){
var b=sent("刚发的话","s1","delivered");post(b,"刚发的话",[]);
bubble("b ai","turn-old");bubble("b ai","turn-new");  // 发送之后新出现的回复
LAST.status="在跑";esc();await flush();await flush();
return {tv:t.value,undos:calls.filter(function(c){return /\\/undo$/.test(c.u)}).length,note:note.textContent}})()""")
        self.assertEqual(got["tv"], "", got)
        self.assertEqual(got["undos"], 0, got)  # 已在回复：只停，不去打扰终端
        self.assertIn("回复", got["note"])

    def test_old_reply_before_send_does_not_block_reclaim(self):
        got = run("""(async function(){
bubble("b ai","turn-old");  // 发送前就有的回复，不算这轮输出
var b=sent("刚发的话","s1","delivered");post(b,"刚发的话",[]);
LAST.status="在跑";esc();await flush();await flush();
return {tv:t.value,note:note.textContent}})()""")
        self.assertEqual(got["tv"], "刚发的话", got)

    def test_two_sends_in_a_row_only_newest_is_reclaimed(self):
        got = run("""(async function(){
var a=sent("第一条","a","delivered");post(a,"第一条",[]);
var b=sent("第二条","b","delivered");post(b,"第二条",[]);
LAST.status="在跑";esc();await flush();await flush();
return {tv:t.value,undos:calls.filter(function(c){return /\\/undo$/.test(c.u)}).map(function(c){return c.body.text}),
button:!!escBtn()}})()""")
        self.assertEqual(got["undos"], ["第二条"], got)
        self.assertEqual(got["tv"], "第二条", got)

    def test_rejected_send_gives_no_candidate(self):
        got = run("""(async function(){
var a=sent("第一条","a","delivered");post(a,"第一条",[]);
var b=sent("第二条","b","rejected");post(b,"第二条",[]);
LAST.status="在跑";esc();await flush();await flush();
return {tv:t.value,undos:calls.filter(function(c){return /\\/undo$/.test(c.u)}).length,note:note.textContent,
button:!!escBtn()}})()""")
        self.assertEqual(got["tv"], "", got)
        self.assertEqual(got["undos"], 0, got)
        self.assertFalse(got["button"], got)  # 上一条已投递也不许被这次打断顺手取回

    def test_switch_pane_does_not_fill_new_page(self):
        got = run("""(async function(){
var b=sent("刚发的话","s1","delivered");post(b,"刚发的话",[]);
LAST.status="在跑";esc();P="other";await flush();await flush();
return {tv:t.value,note:note.textContent}})()""")
        self.assertEqual(got["tv"], "", got)

    def test_undo_failure_keeps_manual_button_without_fake_success(self):
        got = run("""(async function(){
undoReply={ok:false,status:409,txt:"终端输入框里是别的字"};
var b=sent("刚发的话","s1","delivered");post(b,"刚发的话",[]);
LAST.status="在跑";esc();await flush();await flush();
return {tv:t.value,note:note.textContent,button:!!escBtn()}})()""")
        self.assertEqual(got["tv"], "", got)
        self.assertNotIn("已放回", got["note"], got)  # 不许假报
        self.assertTrue(got["button"], got)

    def test_manual_take_back_is_local_only_and_respects_new_draft(self):
        got = run("""(async function(){
undoReply={ok:false,status:409,txt:"读不到终端输入框"};
var b=sent("刚发的话","s1","delivered");post(b,"刚发的话",[]);
LAST.status="在跑";esc();await flush();await flush();
var before=calls.length;t.value="新写的稿子";escBtn().onclick();await flush();
var mid={tv:t.value,n:calls.length-before};
t.value="";escBtn().onclick();await flush();
return {mid:mid,tv:t.value,n:calls.length-before,note:note.textContent}})()""")
        self.assertEqual(got["mid"], {"tv": "新写的稿子", "n": 0}, got)  # 有新稿：不覆盖、不多发请求
        self.assertEqual(got["tv"], "刚发的话", got)  # 清空后本地取回
        self.assertEqual(got["n"], 0, got)  # 手动取回不再打后端

    def test_attachments_never_mixed_into_new_draft(self):
        got = run("""(async function(){
var b=sent("带图的话","s1","delivered");b._sc.attachments=["a.png"];
post(b,"带图的话",[{f:{name:"a.png",type:"image/png"}}]);
atts=[{f:{name:"b.png",type:"image/png"},url:"blob:b"}];
undoReply={ok:false,status:409,txt:"读不到终端输入框"};
LAST.status="在跑";esc();await flush();await flush();
escBtn().onclick();await flush();
return {tv:t.value,names:atts.map(function(a){return a.f.name}),note:note.textContent}})()""")
        self.assertEqual(got["tv"], "", got)
        self.assertEqual(got["names"], ["b.png"], got)  # 新附件不动、旧附件不混入

if __name__ == "__main__":
    unittest.main()
