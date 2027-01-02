"""执行真实附件/发送 JS，验证原生授权恢复不会自动发消息。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_ui_attach import SETUP, DOM, ATT_JS, EXT_JS


NATIVE = r"""
globalThis.File=require('node:buffer').File;
var requests=[],inputs=[],uploads=[],sends=[],uuidN=0,winEvents={};
window.crypto={randomUUID:()=> '00000000-0000-4000-8000-'+String(++uuidN).padStart(12,'0')};
window.webkit={messageHandlers:{towerFileAccess:{postMessage:x=>requests.push(x)}}};
window.addEventListener=(k,fn)=>winEvents[k]=fn;
function setTimeout(){return 0}function clearTimeout(){}
window.setTimeout=setTimeout;window.clearTimeout=clearTimeout;
var originalNode=el;el=function(cls){var x=originalNode(cls);x.dataset=x.dataset||{};
 x.style=x.style||{};x.ev=x.ev||{};x.isConnected=false;x.setAttribute=function(k,v){x[k]=v};
 x.addEventListener=function(k,fn){(x.ev[k]||(x.ev[k]=[])).push(fn)};
 x.dispatchEvent=function(e){(x.ev[e.type]||[]).forEach(fn=>fn(e))};
 x.click=function(){var e={target:x,defaultPrevented:false,stopped:false,
 preventDefault(){this.defaultPrevented=true},stopImmediatePropagation(){this.stopped=true}};
 x.lastClick=e;if(events.click)events.click(e);if(!e.defaultPrevented)x.clicks=(x.clicks||0)+1;return e};var removeNode=x.remove;
 x.remove=function(){x.isConnected=false;if(removeNode)removeNode.call(x)};
 x.insertBefore=function(a,b){x.children.splice(x.children.indexOf(b),0,a)};return x};
document.createElement=function(tag){var x=el();x.tagName=tag.toUpperCase();if(tag==='input')inputs.push(x);return x};
document.body={appendChild(x){x.isConnected=true;return x},contains(x){return x.isConnected}};
document.contains=x=>!!x.isConnected;
document.addEventListener=document.addEventListener||((k,fn)=>events[k]=fn);
var fileBox=typeof box==='undefined'?el():box,plus=el(),fil=el(),extraText=el(),extraNote=el();
var oldDollar=$;$=id=>({atts:fileBox,plus:plus,fil:fil}[id]||oldDollar(id));
if(typeof txt==='undefined'){
 var t=extraText,note=extraNote;f={dataset:{tok:'token',codex:'0',canAttach:'1'}};
 var fallbackDollar=$;$=id=>id==='say'?f:id==='txt'?t:id==='saymsg'?note:fallbackDollar(id);
}
var esBusy=false;function esTrack(){}function esMove(){}
var URL={createObjectURL:()=> 'blob:test',revokeObjectURL(){}};
function makeFile(name='bad.pdf',bad=false){var x=new File(['abc'],name,{type:'application/pdf',lastModified:42});
 if(bad)x.arrayBuffer=()=>Promise.reject(new DOMException('denied','NotReadableError'));return x}
function drop(xs){dropped({files:xs,items:[]})}
function selectRecovered(x){var i=inputs.at(-1),e={type:'change',target:i};i.files=x?[x]:[];if(i.onchange)i.onchange(e);i.dispatchEvent(e)}
function reply(body){return{ok:true,headers:{get:()=>null},text:()=>Promise.resolve(body)}}
fetch=function(url,opts){if(url.endsWith('/upload')){uploads.push(opts.body);return Promise.resolve(reply('{"path":"/owned/f.pdf"}'))}
 if(url.endsWith('/send')){sends.push(JSON.parse(opts.body));return Promise.resolve(reply('ok'))}throw Error('unexpected request '+url)};
