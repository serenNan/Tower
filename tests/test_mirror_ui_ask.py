"""待办删除、恢复停放会话、复制分享链接：App 网页壳没有系统弹窗，用页面自带弹框；执行各处真实脚本验证。"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts")]
import jsguard  # noqa: E402
import tower_plugins.todo.mirror_backlog_ui as todo_ui  # noqa: E402
from tower_app.features.web.chat.keyboard_bindings import RUNTIME  # noqa: E402
from tower_app.features.web.core import mirror_ui_ask as ask  # noqa: E402
from tower_app.features.web.home import mirror_ui_hub as hub  # noqa: E402
from tower_plugins.share.ui_modal import JS as SHARE_JS  # noqa: E402

HARNESS = r"""
const vm=require('node:vm'),assert=require('node:assert/strict');
class Node{
 constructor(tag){this.tag=tag;this.dataset={};this.style={};this.kids=[];this.own='';this.disabled=false;this.events={};this.attrs={}}
 get textContent(){return this.own+this.kids.map(k=>k.textContent).join('')}
 set textContent(v){this.own=String(v);this.kids=[]}
 append(...items){items.forEach(k=>{k.parent=this;this.kids.push(k)})} appendChild(k){this.append(k);return k}
 remove(){const p=this.parent;if(p)p.kids=p.kids.filter(k=>k!==this)}
 all(){return this.kids.flatMap(k=>[k,...k.all()])}
 setAttribute(k,v){this.attrs[k]=v} addEventListener(k,f){this.events[k]=f} focus(){Node.focused=this} select(){this.selected=true} querySelector(q){const m=/data-sh="([^"]+)"/.exec(q);return m?this.all().find(n=>n.attrs['data-sh']===m[1])||null:q==='input'?this.all().find(n=>n.tag==='input')||null:null} get parentNode(){return this.parent} removeChild(k){k.remove()}
 showModal(){this.open=true} close(){if(this.open){this.open=false;setImmediate(()=>this.onclose?.())}}
}
const offline=()=>{throw Error('Failed to fetch')};
const settle=async()=>{for(let i=0;i<12;i++)await new Promise(setImmediate)};
function world(reply){
 const sent=[],body=new Node('body');body.dataset.csrf='tok';
 const env={window:{},location:{href:''},setTimeout(){},localStorage:{getItem(){return null},setItem(){}},
  confirm(){return false},alert(){},prompt(){return null},
  fetch:async(path,opts={})=>{const item={path,body:opts.body&&JSON.parse(opts.body)};sent.push(item);
   const [status,data]=await reply(item,sent.length);
   return {ok:status<400,status,json:async()=>{if(data===undefined)throw Error('不是 JSON');return data}}}};
 const boxes=()=>body.kids.filter(k=>k.tag==='dialog'&&k.open),box=()=>{assert.equal(boxes().length,1,'应当正好开着一个弹框');return boxes()[0]};
 return {env,sent,body,boxes,box,labels:()=>box().all().filter(n=>n.tag==='button').map(n=>n.textContent),
  press:async text=>{const b=box().all().find(n=>n.tag==='button'&&n.textContent===text);assert.ok(b,'没有按钮 '+text);b.onclick();await settle()},
  escape:async()=>{box().close();await settle()}};
}
function todo(reply,data={}){
 const w=world(reply),list=new Node('div'),input=new Node('textarea'),add=new Node('button'),cross=new Node('button'),li=new Node('li');
 Object.assign(li.dataset,{i:'2',t:'买菜（12-22 加）',editText:'买菜',at:''},data.li);li.classList={contains:k=>k==='dn'&&!!data.done};
 cross.dataset.op='del';cross.closest=()=>li;
 w.env.document={body:w.body,hidden:true,createElement:t=>new Node(t),addEventListener(){},getElementById:id=>({tl:list,ta:input,tb:add})[id]};
 vm.runInNewContext(TODO,w.env);
 return {...w,list,li,cross,del:async()=>{list.events.click({target:{closest:()=>cross}});await settle()}};
}
function row(id,name){
 const button=new Node('button'),line={querySelector:s=>s==='.nm'?{textContent:'#'+id+' '+name}:null};
 button.textContent='恢复';button.dataset.resume=id;button.closest=s=>s==='.parked'?line:null;return button}
