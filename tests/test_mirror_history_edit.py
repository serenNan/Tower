import subprocess
import unittest

from tower_app.features.web.chat.mirror_history_edit import EDIT_JS


class HistoryEditTest(unittest.TestCase):
    def test_terminal_edit_uses_identity_and_only_refills_text(self):
        self.run_js(r'''
c.dataset={sendRuntime:'codex',sendIdentity:'anchor'};
const text='长'.repeat(220)+'\n[附 1 个文件]\n/tmp/example';bubble.dataset.sendText=text;
responses=[response({done:true,message:'one',label:'Restore conversation'})];
await historyEditRestore(bubble,text);
assert.deepEqual(calls[0][0],{op:'edit',message:'one',identity:'anchor'});
assert.equal(calls.length,1);assert.equal(t.value,'长'.repeat(220));
''')

    def test_wrong_identity_never_refills(self):
        self.run_js(r'''
c.dataset={sendRuntime:'codex',sendIdentity:'anchor'};
responses=[response({done:true,message:'other',label:'Restore conversation'})];
await historyEditRestore(bubble,bubble.dataset.sendText);assert.equal(t.value,'草稿');assert.equal(calls.length,1);
''')

    def run_js(self, script):
        harness = r'''
const assert=require('node:assert/strict'), mounts=[], memory=new Map(), calls=[];
const sessionStorage={getItem:key=>memory.get(key)??null,setItem:(key,value)=>memory.set(key,value),removeItem:key=>memory.delete(key)};
let P='first',gen=1,atts=[],rwBusy=false,rwOn=false,esBusy=false;
let t={value:'草稿',focus(){},setSelectionRange(){}},f={dataset:{observer:'ok'},parentNode:{insertBefore(){}}};
const note={},dk=()=>P,inFire=()=>sessionStorage.setItem(dk(),t.value),rwCanStop=()=>false,scTopic=()=>false;
let sent=false;const rwHasFlight=()=>false,rwJustSent=()=>sent;
function rwEl(tag,cls,text){return {textContent:text,appendChild(){},remove(){},focus(){}}}
const bubble={dataset:{sendText:'原话\n**格式**',id:'one'},matches:()=>true,querySelector:()=>null};
const c={contains:()=>true,querySelectorAll:()=>[bubble]};
const rwSnapshot=()=>null,rwRows=()=>[],poll=()=>{},rwRestored=label=>label==='Restore conversation';
let responses=[];async function rwApi(body,pane){calls.push([body,pane]);return responses.shift()}
function response(value){return {ok:true,x:JSON.stringify(value)}}
'''
        subprocess.run(['node', '-e', harness + EDIT_JS + '\n(async()=>{'+script+'})().catch(error=>{console.error(error);process.exitCode=1})'], check=True)

    def test_copy_cancel_switch_and_send(self):
        self.run_js(r'''
historyEditStart(bubble,'copy');assert.equal(t.value,bubble.dataset.sendText);
t.value='修改';historyEditStart(bubble,'copy');assert.equal(t.value,'修改');
P='second';t.value='另一个';historyEditFinish();assert.equal(t.value,'另一个');
P='first';historyEditFinish();assert.equal(t.value,'草稿');assert.equal(calls.length,0);
historyEditStart(bubble,'copy');t.value='';historyEditFinish();assert.equal(t.value,'草稿');
''')

    def test_editing_a_voice_message_drops_the_voice_mark(self):
        self.run_js("bubble.dataset.sendText='〔语音〕把按钮改小';historyEditStart(bubble,'copy');assert.equal(t.value,'把按钮改小');")

    def test_attachments_and_guest(self):
        self.run_js(r'''
f.dataset={};historyEditStart(bubble,'copy');assert.equal(t.value,'草稿');
f.dataset.observer='yes';atts=[{}];historyEditStart(bubble,'copy');assert.equal(t.value,'草稿');atts=[];
bubble.dataset.sendText='[Image #1]说明文字\n\n[附 1 个文件]\n/old/file';
historyEditStart(bubble,'copy');assert.equal(t.value,'说明文字');historyEditFinish(true);
bubble.dataset.sendText='提到[附 1 个文件]\n这是正文';historyEditStart(bubble,'copy');assert.equal(t.value,bubble.dataset.sendText);
''')

    def test_only_conversation_action(self):
        self.run_js(r'''
const text=bubble.dataset.sendText;
responses=[response({items:[{text}]}),response({level:'action',text,opts:[{t:'Restore code',n:1,ok:true},{t:'Restore conversation',n:2,ok:true}]}),response({done:true,text,label:'Restore conversation'})];
await historyEditRestore(bubble,text);assert.deepEqual(calls[2][0],{op:'act',n:2});assert.equal(t.value,text);
''')

    def test_unique_whole_text_only(self):
        self.run_js(r'''
const target={text:'原话',id:'1'},match=items=>historyEditTarget({items},'原话');
assert.equal(match([target]),target);assert.equal(match([target,target]),null);
assert.equal(match([{text:'原'}]),null);assert.equal(match([{text:'原话',cur:true}]),null);
assert.equal(historyEditTarget({items:[target]},'原话的完整内容'),null);
''')

    def test_restore_never_guesses_or_selects_code(self):
        self.run_js(r'''
const text=bubble.dataset.sendText,open=response({items:[{id:'turn',text}]});
responses=[response({items:[{text},{text}]})];await historyEditRestore(bubble,text);
assert.deepEqual(calls.splice(0).map(call=>call[0].op),['open','cancel']);assert.equal(t.value,'草稿');
responses=[open,response({level:'action',text,opts:[{n:1,t:'Restore code',ok:true}]})];
await historyEditRestore(bubble,text);assert.deepEqual(calls.splice(0).map(call=>call[0].op),['open','pick','cancel']);
responses=[open,response({done:true,text,label:'Restore conversation',id:'turn'})];
await historyEditRestore(bubble,text);assert.equal(t.value,text);assert.deepEqual(calls[1][0],{op:'pick',id:'turn'});
assert.equal(calls.length,2);historyEditFinish();assert.equal(t.value,'草稿');
''')

    def test_poll_does_not_cancel_but_remount_does(self):
        self.run_js(r'''
const text=bubble.dataset.sendText,open=response({items:[{text}]});
responses=[open,response({done:true,text,label:'Restore conversation'})];
const pending=historyEditRestore(bubble,text);gen++;await pending;
assert.equal(t.value,text);historyEditFinish(true);calls.length=0;
responses=[open];const other=historyEditRestore(bubble,text);f={...f};await other;
assert.deepEqual(calls.map(call=>call[0].op),['open','cancel']);
''')

    def test_new_send_prevents_refill(self):
        self.run_js(r'''
const text=bubble.dataset.sendText;t.value='';
responses=[response({items:[{text}]}),{ok:true,get x(){sent=true;return JSON.stringify({done:true,text,label:'Restore conversation'})}}];
await historyEditRestore(bubble,text);assert.equal(t.value,'');
''')

    def test_no_stale_pick(self):
        self.run_js(r'''
const text=bubble.dataset.sendText;responses=[response({items:[{text}]})];
const pending=historyEditRestore(bubble,text);P='other';gen++;t.value='新会话';await pending;
assert.equal(t.value,'新会话');assert.deepEqual(calls.map(call=>call[0].op),['open','cancel']);
assert.ok(calls.every(call=>call[1]==='first'));
''')
