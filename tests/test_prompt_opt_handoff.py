"""已点发送、还在润色时页面整个被换掉（点桌面通知、刷新、关窗）：这条仍要发出去，没发成要还回原会话草稿。"""
import json
import shutil
import subprocess
import unittest
from unittest import mock

from tests.test_plugin_prompt_opt import FakeHandler
from tower_plugins.prompt_opt import handoff, hooks, web

RID = "po-abcdef123-x1y2z3"
JOB = {"id": RID, "pane": "w1:pA", "identity": "id-A", "draft": "把按钮调大", "template": "〔等你〕第1条：选A\n\n" + handoff.MARK,
       "files": []}

NODE = r"""
const assert=require('node:assert/strict');
function makeEl(tag){const ls={},cls=new Set();return {tagName:tag,value:'',textContent:'',innerHTML:'',hidden:false,isConnected:true,dataset:{},firstChild:null,parentNode:null,
classList:{add(...a){a.forEach(x=>cls.add(x))},remove(...a){a.forEach(x=>cls.delete(x))},toggle(k,v){v?cls.add(k):cls.delete(k)},contains(k){return cls.has(k)}},
setAttribute(){},removeAttribute(){},focus(){},setSelectionRange(){},remove(){},insertBefore(n){n.parentNode=this;return n},appendChild(n){n.parentNode=this;return n},
querySelector(s){return s==='button[type=submit]'?(this._sub||(this._sub=makeEl('button'))):null},
addEventListener(k,fn){(ls[k]||(ls[k]=[])).push(fn)},
dispatchEvent(ev){let stop=false;ev.preventDefault=()=>ev.defaultPrevented=true;ev.stopImmediatePropagation=()=>stop=true;for(const fn of ls[ev.type]||[]){if(stop)break;fn(ev)}return true}}}
const mem=()=>{const m=new Map();return {getItem:k=>m.has(k)?m.get(k):null,setItem:(k,v)=>m.set(k,String(v)),removeItem:k=>m.delete(k)}};
const win={};global.window=global;global.addEventListener=(k,fn)=>{(win[k]||(win[k]=[])).push(fn)};
const fire=(k,e)=>(win[k]||[]).forEach(fn=>fn(e||{}));
global.sessionStorage=mem();global.localStorage=mem();
global.document={createElement:makeEl};global.Event=function(k){this.type=k};global.URL={revokeObjectURL(){}};
global.hooks=[];global.mounts=[];const msg=makeEl('div');global.note=msg;global.$=id=>id==='saymsg'?msg:null;
global.atts=[];global.parkedAttachments=new Map();global.pdMem={};global.cards=()=>{};global.poll=()=>{};
global.dk=()=>'draft:'+P;global.pdKey=()=>'pend:'+P;global.scIdentity=()=>'id-'+P;global.scTopic=()=>null;
global.pdPick=()=>(pdMem[pdKey()]||[]).slice();
global.pdCompose=(xs,m)=>xs.map(x=>'〔等你〕'+x.head+x.reply).join('\n')+(m?'\n\n'+m:'');
const unknown=[];global.cxUnknown=(p,v)=>{if(v)unknown.push(p)};
let uploadOk=true;global.up=(files)=>uploadOk?Promise.resolve(files.map(a=>a.path='/up/'+a.f.name)):new Promise(()=>{});
const calls=[],runs=[];let state='working';
global.fetch=(url,o)=>{calls.push({url,o,body:JSON.parse(o.body)});
 if(url==='/prompt-opt/run')return new Promise(k=>runs.push(k));
 return Promise.resolve({ok:true,status:200,headers:{get:()=>''},json:()=>Promise.resolve({ok:true,state})})};
const tick=ms=>new Promise(r=>setTimeout(r,ms||20)),by=u=>calls.filter(c=>c.url===u);
function open(p){global.P=p;global.f=makeEl('form');f.dataset={tok:'tok-'+p,canSend:'1',codex:'0'};global.t=makeEl('textarea');t.value=sessionStorage.getItem(dk())||'';mounts.forEach(fn=>fn())}
async function sendWhilePolishing(text){t.value=text;sessionStorage.setItem(dk(),text);tnPromptOpt.run();await tick();f.dispatchEvent(new Event('submit'));await tick()}
__JS__
(async()=>{
 // 1) 已点发送、润色没回来，页面整个被换掉：交给服务端，草稿清掉，不留在输入框
 open('w1:pA');
 pdMem['pend:w1:pA']=[{id:'d1',kind:'aw',bid:'b',n:'1',head:'第1条：',reply:'选A'}];
 atts=[{f:{name:'a.png',size:1,type:'image/png'},url:'',rev:1}];
 await sendWhilePolishing('润色还没好就点通知跳走了');
 fire('pagehide');
 let h=by('/prompt-opt/handoff');
 assert.equal(h.length,1,'离开页面时应把待发的交出去');
 assert.equal(h[0].o.keepalive,true);
 assert.equal(h[0].o.headers['X-Board-Token'],'tok-w1:pA');
 assert.equal(h[0].body.draft,'润色还没好就点通知跳走了');
 assert.equal(h[0].body.identity,'id-w1:pA');
 assert.equal(h[0].body.template,'〔等你〕第1条：选A\n\n{{tower-polished}}\n\n[附 1 个文件]\n/up/a.png');
 assert.equal(sessionStorage.getItem('draft:w1:pA'),null);
 fire('pagehide');assert.equal(by('/prompt-opt/handoff').length,1,'只交一次');
 // 2) 新页面回查：已发出就收掉，不再问
 state='delivered';open('w1:pB');await tick();
 assert.equal(by('/prompt-opt/handoff-state')[0].body.giveup,false);
 assert.equal(sessionStorage.getItem('tn-po-handoff'),null);
 assert.equal(sessionStorage.getItem('draft:w1:pA'),null);
 // 3) 没发成：别的会话里照实说一声，回到原会话放回原文
 atts=[];open('w1:pA');await sendWhilePolishing('这条会被服务端拒掉要还回来');fire('pagehide');
 state='rejected';open('w1:pB');await tick();
 assert.match(msg.textContent,/回到原会话就会放回/);assert.equal(t.value,'');
 open('w1:pA');await tick();assert.equal(t.value,'这条会被服务端拒掉要还回来');assert.match(msg.textContent,/原文已放回/);
 assert.equal(sessionStorage.getItem('tn-po-handoff'),null);
 // 3b) 原会话已有新草稿：不覆盖也不丢，腾空后再放回
 sessionStorage.removeItem('draft:w1:pA');open('w1:pA');await sendWhilePolishing('被拒时那边已经有新字了');fire('pagehide');
 sessionStorage.setItem('draft:w1:pA','新写的草稿');open('w1:pA');await tick();
 assert.equal(t.value,'新写的草稿');assert.match(msg.textContent,/空出来后/);
 t.value='';sessionStorage.removeItem('draft:w1:pA');await tick(1200);assert.equal(t.value,'被拒时那边已经有新字了');
 // 3c) 会话已经换了：原文仍找得回，并提醒核对
 sessionStorage.removeItem('draft:w1:pA');open('w1:pA');pdMem['pend:w1:pA']=[{id:'d3',kind:'aw',bid:'b',n:'3',head:'第3条：',reply:'选C'}];await sendWhilePolishing('会话换过以后也不能丢原文');fire('pagehide');
 const ident=scIdentity;global.scIdentity=()=>'id-new';sessionStorage.removeItem('draft:w1:pA');open('w1:pA');await tick();
 assert.equal(t.value,'〔等你〕第3条：选C\n\n会话换过以后也不能丢原文');assert.match(msg.textContent,/核对后再发/);global.scIdentity=ident;
 // 3d) 放回待发条目时，不盖掉那个会话本来就有的
 sessionStorage.removeItem('draft:w1:pA');open('w1:pA');pdMem['pend:w1:pA']=[{id:'d2',kind:'aw',bid:'b',n:'2',head:'第2条：',reply:'选B'}];
 await sendWhilePolishing('带着待发条目被拒的那条');fire('pagehide');
 pdMem={};localStorage.setItem('pend:w1:pA',JSON.stringify([{id:'keep'}]));open('w1:pA');await tick();
 assert.deepEqual(JSON.parse(localStorage.getItem('pend:w1:pA')).map(x=>x.id),['keep','d2']);pdMem={};localStorage.removeItem('pend:w1:pA');
 // 4) 结果未知：不还原文，免得重发
 sessionStorage.removeItem('draft:w1:pA');open('w1:pA');await sendWhilePolishing('这条结果未知不能重复发');fire('pagehide');
 state='unknown';open('w1:pB');await tick();open('w1:pA');await tick();
 assert.equal(t.value,'');assert.deepEqual(unknown,['w1:pA']);
 // 5) 附件没传完：交不出去，文字留着并讲明
 let n=by('/prompt-opt/handoff').length;uploadOk=false;open('w1:pA');
 atts=[{f:{name:'big.png',size:9,type:'image/png'},url:'',rev:1}];
 await sendWhilePolishing('附件还没传完就走了怎么办');fire('pagehide');
 assert.equal(by('/prompt-opt/handoff').length,n);
 atts=[];open('w1:pB');assert.match(msg.textContent,/附件还没传完/);
 open('w1:pA');assert.equal(t.value,'附件还没传完就走了怎么办');assert.match(msg.textContent,/重新选附件/);
 // 5b) 点了发送又加图：整页跳走、原地切换都不能丢下图自己发
 uploadOk=true;
 for(const leave of [()=>fire('pagehide'),()=>{const a=atts;atts=[];parkedAttachments.set('w1:pA',{key:'draft:w1:pA',files:a});open('w1:pB')}]){
  atts=[];parkedAttachments.clear();sessionStorage.removeItem('draft:w1:pA');open('w1:pA');tnPromptOpt.toggleAuto(true);
  await sendWhilePolishing('点完发送又补了一张图的那条');atts=[{f:{name:'late.png',size:3,type:'image/png'},url:'',rev:1}];leave();
  assert.equal(by('/prompt-opt/handoff').length,n);assert.equal(tnPromptOpt.detachedCount(),0);
  assert.equal(sessionStorage.getItem('draft:w1:pA'),'点完发送又补了一张图的那条');open('w1:pB');assert.match(msg.textContent,/附件改过/);tnPromptOpt.toggleAuto(true)}
 atts=[];parkedAttachments.clear();
 // 5c) 已经在投递时跳走：不再交一次，只查结果；被拒照样还原文
 sessionStorage.removeItem('draft:w1:pA');open('w1:pA');await sendWhilePolishing('投递途中页面跳走的那条');open('w1:pB');
 const of=global.fetch;let sending=0;global.fetch=(u,o)=>/\/send$/.test(u)?(sending++,new Promise(()=>{})):of(u,o);
 runs[runs.length-1]({ok:true,json:()=>Promise.resolve({ok:true,prompt:'润色好的'})});await tick();assert.equal(sending,1);
 fire('pagehide');assert.equal(by('/prompt-opt/handoff').length,n);global.fetch=of;
 state='rejected';open('w1:pA');await tick();assert.equal(t.value,'投递途中页面跳走的那条');
 // 6) 没点发送、或已取消的，离开页面绝不发
 uploadOk=true;sessionStorage.removeItem('draft:w1:pA');open('w1:pA');t.value='只是在润色没有点过发送';tnPromptOpt.run();await tick();fire('pagehide');
 assert.equal(by('/prompt-opt/handoff').length,n);
 open('w1:pA');await sendWhilePolishing('点了发送又按了取消的那条');tnEsc({});fire('pagehide');
 assert.equal(by('/prompt-opt/handoff').length,n);
 // 7) 已原地切走、后台还在润色时页面又被换掉：同样交出去
 open('w1:pA');await sendWhilePolishing('先切会话再整页跳走的那条');open('w1:pB');fire('pagehide');
 assert.equal(by('/prompt-opt/handoff').length,n+1);assert.equal(by('/prompt-opt/handoff')[n].body.pane,'w1:pA');
 console.log('OK');process.exit(0)
})().catch(e=>{console.error(e);process.exit(1)});
"""