flush=async function(){for(var n=0;n<80;n++)await Promise.resolve()};
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestDropAccess(unittest.TestCase):
    def run_js(self, body, compose=False):
        script = (DOM if compose else SETUP) + NATIVE
        script += (EXT_JS if compose else "") + ATT_JS
        script += "\nmounts.forEach(fn=>fn());"
        if compose:
            script += "form.dataset.canAttach='1';form.dataset.canSend='1';"
        script += "\n(async()=>{" + body
        script += "})().catch(e=>{console.error(e);process.exit(1)});"
        result = subprocess.run(["node", "--unhandled-rejections=strict", "-e", script],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_unreadable_drop_requests_native_once(self):
        got = self.run_js("""drop([makeFile('bad.pdf',true)]);await flush();
await readAtt(atts[0]);await flush();console.log(JSON.stringify([requests.length,requests[0],uploads.length]));""")
        self.assertEqual(got[0], 1)
        self.assertEqual({k: got[1][k] for k in ("op", "index", "name", "count")},
                         dict(op="recover", index=0, name="bad.pdf", count=1))
        self.assertRegex(got[1]["id"], r"^[0-9a-f-]{36}$")
        self.assertEqual(got[2], 0)

    def test_host_opens_only_matching_id_and_only_once(self):
        got = self.run_js("""drop([makeFile('bad.pdf',true)]);await flush();var id=requests[0].id;
var wrong=window.towerDropAccessOpen('wrong'),first=window.towerDropAccessOpen(id),again=window.towerDropAccessOpen(id);
console.log(JSON.stringify([wrong,first,again,inputs.filter(x=>x.clicks).length]));""")
        self.assertEqual(got, [False, True, False, 1])

    def test_selection_replaces_only_file_and_does_not_send(self):
        got = self.run_js("""t.value='keep text';drop([makeFile('bad.pdf',true),makeFile('other.pdf')]);await flush();
var a=atts[0];window.towerDropAccessOpen(requests[0].id);selectRecovered(makeFile('chosen.pdf'));await flush();
console.log(JSON.stringify([t.value,atts.map(x=>x.f.name),await a.f.text(),!!a.accessPending,uploads.length,sends.length]));""")
        self.assertEqual(got, ["keep text", ["chosen.pdf", "other.pdf"], "abc", False, 0, 0])

    def test_success_non_drop_and_chrome_do_not_request_native(self):
        for body in (
            "drop([makeFile('ok.pdf')]);",
            "addFiles([makeFile('bad.pdf',true)]);",
            "delete window.webkit;drop([makeFile('bad.pdf',true)]);",
        ):
            with self.subTest(body=body):
                got = self.run_js(body + "await flush();console.log(JSON.stringify([requests.length,uploads.length,sends.length]));")
                self.assertEqual(got, [0, 0, 0])

    def test_cancel_clears_pending_without_reopening(self):
        for cancel in ("window.towerDropAccessCancel(id);",
                       "var i=inputs.at(-1);if(i.oncancel)i.oncancel();else i.dispatchEvent({type:'cancel'});"):
            with self.subTest(cancel=cancel):
                got = self.run_js("""drop([makeFile('bad.pdf',true)]);await flush();var a=atts[0],id=requests[0].id;
window.towerDropAccessOpen(id);""" + cancel + """await readAtt(a);await flush();
console.log(JSON.stringify([!!a.accessPending,!!a.bad,requests.length,window.towerDropAccessOpen(id),uploads.length,sends.length]));""")
                self.assertEqual(got, [False, True, 1, False, 0, 0])

    def test_unreadable_selected_file_does_not_loop(self):
        got = self.run_js("""drop([makeFile('bad.pdf',true)]);await flush();window.towerDropAccessOpen(requests[0].id);
selectRecovered(makeFile('still-bad.pdf',true));await flush();
console.log(JSON.stringify([requests.length,!!atts[0].bad,!!atts[0].accessPending,uploads.length,sends.length]));""")
        self.assertEqual(got, [1, True, False, 0, 0])

    def test_multiple_unreadable_files_request_only_one_panel(self):
        got = self.run_js("""drop([makeFile('one.pdf',true),makeFile('two.pdf',true),makeFile('three.pdf',true)]);await flush();
console.log(JSON.stringify([requests.length,requests[0].count,atts.map(x=>x.f.name)]));""")
        self.assertEqual(got, [1, 3, ["one.pdf", "two.pdf", "three.pdf"]])

    def test_removed_or_navigated_attachment_rejects_old_callback(self):
        for action in ("fileBox.children.at(-1).children.find(x=>(x['aria-label']||'').startsWith('移除 ')).onclick();",
                       "P='other';mounts.forEach(fn=>fn());"):
            with self.subTest(action=action):
                got = self.run_js("""drop([makeFile('bad.pdf',true)]);await flush();var id=requests[0].id;
""" + action + "console.log(JSON.stringify([window.towerDropAccessOpen(id),inputs.filter(x=>x.clicks).length]));")
                self.assertEqual(got, [False, 0])

    def test_failure_during_send_then_selection_requires_new_send_both_channels(self):
        for mode in ("0", "1"):
            with self.subTest(mode=mode):
                got = self.run_js("form.dataset.codex=" + json.dumps(mode) + ";" + """
var reject,x=makeFile();x.arrayBuffer=()=>new Promise((ok,no)=>reject=no);
drop([x,makeFile('other.pdf')]);type('preserve body');form.requestSubmit();await flush();
reject(new DOMException('denied','NotReadableError'));await flush();
window.towerDropAccessOpen(requests[0].id);selectRecovered(makeFile('chosen.pdf'));await flush();
console.log(JSON.stringify([txt.value,atts.map(x=>x.f.name),uploads.length,sends.length,cxUnknown(P)]));""", compose=True)
                self.assertEqual(got, ["preserve body", ["chosen.pdf", "other.pdf"], 0, 0, False])

    def test_failure_during_send_then_cancel_never_sends_both_channels(self):
        for mode in ("0", "1"):
            with self.subTest(mode=mode):
                got = self.run_js("form.dataset.codex=" + json.dumps(mode) + ";" + """
var reject,x=makeFile();x.arrayBuffer=()=>new Promise((ok,no)=>reject=no);
drop([x]);type('preserve body');form.requestSubmit();await flush();
reject(new DOMException('denied','NotReadableError'));await flush();
window.towerDropAccessCancel(requests[0].id);await flush();
console.log(JSON.stringify([txt.value,atts.map(x=>x.f.name),uploads.length,sends.length,cxUnknown(P)]));""", compose=True)
                self.assertEqual(got, ["preserve body", ["bad.pdf"], 0, 0, False])

    def test_explicit_send_after_selection_works_both_channels(self):
        for mode in ("0", "1"):
            with self.subTest(mode=mode):
                got = self.run_js("form.dataset.codex=" + json.dumps(mode) + ";" + """
drop([makeFile('bad.pdf',true)]);await flush();window.towerDropAccessOpen(requests[0].id);
selectRecovered(makeFile('chosen.pdf'));await flush();var before=[uploads.length,sends.length];
type('confirmed send');form.requestSubmit();await flush();
console.log(JSON.stringify([before,uploads.length,sends.length,sends[0].text]));""", compose=True)
                self.assertEqual(got[:3], [[0, 0], 1, 1])
                self.assertTrue(got[3].startswith("confirmed send"))

    def test_recovery_does_not_overwrite_new_draft_or_new_attachment(self):
        for mode in ("0", "1"):
            with self.subTest(mode=mode):
                got = self.run_js("form.dataset.codex=" + json.dumps(mode) + ";" + """
var reject,x=makeFile();x.arrayBuffer=()=>new Promise((ok,no)=>reject=no);
drop([x]);type('old body');form.requestSubmit();type('new body');addFiles([makeFile('new.pdf')]);
reject(new DOMException('denied','NotReadableError'));await flush();
window.towerDropAccessOpen(requests[0].id);selectRecovered(makeFile('chosen.pdf'));await flush();
console.log(JSON.stringify([txt.value,atts.map(x=>x.f.name),bubbles[0].firstChild.textContent,sends.length]));""", compose=True)
                self.assertEqual(got, ["new body", ["new.pdf"], "old body", 0])

    def test_second_attachment_recovery_stops_after_first_inflight_upload(self):
        got = self.run_js("""var reject,x=makeFile('second.pdf');x.arrayBuffer=()=>new Promise((ok,no)=>reject=no);
var regularFetch=fetch,firstUpload=deferred();fetch=function(url,opts){
if(url.endsWith('/upload')&&!uploads.length){uploads.push(opts.body);return firstUpload.promise}return regularFetch(url,opts)};
drop([makeFile('first.pdf'),x]);type('two files');form.requestSubmit();await flush();
reject(new DOMException('denied','NotReadableError'));await flush();window.towerDropAccessOpen(requests[0].id);
selectRecovered(makeFile('chosen.pdf'));await flush();firstUpload.resolve(reply('{"path":"/owned/first.pdf"}'));await flush();
console.log(JSON.stringify([uploads.length,sends.length,txt.value,atts.map(x=>x.f.name)]));""", compose=True)
        self.assertEqual(got, [1, 0, "two files", ["first.pdf", "chosen.pdf"]])

    def test_cached_upload_result_cannot_bypass_post_send_fence(self):
        got = self.run_js("""var reject,x=makeFile();x.arrayBuffer=()=>new Promise((ok,no)=>reject=no);
var cached=deferred();up=()=>cached.promise;drop([x]);type('cached file');form.requestSubmit();
reject(new DOMException('denied','NotReadableError'));await flush();window.towerDropAccessOpen(requests[0].id);
selectRecovered(makeFile('chosen.pdf'));await flush();cached.resolve(['/owned/already-uploaded.pdf']);await flush();
console.log(JSON.stringify([sends.length,txt.value,atts.map(x=>x.f.name)]));""", compose=True)
        self.assertEqual(got, [0, "cached file", ["chosen.pdf"]])

    def test_chrome_restored_attachment_reselection_requires_explicit_send(self):
        got = self.run_js("""delete window.webkit;form.dataset.codex='0';
drop([makeFile('bad.pdf',true),makeFile('other.pdf')]);type('keep body');form.requestSubmit();await flush();
var restored=[txt.value,atts.map(x=>x.f.name),bubbles.length,uploads.length,sends.length];
var pick=fileBox.children.find(x=>x.children.some(y=>y.textContent==='重新选'));
pick.children.find(x=>x.textContent==='重新选').onclick();selectRecovered(makeFile('chosen.pdf'));await flush();
var selected=[uploads.length,sends.length,txt.value,atts.map(x=>x.f.name),bubbles.length];
form.requestSubmit();await flush();console.log(JSON.stringify([restored,selected,uploads.length,sends.length]));""", compose=True)
        self.assertEqual(got, [["keep body", ["bad.pdf", "other.pdf"], 0, 0, 0],
                               [0, 0, "keep body", ["chosen.pdf", "other.pdf"], 0], 2, 1])

    def test_recovery_lock_precedes_bridge_call_and_blocks_other_file_inputs(self):
        got = self.run_js("""var ordinary=document.createElement('input');ordinary.type='file';
window.webkit.messageHandlers.towerFileAccess.postMessage=function(x){requests.push(x);if(x.op==='recover')ordinary.click()};
drop([makeFile('bad.pdf',true)]);await flush();var before=[ordinary.clicks||0,ordinary.lastClick.defaultPrevented,
ordinary.lastClick.stopped,dropAccessOrdinary===null];
window.towerDropAccessOpen(requests[0].id);var owner=inputs.at(-1);
console.log(JSON.stringify([before,owner.clicks,dropAccessOrdinary===null]));""")
        self.assertEqual(got, [[0, True, True, True], 1, True])

    def test_ordinary_picker_waits_for_both_dom_and_native_ack(self):
        for first in ("dom", "native"):
            for event in ("change", "cancel"):
                with self.subTest(first=first, event=event):
                    done = "ordinary.dispatchEvent({type:" + json.dumps(event) + "});"
                    ack = "window.towerDropAccessPickerDone();"
                    first_action, last_action = (done, ack) if first == "dom" else (ack, done)
                    got = self.run_js("""var ordinary=document.createElement('input');ordinary.type='file';ordinary.click();
drop([makeFile('bad.pdf',true)]);await flush();var before=requests.length;
var manual=fileBox.children.at(-1).children.find(x=>x.textContent==='重新选');
""" + first_action + """manual.onclick();var half=inputs.filter(x=>x!==ordinary&&x.clicks).length;
""" + last_action + """manual.onclick();
console.log(JSON.stringify([before,half,inputs.filter(x=>x!==ordinary&&x.clicks).length,requests.length]));""")
                    self.assertEqual(got, [0, 0, 1, 0])
