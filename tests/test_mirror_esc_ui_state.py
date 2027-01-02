"""执行实际前端 JS；假 DOM/fetch，不访问浏览器或真实 herdr。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_ui_esc import ESC_JS
from tower_app.features.web.chat.mirror_ui_chat import EXT_JS
from tower_app.features.web.chat.mirror_ui_input import INP_JS
from tower_app.features.web.chat.mirror_ui_rewind import REW_JS
from tower_app.features.web.chat.mirror_keys import JS as KEYS_JS


DOM = r"""
var hooks=[],mounts=[],window={},P="pane",events={},bubbles=[],calls=[],saved={},polls=0;
function el(cls){var x={className:cls||"",dataset:{},style:{},children:[],textContent:"",value:"",hidden:true};
 x.classList={contains:function(k){return x.className.split(" ").includes(k)},add:function(k){if(!this.contains(k))x.className+=" "+k},remove:function(k){x.className=x.className.split(" ").filter(v=>v!==k).join(" ")}};
 x.appendChild=function(y){x.children.push(y);return y};x.remove=function(){bubbles=bubbles.filter(v=>v!==x)};
 x.querySelector=function(q){return x.children.find(v=>q===".pst"?v.className==="pst":false)||null};
 x.querySelectorAll=function(){return[]};x.setSelectionRange=function(){};x.focus=function(){document.activeElement=x};
 x.addEventListener=function(k,fn,capture){(x.ev||(x.ev={}))[k]=(x.ev[k]||[]).concat([{fn:fn,capture:!!capture}])};
 x.dispatchEvent=function(e){(x.ev&&x.ev[e.type]||[]).forEach(v=>v.fn(e))};
 Object.defineProperty(x,"innerHTML",{set:function(html){x.children=[el("in"),el("pst")];x.firstChild=x.children[0];x.lastChild=x.children[1];
 var raw=/data-raw="([^"]*)"/.exec(html),id=/data-id="([^"]*)"/.exec(html);if(raw){x.firstChild.dataset.raw=raw[1];x.firstChild.className="b me"}if(id)x.firstChild.dataset.id=id[1]}});
 x.insertAdjacentHTML=function(where,html){var box=el();box.innerHTML=html;bubbles.splice(bubbles.indexOf(x),0,box.firstChild)};
 Object.defineProperty(x,"previousElementSibling",{get:function(){return bubbles[bubbles.indexOf(x)-1]}});
 return x}
var form=el(),txt=el(),say=el(),apprEl=el(),button=el();form.dataset.tok="token";form.dataset.sendIdentity="fixture-identity";form.dataset.sendPane="pane";form.dataset.sendSid="fixture-sid";form.dataset.sendRuntime="claude";
form.querySelector=function(){return button};form.requestSubmit=function(){var e={preventDefault:function(){},stopImmediatePropagation:function(){this.stop=true}};
 (form.ev.submit||[]).slice().sort((a,b)=>b.capture-a.capture).some(function(v){v.fn(e);return e.stop})};