class PageLeaveTest(unittest.TestCase):
    def test_queued_send_survives_full_page_leave(self):
        if not shutil.which("node"):
            self.skipTest("需要 node")
        got = subprocess.run(["node", "-e", NODE.replace("__JS__", hooks.chat_js())], capture_output=True, text=True, timeout=20)
        self.assertEqual((got.returncode, got.stdout.strip()), (0, "OK"), got.stderr[-1500:])


class HandoffTest(unittest.TestCase):
    def setUp(self):
        handoff._jobs.clear()
        self.sent = mock.Mock(return_value=(202, "ok", [("X-Send-State", "delivered")]))
        for p in (mock.patch.object(handoff.receipt, "dispatch", self.sent),
                  mock.patch.object(handoff.receipt, "_all", return_value={}),
                  mock.patch.object(handoff.sess, "sessions", return_value=[("w1", [{"id": "w1:pA", "sid": "s"}])]),
                  mock.patch.object(handoff.llm, "_log")):
            p.start()
            self.addCleanup(p.stop)

    def _run(self, polished):
        with mock.patch.object(handoff.hooks, "optimize", return_value=polished):
            handoff.run(dict(JOB))
        return self.sent.call_args

    def test_sends_polished_text_to_original_session(self):
        args, kw = self._run({"prompt": "请调大按钮"})
        self.assertEqual(args[1]["id"], "w1:pA")
        self.assertEqual(args[2:], ("〔等你〕第1条：选A\n\n请调大按钮", RID, "id-A"))
        self.assertEqual(handoff.state(RID), "delivered")

    def test_polish_failure_sends_original(self):
        self.assertIn("把按钮调大", self._run(None)[0][2])

    def test_results_kept_apart(self):
        for reply, want in (((409, "", []), "rejected"), ((502, "", [("X-Send-State", "unknown")]), "unknown"),
                            ((409, "", [("X-Send-State", "requesting")]), "unknown")):
            self.sent.return_value = reply
            self._run(None)
            self.assertEqual(handoff.state(RID), want)
        self.sent.side_effect = OSError()
        self._run(None)
        self.assertEqual(handoff.state(RID), "unknown")

    def test_accepts_once_and_never_after_giveup(self):
        with mock.patch.object(handoff.threading, "Thread") as thread:
            self.assertTrue(handoff.start(JOB))
            self.assertFalse(handoff.start(JOB))
            self.assertEqual(thread.call_count, 1)
            late = {**JOB, "id": "po-late-123456"}
            self.assertEqual(handoff.state(late["id"]), "missing")
            self.assertEqual(handoff.state(late["id"], giveup=True), "rejected")
            self.assertFalse(handoff.start(late))

    def test_after_restart_reads_receipt(self):
        handoff.receipt._all.return_value = {RID: {"state": "correlated"}}
        self.assertEqual(handoff.state(RID, giveup=True), "delivered")

    def test_routes_reject_bad_input(self):
        for bad in (None, {}, {**JOB, "id": "x"}, {**JOB, "template": "没有占位"}, {**JOB, "draft": "x" * 6001}, {**JOB, "more": 1}, {**JOB, "plain": 1}):
            self.assertEqual(web.post_handoff(FakeHandler(bad), "", None)[0], 400)
        with mock.patch.object(handoff, "start") as start:
            self.assertEqual(web.post_handoff(FakeHandler(JOB), "", None)[0], 202)
            start.assert_called_once()
        self.assertEqual(web.post_handoff_state(FakeHandler({"id": "bad"}), "", None)[0], 400)
        self.assertEqual(web.post_handoff_state(FakeHandler({"id": RID}), "", None)[1]["state"], "missing")

    def test_manifest_lists_routes(self):
        manifest = json.loads((web.handoff.llm.ROOT / "tower_plugins/prompt_opt/plugin.json").read_text())
        self.assertLessEqual({"POST /prompt-opt/handoff", "POST /prompt-opt/handoff-state"}, set(manifest["routes"]))
