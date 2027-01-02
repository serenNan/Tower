"""执行真实附件脚本，覆盖拖入文件失效后的恢复；不访问真实文件或网络。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.chat.mirror_ui_attach import ATT_JS
from tower_app.features.web.chat.mirror_ui_a import JS as DROP_JS
from tower_app.features.web.chat.mirror_ui_chat import EXT_JS
from tests.test_mirror_esc_ui_state import DOM


SETUP = r"""
var fs=require('node:buffer');globalThis.File=fs.File;
var events={},mounts=[],hooks=[],f=null,window={},uploads=[],P='pane';
function ready(){}
function el(){return {children:[],appendChild(x){this.children.push(x)},setAttribute(){},
 set innerHTML(x){this.firstChild={};this.lastChild={}},textContent:''}}
var box=el(),document={createElement:el,addEventListener(k,fn){events[k]=fn}},URL={createObjectURL(){return'blob:x'},revokeObjectURL(){}};
function $(id){return id==='atts'?box:id==='say'?{dataset:{}}:null}
function fetch(url,opts){uploads.push(opts.body);return Promise.resolve({ok:true,text:()=>Promise.resolve('{"path":"/owned/f.pdf"}')})}
function source(name='f.pdf'){return new File(['abc'],name,{type:'application/pdf',lastModified:42})}
function broken(){var x=source();x.arrayBuffer=()=>Promise.reject(new DOMException('private detail','NotReadableError'));return x}
function reader(ok){globalThis.FileReader=class{readAsArrayBuffer(x){queueMicrotask(()=>{if(ok){this.result=new TextEncoder().encode('abc').buffer;this.onload()}else{this.error=new DOMException('reader failed','NotReadableError');this.onerror()}})}}}
async function flush(){for(var i=0;i<40;i++)await Promise.resolve()}
function status(){return box.children.at(-1).children[1].lastChild.textContent}
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestAttachments(unittest.TestCase):
    def run_js(self, body, drop=False):
        script = SETUP + ATT_JS + (DROP_JS if drop else "")
        script += "\n(async()=>{" + body + "})().catch(e=>{console.error(e);process.exit(1)});"
        result = subprocess.run(["node", "--unhandled-rejections=strict", "-e", script],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_drafts_keep_files_separate_and_do_not_revive_removed_or_sent_files(self):
        got = self.run_js("""let identity='first';globalThis.dk=()=>P+':'+identity;
function visit(pane){P=pane;mounts.forEach(fn=>fn());return atts.map(item=>item.f.name)}
visit('a');addFiles([source(),new File(['abc'],'pic.png',{type:'image/png'})]);
let away=visit('b');addFiles([source('other.pdf')]);await flush();
let different=visit('c');let restored=visit('a');
let preview=atts[1].url,bytes=await atts[0].f.text();box.children.at(-1).children[2].onclick();
let other=visit('b');take();let remaining=visit('a');take();let empty=visit('b').concat(visit('a'));
console.log(JSON.stringify([away,different,restored,preview,bytes,other,remaining,empty,uploads.length]));""")
        self.assertEqual(got, [[], [], ['f.pdf', 'pic.png'], 'blob:x', 'abc', ['other.pdf'], ['pic.png'], [], 0])

    def test_rebound_pane_releases_old_preview_and_reload_guard(self):
        got = self.run_js("""let identity='old',released=[];globalThis.dk=()=>P+':'+identity;
URL.revokeObjectURL=url=>released.push(url);mounts[0]();
addFiles([new File(['abc'],'pic.png',{type:'image/png'})]);await flush();
P='other';mounts[0]();let held=document.hasParkedAttachments;
P='pane';identity='new';mounts[0]();
console.log(JSON.stringify([held,atts.length,released,document.hasParkedAttachments]));""")
        self.assertEqual(got, [True, 0, ['blob:x'], False])

    def test_success_snapshots_bytes_and_metadata_before_send(self):
        got = self.run_js("""var x=source(),n=0,orig=x.arrayBuffer.bind(x);x.arrayBuffer=()=>{n++;return orig()};
addFiles([x]);await flush();var a=atts[0];await up(atts,{},P,'tok');await up(atts,{},P,'tok');
console.log(JSON.stringify([a.f!==x,await uploads[0].text(),a.f.name,a.f.type,a.f.lastModified,n,uploads.length]));""")
        self.assertEqual(got, [True, "abc", "f.pdf", "application/pdf", 42, 1, 1])

    def test_image_upload_keeps_original_name_type_and_bytes(self):
        got = self.run_js("""var x=new File([new Uint8Array([0,128,255])],'原件.png',{type:'image/png'});
addFiles([x]);await flush();await up(atts,{},P,'tok');
console.log(JSON.stringify([uploads[0].name,uploads[0].type,Array.from(new Uint8Array(await uploads[0].arrayBuffer()))]));""")
        self.assertEqual(got, ["原件.png", "image/png", [0, 128, 255]])

    def test_filereader_recovers_arraybuffer_failure(self):
        got = self.run_js("""reader(true);addFiles([broken()]);await flush();await up(atts,{},P,'tok');
console.log(JSON.stringify([await uploads[0].text(),!!atts[0].bad,status()]));""")
        self.assertEqual(got[:2], ["abc", False])
        self.assertNotIn("失败", got[2])

    def test_drop_captures_entry_synchronously_and_refreshes_stale_file(self):
        got = self.run_js("""reader(false);var live=true,gets=0,entryReads=0,x=broken();
var item={kind:'file',getAsFile:()=>x,webkitGetAsEntry(){if(!live)throw Error('late');gets++;return{isFile:true,file(ok){entryReads++;ok(source())}}}};
events.drop({preventDefault(){},dataTransfer:{types:['Files'],files:[x],items:[item]}});live=false;
await flush();await up(atts,{},P,'tok');
console.log(JSON.stringify([gets,entryReads,await uploads[0].text(),uploads.length]));""", drop=True)
        self.assertEqual(got, [1, 1, "abc", 1])

    def test_drop_without_entry_api_keeps_all_files(self):
        got = self.run_js("""var xs=[source('a.pdf'),source('b.pdf')];
events.drop({preventDefault(){},dataTransfer:{types:['Files'],files:xs,items:[]}});
await flush();console.log(JSON.stringify(atts.map(a=>a.f.name)));""", drop=True)
        self.assertEqual(got, ["a.pdf", "b.pdf"])

    def test_failure_is_visible_before_send_and_retains_diagnostic(self):
        got = self.run_js("""reader(false);addFiles([broken()]);await flush();
console.log(JSON.stringify([status(),atts[0].readError&&atts[0].readError.name,uploads.length]));""")
        self.assertIn("读取失败", got[0])
        self.assertEqual(got[1:], ["NotReadableError", 0])

    def test_fallback_error_keeps_original_error_without_exposing_message(self):
        got = self.run_js("""reader(false);var x=broken();x.arrayBuffer=()=>Promise.reject(new DOMException('original private detail','SecurityError'));
addFiles([x]);await flush();console.log(JSON.stringify(atts[0].readError));""")
        self.assertEqual(got["causes"][0]["name"], "SecurityError")
        self.assertEqual(got["causes"][0]["stage"], "arrayBuffer")

    def test_retry_really_rereads_failed_attachment(self):
        got = self.run_js("""reader(false);var x=broken(),n=0,good=false;
x.arrayBuffer=()=>{n++;return good?Promise.resolve(new TextEncoder().encode('abc').buffer):Promise.reject(new DOMException('busy','NotReadableError'))};
addFiles([x]);await flush();good=true;await up(atts,{},P,'tok');
console.log(JSON.stringify([n,uploads.length,await uploads[0].text(),!!atts[0].bad]));""")
        self.assertEqual(got, [2, 1, "abc", False])

    def test_concurrent_retries_wait_for_read_and_upload_once(self):
        got = self.run_js("""var x=broken(),good=false,resolve;x.arrayBuffer=()=>good?new Promise(ok=>resolve=ok):Promise.reject(new DOMException('busy','NotReadableError'));
addFiles([x]);await flush();good=true;var one=up(atts,{},P,'tok'),two=up(atts,{},P,'tok');await flush();var before=uploads.length;
resolve(new TextEncoder().encode('abc').buffer);var paths=await Promise.all([one,two]);
console.log(JSON.stringify([before,uploads.length,paths]));""")
        self.assertEqual(got, [0, 1, [["/owned/f.pdf"], ["/owned/f.pdf"]]])

    def test_reselection_during_upload_does_not_reuse_old_path(self):
        got = self.run_js("""var finishes=[];fetch=()=>new Promise(ok=>finishes.push(ok));addFiles([source('old.pdf')]);await flush();
var a=atts[0],upload=up(atts,{},P,'tok').catch(e=>e.message);await flush();var s=el();fixAtt(s,a,atts,()=>{});
var input=s.children[0].children[2];input.files=[source('new.pdf')];input.onchange();await flush();
var current=up(atts,{},P,'tok');await flush();finishes[0]({ok:true,text:()=>Promise.resolve('{"path":"/owned/old.pdf"}')});await upload;
var before=[a.path||'',!!a.uploading];finishes[1]({ok:true,text:()=>Promise.resolve('{"path":"/owned/new.pdf"}')});await current;
console.log(JSON.stringify([a.f.name,before,a.path,a.uploading==null]));""")
        self.assertEqual(got, ["new.pdf", ["", True], "/owned/new.pdf", True])

    def test_inflight_upload_is_not_shared_across_pane_or_token(self):
        got = self.run_js("""var out=[];for(var scope of [['other','tok'],[P,'other-token']]){
atts=[];addFiles([source()]);await flush();var one=up(atts,{},P,'tok');
var rejected=await up(atts,{},scope[0],scope[1]).then(()=>false,e=>e.att===atts[0]);await one;out.push(rejected)}
console.log(JSON.stringify([out,uploads.length]));""")
        self.assertEqual(got, [[True, True], 2])

    def test_reselection_while_old_read_pending_uploads_new_file_once(self):
        got = self.run_js("""var resolve,x=source('old.pdf');x.arrayBuffer=()=>new Promise(ok=>resolve=ok);addFiles([x]);
var a=atts[0],old=up(atts,{},P,'tok').catch(e=>e.message),s=el();fixAtt(s,a,atts,()=>{});
var input=s.children[0].children[2];input.files=[source('new.pdf')];input.onchange();var current=up(atts,{},P,'tok');
await flush();resolve(new TextEncoder().encode('OLD').buffer);await Promise.all([old,current]);
console.log(JSON.stringify([uploads.length,await uploads[0].text(),a.f.name]));""")
        self.assertEqual(got, [1, "abc", "new.pdf"])

    def test_permanent_failure_is_bounded_and_never_uploads(self):
        got = self.run_js("""reader(false);var x=broken(),n=0;x.arrayBuffer=()=>{n++;return Promise.reject(new DOMException('private path','NotReadableError'))};
addFiles([x]);await flush();var err;try{await up(atts,{},P,'tok')}catch(e){err=e}
console.log(JSON.stringify([n,uploads.length,err.message,err.att===atts[0]]));""")
        self.assertEqual(got[:2], [2, 0])
        self.assertIn("读取失败", got[2])
        self.assertIn("NotReadableError", got[2])
        self.assertNotIn("private path", got[2])
        self.assertTrue(got[3])

    def test_reading_status_and_reselection_ignore_old_completion(self):
        got = self.run_js("""var resolve,x=source('old.pdf');x.arrayBuffer=()=>new Promise(ok=>resolve=ok);
addFiles([x]);var before=status(),a=atts[0],s=el();fixAtt(s,a,atts,()=>{});
var input=s.children[0].children[2];input.files=[source('new.pdf')];input.onchange();await flush();
resolve(new TextEncoder().encode('OLD').buffer);await flush();
console.log(JSON.stringify([before,a.f.name,await a.f.text()]));""")
        self.assertIn("读取中", got[0])
        self.assertEqual(got[1:], ["new.pdf", "abc"])

    def test_old_rejection_cannot_mark_reselected_file_failed(self):
        got = self.run_js("""var reject,x=source('old.pdf');x.arrayBuffer=()=>new Promise((ok,no)=>reject=no);
addFiles([x]);var a=atts[0],s=el();fixAtt(s,a,atts,()=>{});var input=s.children[0].children[2];
input.files=[source('new.pdf')];input.onchange();await flush();reject(new DOMException('old failure','NotReadableError'));await flush();
console.log(JSON.stringify([a.f.name,!!a.bad,a.readError]));""")
        self.assertEqual(got, ["new.pdf", False, None])

    def test_large_file_does_not_enter_memory_reader(self):
        got = self.run_js("""var x=source();Object.defineProperty(x,'size',{value:BIGF+1});
x.arrayBuffer=()=>{throw Error('must not copy')};addFiles([x]);await flush();
await up(atts,{},P,'tok');console.log(JSON.stringify([atts[0].f===x,uploads[0]===x]));""")
        self.assertEqual(got, [True, True])

    def test_exact_threshold_and_reselected_large_file_respect_limit(self):
        got = self.run_js("""var x=source(),reads=0;Object.defineProperty(x,'size',{value:BIGF});x.arrayBuffer=()=>{reads++;return Promise.reject(Error('no allocation'))};addFiles([x]);await flush();
var a=atts[0],s=el();fixAtt(s,a,atts,()=>{});var input=s.children[0].children[2],large=source('large.pdf');
Object.defineProperty(large,'size',{value:BIGF+1});large.arrayBuffer=()=>{throw Error('must not copy')};
input.files=[large];input.onchange();await flush();console.log(JSON.stringify([reads,a.f===large,!!a.bad]));""")
        self.assertEqual(got, [1, True, False])

    def test_incomplete_read_does_not_upload_truncated_content(self):
        got = self.run_js("""var x=source();x.arrayBuffer=()=>Promise.resolve(new ArrayBuffer(0));
addFiles([x]);await flush();try{await up(atts,{},P,'tok')}catch(e){}
console.log(JSON.stringify([!!atts[0].bad,uploads.length]));""")
        self.assertEqual(got, [True, 0])


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestAttachmentSend(unittest.TestCase):
    def test_real_read_failure_preserves_both_channel_drafts(self):
        for codex in ("0", "1"):
            with self.subTest(codex=codex):
                setup = DOM + """\nvar esBusy=false;function esTrack(){};function esMove(){};
var originalEl=el;el=function(cls){var x=originalEl(cls);x.insertBefore=function(a,b){x.children.splice(x.children.indexOf(b),0,a)};return x};"""
                script = setup + EXT_JS + ATT_JS + "\nmounts[0]();\n"
                script += """(async()=>{form.dataset.codex=CODEX;form.dataset.canAttach='1';
var file={name:'bad.pdf',size:3,type:'application/pdf',arrayBuffer:()=>Promise.reject(new DOMException('no access','NotReadableError'))};
addFiles([file]);await flush();type('保留原文');form.requestSubmit();await flush();
console.log(JSON.stringify([txt.value,bubbles.length,calls.length,atts.map(x=>x.f.name)]));
})().catch(e=>{console.error(e);process.exit(1)});""".replace("CODEX", json.dumps(codex))
                result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                got = json.loads(result.stdout)
                self.assertEqual(got[2], 0)
                self.assertEqual(got, ["保留原文", 0, 0, ["bad.pdf"]])
