import json, shutil, subprocess, sys, unittest
from pathlib import Path
from tests import jsguard

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
import tower_app.features.web.home.mirror_embed as embed  # noqa: E402
import tower_app.features.web.chat.mirror_keys as keys  # noqa: E402
import tower_app.features.web.core.mirror_nav as mirror_nav  # noqa: E402
import tower_app.features.web.core.mirror_settings as stg  # noqa: E402
import tower_app.features.web.chat.mirror_ui_ctl as ctl  # noqa: E402


class KeysTest(unittest.TestCase):
    def test_sidebar_key_help_and_syntax(self):
        self.assertIn(('hubnav', '⌘ ← / ⌘ →', '会话页：切换左栏分类（全部 / 工作 / 个人 / 停放）', False), keys.KEYS)
        self.assertIn(('sessnav', '⌘ ↑ / ⌘ ↓', '会话页：按左栏顺序切上一个 / 下一个会话', False), keys.KEYS)
        self.assertEqual(jsguard.check_syntax(jsguard.scripts(keys.JS)[0]), '')

    @unittest.skipUnless(shutil.which('node'), '需要 node')
    def test_sidebar_navigation_uses_live_visible_order_and_exact_modifiers(self):
        script = r'''
var window={},navigator={userAgent:""},self={},top=self,events={},log=[];
function addEventListener(key,fn){events[key]=fn}
function item(name,selected){return {offsetParent:{},classList:{contains:key=>key==='sel'&&selected},
 getAttribute:key=>String(key==='aria-selected'&&!!selected),querySelector:()=>null,
 click(){log.push(name)},scrollIntoView(opts){log.push(opts.block)}}}
const first=item('first'),parentRow=item('parent'),last=item('last');
parentRow.querySelector=sel=>sel==='.subw.subsel'?{}:null;
let rows=[first,{...item('hidden'),offsetParent:null},parentRow,{...item('folded'),offsetParent:null},last];
let tabs=[item('all',true),item('work'),item('personal'),item('parked')];
let side={querySelectorAll:sel=>sel==='[data-hub-tab]'?tabs:sel==='.pr>a[data-pid]'?rows:[]};
var document={getElementById:id=>id==='sidelist'?side:null};
''' + jsguard.scripts(keys.JS)[0] + r'''
function press(key,extra={}){events.keydown({key:'Arrow'+key,metaKey:true,
 target:{tagName:'TEXTAREA',value:'draft',selectionStart:2,selectionEnd:2},
 preventDefault(){log.push('handled')},stopImmediatePropagation(){},...extra})}
press('Left');tabs.pop();press('Left');press('Right');press('Up');press('Down');
rows=[item('selected',true),last,first];press('Up');rows.reverse();press('Down');
for(const extra of [{ctrlKey:true,altKey:true},{ctrlKey:true},{metaKey:false},{shiftKey:true},{altKey:true},
 {isComposing:true},{keyCode:229},{target:{tagName:'INPUT',selectionStart:0,selectionEnd:2}}])press('Up',extra);
window.getSelection=()=>({isCollapsed:false});press('Left');window.getSelection=()=>({isCollapsed:true});
rows=[first,last];press('Down');press('Up');
rows=[parentRow];press('Down');rows=[];press('Up');side=null;press('Right');
console.log(JSON.stringify(log));
'''
        result = subprocess.run(['node'], input=script, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ['handled', 'parked', 'handled', 'personal', 'handled', 'work',
                         'handled', 'first', 'nearest', 'handled', 'last', 'nearest',
                         'handled', 'first', 'nearest', 'handled', 'first', 'nearest',
                         'handled', 'first', 'nearest', 'handled', 'last', 'nearest'])

    def test_table_and_app_only_split(self):
        only = {k[0] for k in keys.KEYS if k[3]}
        self.assertEqual(only, {"back", "fwd", "quick", "toc", "browser", "up", "dn", "z"})  # 跟浏览器冲突的只在 Tower.app 拦
        self.assertFalse({"esc", "help"} & only)  # Esc、? 浏览器里也生效
        for k in ("⌘ [", "⌘ ]", "⌘ K", "⌘ ⇧ T", "⌘ ⇧ B", "⌘ +", "⌘ -", "⌘ 0", "Esc", "?"):
            self.assertIn(k, [x[1] for x in keys.KEYS])
        self.assertEqual([x[1] for x in keys.KEYS if "⌥" in x[1]], ["⌥ ↑ / ⌥ ↓"])  # 会话页「上一问/下一问」和「急的待你指示轮流跳」用 ⌥

    def test_input_box_keys_are_a_separate_group(self):
        ks = [k[0] for k in keys.INPUT_KEYS]
        self.assertEqual(ks, ["Enter", "Shift Enter", "↑ / ↓", "/", "Esc", "Esc Esc", "⇧ Tab", "!"])
        self.assertIn("IK=" + json.dumps(keys.INPUT_KEYS, ensure_ascii=False), keys.JS)
        for s in ("会话输入框", "IK.map("):
            self.assertIn(s, keys.JS)
        self.assertNotIn("⌥", "".join(x[0] + x[1] for x in keys.INPUT_KEYS))
        self.assertFalse({k[1] for k in keys.KEYS} & set(ks) - {"Esc"})  # 全局表里不重复列输入框键（Esc 两边含义不同）

    def test_app_detection_is_ua_marker(self):
        self.assertIn(r"/Tower(App|Lite)\//.test(navigator.userAgent)", keys.JS)
        self.assertIn("if(only&&!APP)return", keys.JS)  # 浏览器里不拦、不 preventDefault
        self.assertIn("if(!APP||(e.button!==3&&e.button!==4))return", keys.JS)  # 鼠标侧键同理

    def test_no_trigger_while_typing(self):
        self.assertIn("id==='help'&&typing(t)", keys.JS)
        self.assertIn("else if(typing(t)){if(window.tnEsc&&window.tnEsc(e))return;e.stopImmediatePropagation();t.blur()}", keys.JS)  # Esc 只失焦；会话页输入框先问 tnEsc
        self.assertNotIn('.value=""', keys.JS)  # 不清空输入

    @unittest.skipUnless(shutil.which("node"), "没有 node")
    def test_composing_escape_keeps_focus_outside_session_page(self):
        script = r'''
var window={},navigator={userAgent:""},self={},top=self,document={getElementById:function(){return null}},events={},blurs=0;
function addEventListener(k,fn){events[k]=fn}
''' + keys.JS.removeprefix("<script>").removesuffix("</script>") + r'''
var input={tagName:"TEXTAREA",blur:function(){blurs++}};
events.keydown({key:"Escape",target:input,keyCode:229,stopImmediatePropagation:function(){}});
events.keydown({key:"Escape",target:input,isComposing:true,stopImmediatePropagation:function(){}});
console.log(JSON.stringify(blurs));
'''
        result = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), 0)

    def test_messages_check_origin_and_source(self):
        self.assertIn("e.origin!==location.origin", keys.JS)
        self.assertIn("e.source===f.contentWindow", keys.JS)
        self.assertIn("e.source===parent", keys.JS)

    def test_parent_accepts_keys_from_known_frames(self):
        source = keys.JS.removeprefix("<script>").removesuffix("</script>")
        script = """
const assert=require("node:assert/strict"),events={},self={},top=self,window={},navigator={userAgent:""};
const location={origin:"https://tower.test"},frames={".sp-f":{contentWindow:{}},"#st-chat-frame":{contentWindow:{}},"#st-bk-frame":{contentWindow:{}},"#st-hc-frame":{contentWindow:{}}};
let count=0; const history={back(){count++}};
function addEventListener(k,f){events[k]=f}
const document={querySelector:s=>frames[s],querySelectorAll:s=>s.split(",").map(k=>frames[k.trim()]).filter(Boolean)};
""" + source + """
function send(source,origin=location.origin){events.message({source,origin,data:{type:"tn-key",id:"back"}})}
send(frames[".sp-f"].contentWindow);send(frames["#st-chat-frame"].contentWindow);
send(frames["#st-bk-frame"].contentWindow);send(frames["#st-hc-frame"].contentWindow);assert.equal(count,4);send({});send(frames["#st-chat-frame"].contentWindow,"null");assert.equal(count,4);
"""
        result = subprocess.run(["node"], input=script, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_only_parent_can_insert_in_embedded_input(self):
        script = r"""
const assert=require("node:assert/strict"),vm=require("node:vm");
function exercise(embedded) {
  let handler, inserted=[], effects=[];
  const field={selectionStart:1,selectionEnd:3,
    setRangeText(...args){inserted.push(args)},dispatchEvent(e){effects.push(e.type)},focus(){effects.push("focus")}};
  const parent={},self={},origin="https://tower.test";
  const env={window:{},document:{querySelector:()=>field},navigator:{userAgent:""},Event,
    self,top:embedded?parent:self,parent,location:{origin},
    addEventListener(k,f){if(k==="message")handler=f}};
  vm.runInNewContext(SOURCE,env);
  const event={origin,source:parent,data:{type:"tn-insert",text:"/review "}};
  for(const bad of [{origin:"null"},{source:{}},{data:{type:"tn-insert",text:1}}]) handler({...event,...bad});
  assert.equal(inserted.length,0);
  handler(event);
  assert.deepEqual(inserted,embedded?[["/review ",1,3,"end"]]:[]);
  assert.deepEqual(effects,embedded?["input","focus"]:[]);
}
exercise(false); exercise(true);
"""
        source = keys.JS.removeprefix("<script>").removesuffix("</script>")
        result = subprocess.run(["node"], input="const SOURCE="+json.dumps(source)+";"+script,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_levels_match_settings(self):
        self.assertIn(str([p for p, _ in stg.LEVELS]).replace(" ", ""), keys.JS.replace(" ", ""))
        self.assertIn(f'K="{stg.KEY}"', keys.JS)

    def test_wired_into_nav_and_embed(self):
        self.assertIn("__tnKeys", mirror_nav.tabs("/"))
        self.assertIn(".tk-q", mirror_nav.CSS)
        self.assertIn("__tnKeys", embed.js())  # 非总管的内嵌页也带快捷键

    def test_session_switch_uses_pushstate_popstate(self):
        self.assertIn('history.pushState(st||null,"",url)', ctl.CTL_JS)  # 带来源标记：从列表点进来的会话可退回列表
        self.assertIn('addEventListener("popstate",function(){go(location.pathname+location.search,false,null)})', ctl.CTL_JS)
        self.assertIn("if(nav!==NAV)return;if(old&&!(e===\"gone\"&&calm(old.pid)))busy(false);else location.href=url", ctl.CTL_JS)  # 当前导航出错才整页刷新；已秒显旧首包时只收加载条，会话已关才走整页


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("node"), "没有 node")
class QuickSubTest(unittest.TestCase):
    """折叠子会话只有 .subw[data-sub]，没有 a[data-pid] 行：快搜要能搜到并点它局部切换，不整页跳。"""

    def test_quick_lists_folded_children_and_picks_without_reload(self):
        source = keys.JS.removeprefix("<script>").removesuffix("</script>")
        script = r"""
Object.defineProperty(globalThis,"navigator",{value:{userAgent:"TowerApp/1.0"},configurable:true});
var window=globalThis,self=globalThis,top=globalThis,href="",clicked=[],listeners={};
var location={origin:"http://x",get href(){return href},set href(v){href=v}};
var localStorage={getItem:()=>"100",setItem(){}};
var history={back(){},forward(){}};
function addEventListener(k,f){listeners[k]=f}
function cls(){const s=new Set();return{add:c=>s.add(c),remove:(...a)=>a.forEach(x=>s.delete(x)),contains:c=>s.has(c),toggle:(c,on)=>on===undefined?(s.has(c)?s.delete(c):s.add(c)):(on?s.add(c):s.delete(c))}}
function el(tag){const e={tagName:String(tag).toUpperCase(),children:[],attrs:{},classList:cls(),dataset:{},listeners:{},value:"",
 setAttribute(k,v){this.attrs[k]=v},getAttribute(k){return this.attrs[k]===undefined?null:this.attrs[k]},removeAttribute(k){delete this.attrs[k]},
 addEventListener(k,f){(this.listeners[k]??=[]).push(f)},focus(){},scrollIntoView(){},
 get textContent(){return this._t||""},set textContent(v){this._t=v}};e.appendChild=function(c){this.children.push(c);return c};return e}
const body=el("body"),box=el("div"),q=el("input"),list=el("ul");
Object.defineProperty(box,"innerHTML",{set(v){box._h=v;box.children=[];if(v.indexOf("tk-q")>=0)box.children=[q,list]},get(){return box._h||""}});
box.querySelector=s=>s===".tk-q"?q:s===".tk-l"?list:null;
Object.defineProperty(list,"innerHTML",{set(){list.children=[]},get(){return ""}});
const rows=[{dataset:{pid:"w1:p2N4"},getAttribute:()=>"/s/w1",querySelector:sel=>sel===".nm"?{textContent:"#1 DS 审核"}:null,click(){clicked.push("w1:p2N4")}},
            {dataset:{pid:"w1:p9"},getAttribute:()=>"/s/w1p9",querySelector:sel=>sel===".nm"?{textContent:"#4 另"}:null,click(){clicked.push("w1:p9")}}];
const subEl={dataset:{sub:"w3J:p7X"},getAttribute:k=>k==="data-sub"?"w3J:p7X":k==="data-sub-name"?"#1 DS 审核":null,click(){clicked.push("w3J:p7X")}};
const document={body,createElement:t=>t==="div"?box:el(t),documentElement:{style:{setProperty(){}},dataset:{}},getElementById:()=>null,
 querySelector:()=>null,
 querySelectorAll(sel){if(sel.indexOf("a[data-pid]")>=0)return rows;if(sel.indexOf("subw[data-sub]")>=0)return [subEl];return []},
 addEventListener(){}};
const parsed={rows,subs:[subEl]};
function DOMParser(){}
DOMParser.prototype.parseFromString=function(){return {querySelectorAll(sel){
 if(sel.indexOf("subw[data-sub]")>=0)return parsed.subs;
 return parsed.rows;}}};
function fetch(){return Promise.resolve({text:()=>Promise.resolve("<html></html>")})}
window.fetch=fetch;
""" + source + r"""
tnKey("quick");
setTimeout(function(){
 const all=list.children.map(li=>li.textContent);
 const numbered=["4","#4"].map(value=>{q.value=value;q.listeners.input.forEach(fn=>fn());return list.children[0].textContent});
 q.value="p7X";(q.listeners.input||[]).forEach(f=>f());
 const names=list.children.map(li=>li.textContent);
 const hit=list.children.filter(li=>li.textContent.indexOf("DS 审核")>=0)[0];
 if(hit)hit.onclick();
 console.log(JSON.stringify({all,numbered,names,clicked,href}));
},30);
"""
        result = subprocess.run(["node"], input=script, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        got = json.loads(result.stdout)
        self.assertIn("#1 DS 审核 · p2N4", got["all"])  # 同名才带 pane 短号
        self.assertIn("#1 DS 审核 · p7X", got["all"])
        self.assertEqual(got['numbered'], ['#4 另', '#4 另'])
        self.assertEqual(got["names"], ["#1 DS 审核 · p7X"])  # 可按短号搜，且同名分得清
        self.assertEqual(got["clicked"], ["w3J:p7X"])  # 点它走 .subw[data-sub] 的局部切换
        self.assertEqual(got["href"], "")           # 不能走 location.href 整页跳

    def test_pick_child_uses_dom_sub_click_when_no_row(self):
        self.assertIn('.subw[data-sub]', keys.JS)
        self.assertIn('getAttribute("data-sub-name")', keys.JS)