function parked(reply){
 const w=world(reply),button=row('7','示例线');
 const sl={children:[],querySelectorAll:()=>[],addEventListener:(k,f)=>sl[k]=f};
 Object.assign(w.env,{sl,q:null,filt(){},document:{body:w.body,createElement:t=>new Node(t)}});
 vm.runInNewContext(HUB,w.env);
 return {...w,button,resume:async(b=button)=>{if(!b.disabled)sl.click({target:{closest:s=>s==='[data-resume]'?b:null},preventDefault(){}});await settle()}};
}
async function share(copy){
 const link='https://t.example/share/abc',w=world(async()=>[200,{ok:true,public:{online:true},queue:[],shares:[{id:'s1',link,title:'示例',mode:'readonly'}]}]),events={},copied=[];
 Object.assign(w.env,{setInterval(){},clearInterval(){},URL,navigator:{},window:w.env.window,
  document:{body:w.body,hidden:false,createElement:t=>new Node(t),createTextNode:t=>Object.assign(new Node('#text'),{own:t}),getElementById:()=>null,addEventListener:(k,f)=>events[k]=f}});
 w.env.window.tnCopy=async text=>{copied.push(text);if(!copy)throw Error('复制失败')};
 vm.runInNewContext(ASK+SHARE,w.env);
 const opener={closest:s=>s==='[data-share-pane]'?opener:null,getAttribute:()=>'w1:p1'};events.click({target:opener,preventDefault(){}});await settle();
 const button=w.body.all().find(n=>n.tag==='button'&&n.textContent==='复制链接');
 return {...w,link,copied,button,copy:async()=>{button.onclick();await settle()}};
}
const waiting=[200,{verdict:'B',reason:'等你选方案 A 或 B'}],posted=t=>t.sent.filter(s=>s.path==='/sessions/resume').map(s=>s.body);
"""


@unittest.skipUnless(shutil.which("node"), "需要 Node 执行页面 JS")
class Behaviour(unittest.TestCase):
    def run_js(self, body):
        todo = next(s for s in jsguard.scripts(todo_ui.JS) if "/todo" in s)
        script = ("const TODO=" + json.dumps(todo) + ",HUB=" + json.dumps(hub.JS) + ",KEYS=" + json.dumps(RUNTIME) + ",ASK=" + json.dumps(ask.JS)
                  + ",SHARE=" + json.dumps(SHARE_JS) + ";\n" + HARNESS
                  + ";(async()=>{" + body + "})().catch(e=>{console.error(e);process.exitCode=1});")
        result = subprocess.run(["node"], input=script, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_delete_asks_first_and_names_the_item(self):
        self.run_js(r"""
const t=todo(async()=>[200,{html:'<ul></ul>'}]);await t.del();
assert.equal(t.sent.length,0,'没确认前不能删');
assert.match(t.box().textContent,/删掉这条待办？/);assert.match(t.box().textContent,/买菜/);assert.doesNotMatch(t.box().textContent,/提醒/);
assert.deepEqual(t.labels(),['取消','删掉']);assert.equal(Node.focused.textContent,'取消','回车不能误删');
await t.press('删掉');
assert.deepEqual(t.sent.map(s=>s.body),[{op:'del',i:2,t:'买菜（12-22 加）'}]);
assert.equal(t.list.innerHTML,'<ul></ul>');assert.equal(t.boxes().length,0);assert.equal(t.body.kids.length,0,'关掉的弹框要移走');
""")

    def test_cancel_or_escape_deletes_nothing(self):
        self.run_js(r"""
const t=todo(offline);await t.del();await t.press('取消');await t.del();await t.escape();
assert.equal(t.sent.length,0);assert.equal(t.cross.disabled,false);
""")

    def test_delete_mentions_pending_reminder(self):
        self.run_js(r"""
const soon=String(Date.now()/1000+3600),past=String(Date.now()/1000-3600);
let t=todo(offline,{li:{at:soon}});await t.del();assert.match(t.box().textContent,/提醒也会一起取消/);
t=todo(offline,{li:{at:past}});await t.del();assert.doesNotMatch(t.box().textContent,/提醒/);
""")

    def test_finished_item_is_deleted_without_asking_but_only_once(self):
        self.run_js(r"""
let finish;const t=todo(()=>new Promise(r=>finish=()=>r([200,{html:''}])),{done:true});
await t.del();assert.equal(t.boxes().length,0);assert.equal(t.sent.length,1);
assert.equal(t.cross.disabled,true,'等结果时不能再点');finish();await settle();
""")

    def test_delete_failure_is_explained(self):
        self.run_js(r"""