var document={activeElement:txt,createElement:function(){return el()},getElementById:function(){return null}};
var c={dataset:{sendIdentity:"fixture-identity",sendPane:"pane",sendSid:"fixture-sid",sendRuntime:"claude"},querySelector:function(q){if(q===".hint")return null;return null},querySelectorAll:function(q){return bubbles.filter(function(x){if(q===".pend")return x.classList.contains("pend");if(q.indexOf(":not(.pend)")>=0)return!x.classList.contains("pend")&&x.classList.contains("me");return true})},appendChild:function(x){bubbles.push(x)}};
var sessionStorage={getItem:k=>saved[k],setItem:(k,v)=>saved[k]=v,removeItem:k=>delete saved[k]};
var self={},top=self,location={search:""},atts=[],pdU=0;
function $(id){return{say:form,txt:txt,saymsg:say,appr:apprEl}[id]||null}
function matchMedia(){return{matches:false}}function down(){}function take(){return[]}function up(){return Promise.resolve([])}
function poll(){polls++}function inFire(){txt.dispatchEvent({type:"input"})}
function Event(type){this.type=type}function setTimeout(){return 0}
function deferred(){var d={};d.promise=new Promise(function(resolve){d.resolve=resolve});return d}
var send=deferred(),undo=deferred();
function fetch(url,opts){calls.push({url:url,body:JSON.parse(opts.body)});return url.endsWith("/send")?send.promise:undo.promise}
function response(ok,body){return{ok:ok,status:ok?202:409,headers:{get:()=>null},text:()=>Promise.resolve(typeof body==="string"?body:JSON.stringify(body))}}
async function flush(){for(var i=0;i<20;i++)await Promise.resolve()}
var LAST={status:""};
function esc(){window.tnEsc({preventDefault:function(){},stopImmediatePropagation:function(){}})}
function undoNow(){esUndo(esLast)}  // 单 Esc 不再撤回；撤回只剩气泡按钮 / 这个显式入口
function type(s){txt.value=s;txt.dispatchEvent({type:"input"})}
function status(){return bubbles[0].querySelector(".pst").textContent}
"""


@unittest.skipUnless(shutil.which("node"), "没有 node")
class TestEscState(unittest.TestCase):
    def run_js(self, body, chain=False):
        script = DOM + ('window=globalThis;var navigator={userAgent:""};function addEventListener(k,fn){events[k]=fn}' if chain else "")
        script += EXT_JS + (INP_JS if chain else "") + ESC_JS + (REW_JS if chain else "")
        if chain:
            script += KEYS_JS.removeprefix("<script>").removesuffix("</script>")
        script += '\nfunction receiptArrives(m){var id=/data-id="([^"]*)"/.exec(m.html)[1],raw=/data-raw="([^"]*)"/.exec(m.html)[1],real=el(\'b me\');real.dataset={id:id,raw:raw,sendKey:\'fixture-full-key\'};bubbles.push(real);\nvar eligible=scRead(scIdentity()).filter(r=>scSameText(r.text,raw));if(eligible.length!==1)return false;\nvar r=eligible[0];scFeed({send_identity:{key:scIdentity()},send_receipts:[{id:r.id,identity:r.identity,state:\'correlated\',key:\'fixture-full-key\',before:r.before,cursor:r.cursor,match:id}]});return true}\n'
        script += "\nmounts[0]();mounts[" + ("2" if chain else "1") + "]();\n"
        script += "(async function(){" + body + "})().catch(e=>{console.error(e);process.exit(1)});"
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_undo_restores_visible_draft_before_confirmation(self):
        got = self.run_js('type("旧句");form.requestSubmit();undoNow();console.log(JSON.stringify([txt.value,say.textContent,esBusy]));')
        self.assertEqual(got, ["旧句", "正在打断…", True])

    def test_pending_undo_blocks_send_without_losing_edits(self):
        got = self.run_js('type("旧句");form.requestSubmit();await flush();undoNow();type("新句");form.requestSubmit();await flush();console.log(JSON.stringify([txt.value,calls.filter(x=>x.url.endsWith("/send")).length,bubbles.length]));')
        self.assertEqual(got, ["新句", 1, 1])

    def test_undo_waits_for_accepted_send_then_preserves_edits(self):
        got = self.run_js('type("旧句");form.requestSubmit();undoNow();await flush();var before=calls.length;type("改句");send.resolve(response(true,"ok"));await flush();undo.resolve(response(true,{text:"旧句",restored:false}));await flush();console.log(JSON.stringify([before,calls.map(x=>x.url),txt.value,status(),esBusy]));')
        self.assertEqual(got, [1, ["/s/pane/send", "/s/pane/undo"], "改句", "已撤回（对话记录保留）", False])

    def test_failed_undo_does_not_mark_withdrawn_and_can_retry(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();undoNow();await flush();undo.resolve(response(false,"没清掉"));await flush();console.log(JSON.stringify([status(),esBusy,!!esLast,txt.value,say.textContent]));')
        self.assertEqual(got, ["撤回失败：没清掉", False, True, "旧句", "撤回失败：没清掉"])

    def test_failed_undo_marks_transcript_bubble_and_offers_retry(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();receiptArrives({html:\'<div data-id="uuid" data-raw="旧句"></div>\'});undoNow();await flush();undo.resolve(response(false,"没清掉"));await flush();var st=bubbles[0].querySelector(".pst");console.log(JSON.stringify([st&&st.textContent,st&&st.children.map(x=>x.textContent),say.textContent]));')
        self.assertEqual(got, ["撤回失败：没清掉", ["重试撤回"], "撤回失败：没清掉"])

    def test_failed_undo_rebinds_after_rerender_and_retry_replaces_failure(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();receiptArrives({html:\'<div data-id="uuid" data-raw="旧句"></div>\'});undoNow();await flush();undo.resolve(response(false,"没清掉"));await flush();esLabels={};var replacement=el("b me");replacement.dataset.id="uuid";bubbles=[replacement];esPaint();var st=replacement.querySelector(".pst"),failure=st&&st.textContent;undo=deferred();if(st&&st.children.length)st.children.at(-1).onclick();await flush();undo.resolve(response(true,{text:"旧句",restored:true}));await flush();console.log(JSON.stringify([failure,replacement.querySelector(".pst")&&replacement.querySelector(".pst").textContent,calls.filter(x=>x.url.endsWith("/undo")).length]));')
        self.assertEqual(got, ["撤回失败：没清掉", "已撤回", 2])

    def test_failed_undo_survives_full_reload_without_storing_message(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();receiptArrives({html:\'<div data-id="uuid" data-raw="旧句"></div>\'});undoNow();await flush();undo.resolve(response(false,"没清掉"));await flush();esLast=null;esJobs={};esLabels={};var replacement=el("b me");replacement.dataset.id="uuid";bubbles=[replacement];esPaint();console.log(JSON.stringify([replacement.querySelector(".pst")&&replacement.querySelector(".pst").textContent,saved["mirror-undo:pane"]]));')
        self.assertEqual(got, ["撤回失败：没清掉", '{"uuid":"撤回失败：没清掉"}'])

    def test_failed_undo_completed_away_is_visible_on_return(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();undoNow();await flush();P="other";mounts[1]();say.textContent="另一页状态";undo.resolve(response(false,"没清掉"));await flush();var other=say.textContent;P="pane";var current=el("b me");current.dataset={id:"new",raw:"旧句"};bubbles=[current];mounts[1]();console.log(JSON.stringify([other,current.querySelector(".pst")&&current.querySelector(".pst").textContent,saved["mirror-undo:pane"],esBusy]));')
        self.assertEqual(got, ["另一页状态", "撤回失败：没清掉", '{"new":"撤回失败：没清掉"}', False])

    def test_esc_guards_hold_through_all_wrappers(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();var event={preventDefault:function(){},stopImmediatePropagation:function(){}};for(var guard of [{isComposing:true},{keyCode:229}])window.tnEsc(Object.assign({},event,guard));document.activeElement=el();window.tnEsc(event);document.activeElement=txt;esLast.at=Date.now()-300001;window.tnEsc(event);await flush();console.log(JSON.stringify([calls.filter(x=>x.url.endsWith("/undo")).length,txt.value]));', chain=True)
        self.assertEqual(got, [0, ""])

    def test_interrupt_escape_does_not_undo_through_all_wrappers(self):
        """单 Esc 一律打断（用户定的），刚发过话也不改道去撤回：只发 stop，不发 undo。"""
        got = self.run_js('LAST.status="在跑";f.dataset.canStop="1";type("刚发的话");form.requestSubmit();send.resolve(response(true,"ok"));await flush();'
                          'esc();await flush();console.log(JSON.stringify([calls.map(x=>x.url),txt.value]));', chain=True)
        self.assertEqual(got[0], ["/s/pane/send", "/s/pane/stop"], got)
        self.assertEqual(got[1], "", got)

    def test_composing_escape_does_not_cancel_rewind(self):
        got = self.run_js('rwP=el();rwOn=true;for(var guard of [{isComposing:true},{keyCode:229}])window.tnEsc(Object.assign({preventDefault:function(){},stopImmediatePropagation:function(){}},guard));await flush();console.log(JSON.stringify([rwOn,calls.length]));', chain=True)
        self.assertEqual(got, [True, 0])

    def test_undo_still_works_through_all_wrappers(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();undoNow();await flush();console.log(JSON.stringify([txt.value,calls.map(x=>x.url)]));', chain=True)
        self.assertEqual(got, ["旧句", ["/s/pane/send", "/s/pane/undo"]])

    def test_composing_escape_breaks_double_escape_sequence(self):
        got = self.run_js('inHist=function(cb){cb([])};var values=[],e={preventDefault:function(){},stopImmediatePropagation:function(){}};for(var guard of [{isComposing:true},{keyCode:229}]){rwSt={at:0,want:false};type("保留草稿");window.tnEsc(e);window.tnEsc(Object.assign({},e,guard));window.tnEsc(e);values.push(txt.value)}console.log(JSON.stringify([values,calls.length]));', chain=True)
        self.assertEqual(got, [["保留草稿", "保留草稿"], 0])

    def test_global_composing_escape_breaks_double_escape_sequence(self):
        got = self.run_js('txt.tagName="TEXTAREA";inHist=function(cb){cb([])};var values=[],e={key:"Escape",target:txt,preventDefault:function(){},stopImmediatePropagation:function(){}};for(var guard of [{isComposing:true},{keyCode:229}]){rwSt={at:0,want:false};type("保留草稿");events.keydown(e);events.keydown(Object.assign({},e,guard));events.keydown(e);values.push(txt.value)}console.log(JSON.stringify([values,calls.length]));', chain=True)
        self.assertEqual(got, [["保留草稿", "保留草稿"], 0])

    def test_unsent_message_returns_to_composer_without_resend(self):
        # 明确没发出去（4xx/上传失败）就把原文放回输入框，不重发、不摆一键重试。
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(false,"发送失败"));await flush();console.log(JSON.stringify([txt.value,calls.length,bubbles.length,say.textContent]));')
        self.assertEqual(got[:3], ["旧句", 1, 0])
        self.assertIn("未发送", got[3])
        self.assertNotIn("可能重复", got[3])

    def test_failed_send_never_sends_undo(self):
        got = self.run_js('type("旧句");form.requestSubmit();undoNow();send.resolve(response(false,"发送失败"));await flush();console.log(JSON.stringify([calls.map(x=>x.url),txt.value,esBusy]));')
        self.assertEqual(got, [["/s/pane/send"], "旧句", False])

    def test_late_reply_does_not_edit_other_pane(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();undoNow();await flush();P="other";mounts[1]();type("另一页");say.textContent="另一页状态";undo.resolve(response(true,{text:"旧句",restored:true}));await flush();console.log(JSON.stringify([txt.value,say.textContent,esBusy,polls]));')
        self.assertEqual(got, ["另一页", "另一页状态", False, 0])

    def test_withdrawn_identity_survives_feed_replacement(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();undoNow();await flush();undo.resolve(response(true,{text:"旧句",restored:true}));await flush();var old=bubbles[0],real=el("b me");real.dataset.id="uuid";real.dataset.raw="旧句";bubbles=[real];esMove(old,real);esPaint();var replacement=el("b me");replacement.dataset.id="uuid";bubbles=[replacement];esPaint();console.log(JSON.stringify([replacement.querySelector(".pst").textContent,esLast]));')
        self.assertEqual(got, ["已撤回", None])

    def test_swap_then_reload_preserves_withdrawn_id_without_storing_text(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();receiptArrives({html:\'<div data-id="uuid" data-raw="旧句"></div>\'});undoNow();await flush();undo.resolve(response(true,{text:"旧句",restored:true}));await flush();var replacement=el("b me");replacement.dataset.id="uuid";bubbles=[replacement];esLabels={};esPaint();console.log(JSON.stringify([replacement.querySelector(".pst").textContent,JSON.stringify(saved["mirror-undo:pane"]).includes("旧句")]));')
        self.assertEqual(got, ["已撤回", False])

    def test_identical_messages_do_not_claim_canonical_ids(self):
        got = self.run_js('type("相同");form.requestSubmit();type("相同");form.requestSubmit();send.resolve(response(true,"ok"));await flush();receiptArrives({html:\'<div data-id="first" data-raw="相同"></div>\'});receiptArrives({html:\'<div data-id="second" data-raw="相同"></div>\'});console.log(JSON.stringify([bubbles.filter(b=>b.classList.contains("pend")).length,bubbles.filter(b=>b.dataset.id).every(b=>!b._es),scRead(scIdentity()).every(r=>r.ambiguous)]));')
        self.assertEqual(got, [2, True, True])

    def test_pending_undo_disables_submit_and_blocks_retry_entry(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();undoNow();await flush();var before=calls.length;post(bubbles[0],"旧句",[]);await flush();console.log(JSON.stringify([button.disabled,calls.length===before,txt.value]));')
        self.assertEqual(got, [True, True, "旧句"])

    def test_dedupe_cannot_claim_another_identical_send(self):
        got = self.run_js('type("相同");form.requestSubmit();var first=bubbles[0];type("相同");form.requestSubmit();var second=bubbles[1],real=el("b me");real.dataset.id="first";real.dataset.raw="相同";bubbles.push(real);dedupe(first,[]);dedupe(second,[]);console.log(JSON.stringify([bubbles.length,esLast.b===second,real._es!==esLast]));')
        self.assertEqual(got, [3, True, True])

    def test_attachment_send_clears_previous_undo_target(self):
        got = self.run_js('type("旧句");form.requestSubmit();esTrack(el("b me"),"附件",[{}]);console.log(JSON.stringify(esLast));')
        self.assertIsNone(got)

    def test_manual_restore_of_failed_send_keeps_newer_draft(self):
        got = self.run_js('type("先前失败句");form.requestSubmit();type("后来新草稿");send.resolve(response(false,"失败"));await flush();var st=bubbles[0]&&bubbles[0].querySelector(".pst"),action=st&&st.children.at(-1).children.find(x=>x.textContent==="恢复草稿");action.onclick();await flush();console.log(JSON.stringify([txt.value,calls.length,say.textContent.includes("未覆盖")]));')
        # 输入框已被新草稿占用：一个字都不覆盖，原文留在卡片里等人手动恢复。
        self.assertEqual(got, ["后来新草稿", 1, True])

    def test_retry_preserves_transferred_bubble_identity(self):
        got = self.run_js('type("重试句");form.requestSubmit();var source=bubbles[0],record=esLast;receiptArrives({html:\'<div data-id="uuid" data-raw="重试句"></div>\'});send.resolve(response(false,"网络失败"));await flush();var oldPromise=record.sent;send=deferred();post(source,"重试句",[]);console.log(JSON.stringify([esLast===record,esLast.id,esLast.b===bubbles[0],esLast.sent!==oldPromise]));')
        self.assertEqual(got, [True, "uuid", True, True])

    def test_pane_remount_rebinds_pending_undo_excluding_older_same_text(self):
        got = self.run_js('var old=el("b me");old.dataset={id:"old",raw:"旧句"};bubbles=[old];type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();undoNow();await flush();P="other";mounts[1]();P="pane";var current=el("b me");current.dataset={id:"new",raw:"旧句"};bubbles=[old,current];mounts[1]();undo.resolve(response(true,{text:"旧句",restored:true}));await flush();console.log(JSON.stringify([old.querySelector(".pst"),current.querySelector(".pst")&&current.querySelector(".pst").textContent,saved["mirror-undo:pane"]]));')
        self.assertEqual(got, [None, "已撤回", '{"new":"已撤回"}'])

    def test_pane_remount_does_not_guess_ambiguous_bubble(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();undoNow();await flush();P="other";mounts[1]();P="pane";bubbles=[el("b me"),el("b me")];bubbles.forEach((b,i)=>b.dataset={id:"new"+i,raw:"旧句"});mounts[1]();undo.resolve(response(true,{text:"旧句",restored:true}));await flush();console.log(JSON.stringify(bubbles.map(b=>b.querySelector(".pst"))));')
        self.assertEqual(got, [None, None])

    def test_undo_completed_away_rebinds_when_returning(self):
        got = self.run_js('type("旧句");form.requestSubmit();send.resolve(response(true,"ok"));await flush();undoNow();await flush();P="other";mounts[1]();undo.resolve(response(true,{text:"旧句",restored:true}));await flush();P="pane";var current=el("b me");current.dataset={id:"new",raw:"旧句"};bubbles=[current];mounts[1]();console.log(JSON.stringify([current.querySelector(".pst")&&current.querySelector(".pst").textContent,esBusy]));')
        self.assertEqual(got, ["已撤回", False])


if __name__ == "__main__":
    unittest.main()