let t=todo(async()=>[409,{html:'新列表'}]);await t.del();await t.press('删掉');
assert.match(t.box().textContent,/没有删掉/);assert.match(t.box().textContent,/别处改过/);assert.equal(t.list.innerHTML,'新列表');
await t.press('知道了');assert.equal(t.boxes().length,0);assert.equal(t.cross.disabled,false);
t=todo(async()=>[403]);await t.del();await t.press('删掉');assert.match(t.box().textContent,/没有删掉/);assert.match(t.box().textContent,/刷新/);
for(const reply of [offline,async()=>[502]]){
t=todo(reply);await t.del();await t.press('删掉');
assert.match(t.box().textContent,/不确定删掉没有/);assert.doesNotMatch(t.box().textContent,/没有删掉/,'没等到结果不能说没删');
assert.equal(t.sent.at(-1).path,'/todo/m','要重新取一次列表给人看');assert.equal(t.sent.filter(s=>s.body).length,1,'不能自动重删')}
""")

    def test_waiting_line_offers_three_ways(self):
        self.run_js(r"""
const reply=async item=>item.path==='/sessions/hint'?waiting:[200,{ok:true,url:'/s/new'}];
let t=parked(reply);await t.resume();
assert.deepEqual(posted(t),[],'没选之前不能恢复');assert.match(t.box().textContent,/#7 示例线/,'要写清是哪条线');assert.match(t.box().textContent,/等你选方案 A 或 B/);
assert.deepEqual(t.labels(),['换新会话','续接原会话','先不恢复']);assert.equal(Node.focused.textContent,'先不恢复');
await t.press('换新会话');assert.deepEqual(posted(t),[{id:'7',mode:'b',confirm:true}]);assert.equal(t.env.location.href,'/s/new');
t=parked(reply);await t.resume();await t.press('续接原会话');assert.deepEqual(posted(t),[{id:'7'}]);
for(const leave of [t=>t.press('先不恢复'),t=>t.escape()]){
t=parked(reply);await t.resume();await leave(t);
assert.deepEqual(posted(t),[],'选先不恢复时什么都不能开');assert.equal(t.button.disabled,false);assert.equal(t.button.textContent,'恢复');assert.equal(t.boxes().length,0);
assert.equal(Node.focused,t.button,'焦点回到刚才那颗按钮')}
""")

    def test_two_lines_answered_out_of_order_never_mix(self):
        self.run_js(r"""
const wait={},t=parked(item=>item.path==='/sessions/hint'?new Promise(r=>wait[item.body.id]=()=>r(waiting)):[200,{ok:true}]),other=row('8','另一条');
await t.resume();await t.resume(other);wait[8]();await settle();wait[7]();await settle();
assert.match(t.box().textContent,/#8 另一条/);await t.press('续接原会话');
assert.match(t.box().textContent,/#7 示例线/,'第二个框等第一个关了再出来');await t.press('先不恢复');
assert.deepEqual(posted(t),[{id:'8'}]);assert.equal(other.textContent,'已恢复');assert.equal(t.button.textContent,'恢复');
""")

    def test_row_replaced_while_waiting_keeps_one_request(self):
        self.run_js(r"""
let answer;const t=parked(item=>item.path==='/sessions/hint'?new Promise(r=>answer=()=>r(waiting)):[409,{error:'正在恢复'}]),fresh=row('7','示例线');
await t.resume();await t.resume(fresh);
assert.equal(t.sent.length,1,'列表刷新后再点同一条不重复发');assert.equal(fresh.textContent,'恢复中…');assert.equal(fresh.disabled,true);
answer();await settle();await t.press('续接原会话');assert.equal(posted(t).length,1);
assert.match(t.box().textContent,/#7 示例线/);await t.press('知道了');assert.equal(fresh.disabled,false);assert.equal(fresh.textContent,'恢复');
await t.resume(fresh);assert.equal(t.sent.filter(s=>s.path==='/sessions/hint').length,2,'失败后可以再试');
""")

    def test_page_shortcuts_pause_while_a_box_is_open(self):
        self.run_js(r"""
const t=todo(offline),env=Object.assign(t.env,{navigator:{platform:'MacIntel',userAgent:''},self:0,top:0,addEventListener(){}});t.env.document.documentElement={dataset:{}};
vm.runInNewContext(KEYS,env);const help={key:'?',code:'Slash',shiftKey:true,metaKey:false,ctrlKey:false,altKey:false};
assert.equal(env.window.towerKeys.action(help),'help');await t.del();assert.ok(!env.window.towerKeys.action(help),'弹框开着时别在背后打开快捷键表');
await t.press('取消');assert.equal(env.window.towerKeys.action(help),'help','关掉后快捷键照旧');
""")

    def test_other_lines_resume_directly(self):
        self.run_js(r"""
const t=parked(async item=>item.path==='/sessions/hint'?[200,{verdict:'A',reason:''}]:[200,{ok:true}]);await t.resume();
assert.equal(t.boxes().length,0);assert.deepEqual(posted(t),[{id:'7'}]);assert.equal(t.button.textContent,'已恢复');
""")

    def test_resume_failure_is_shown_in_page(self):
        self.run_js(r"""
let t=parked(async item=>item.path==='/sessions/hint'?[200,{verdict:'A'}]:[409,{error:'正在恢复这条线，请稍候再看结果'}]);await t.resume();
assert.match(t.box().textContent,/恢复没完成/);assert.match(t.box().textContent,/正在恢复这条线/);
await t.press('知道了');assert.equal(t.button.disabled,false);assert.equal(t.button.textContent,'恢复');
t=parked(async item=>item.path==='/sessions/hint'?[200,{verdict:'A'}]:offline());await t.resume();
assert.match(t.box().textContent,/没等到恢复结果/);assert.match(t.box().textContent,/可能已经恢复/);assert.equal(t.button.disabled,false);
""")


    def test_share_link_uses_app_copy_then_offers_the_link(self):
        self.run_js(r"""
let t=await share(true);await t.copy();assert.deepEqual(t.copied,[t.link]);assert.equal(t.boxes().length,0);assert.match(t.button.textContent,/已复制/);
t=await share(false);await t.copy();assert.match(t.box().textContent,/没能自动复制/);assert.equal(t.button.textContent,'复制链接','没复制成不能写已复制');
const field=t.box().all().find(n=>n.tag==='input');assert.equal(field.value,t.link);assert.equal(field.readOnly,true);
assert.equal(Node.focused,field);assert.equal(field.selected,true,'链接要选中，方便直接复制');
await t.press('知道了');assert.equal(t.boxes().length,0);
""")


    def test_text_can_be_edited_and_entered(self):
        self.run_js(r"""
const w=world(offline);w.env.document={body:w.body,createElement:t=>new Node(t)};vm.runInNewContext(ASK,w.env);
const open=()=>w.env.towerAsk({title:'改名',input:'旧名'},[{label:'取消'},{label:'保存',value:true,tone:'main'}]);
const field=()=>w.box().all().find(n=>n.tag==='input'),key=x=>({key:'Enter',target:field(),stopPropagation(){},preventDefault(){},...x});
let got=open();await settle();assert.equal(field().value,'旧名');assert.equal(Node.focused,field());field().value='新名';
w.box().onkeydown(key({isComposing:true}));await settle();assert.equal(w.boxes().length,1,'选字时回车不提交');
w.box().onkeydown(key());await settle();assert.equal(await got,'新名');
got=open();await settle();field().value='不要';await w.press('取消');assert.equal(await got,undefined);
got=open();await settle();field().value='点保存';await w.press('保存');assert.equal(await got,'点保存');
""")


class NoSystemDialogs(unittest.TestCase):
    def test_no_page_script_calls_system_dialogs(self):
        root = Path(__file__).resolve().parents[1]
        call = re.compile(r"""(?<![\w.])alert\s*\([^)]|window\.(?:confirm|prompt|alert)\s*\(|(?<![\w.])(?:confirm|prompt)\s*\(["'`]|[!(&|;]\s*(?:confirm|prompt)\s*\(\w""")
        for bad in ('.catch(function(e){alert(e.message)})', 'window.prompt("复制",url)', '&&!confirm("删掉？"))', 'if(confirm(msg))go()', 'alert (msg)'):
            self.assertRegex(bad, call)
        for fine in ("return confirm(item['id'])[1]", '"content": prompt(version)', 'window.TowerConfirm(text,run)', '代替 confirm() / alert()'):
            self.assertNotRegex(fine, call)
        found = [f"{path.relative_to(root)}:{n}" for folder in ("tower_app", "tower_plugins", "skills") for path in (root / folder).rglob("*")
                 if path.suffix in (".py", ".js", ".html") and "node_modules" not in path.parts
                 for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if call.search(line)]
        self.assertEqual(found, [], "App 网页壳没有系统弹窗，改用 towerAsk")

    def test_todo_and_session_list_never_call_system_dialogs(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "todo.md"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_TODO_FILE": str(path)}))
        page = todo_ui.get("/todo", "tok")[0]
        for script in jsguard.scripts(page) + [hub.JS]:
            found = re.findall(r"(?<![\w.])(?:window\.)?(?:confirm|prompt|alert)\([^\n]{0,60}", script)
            self.assertEqual(found, [], "App 网页壳没有系统弹窗，改用 towerAsk")
        self.assertEqual(jsguard.check_syntax(jsguard.scripts(todo_ui.JS)[0]), "")
        for css in (page, hub.CSS):
            self.assertIn(".tn-ask", css)


if __name__ == "__main__":
    unittest.main()
