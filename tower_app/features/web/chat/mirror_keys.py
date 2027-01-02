"""mirror_keys.py — 镜像各页共用的键盘快捷键：⌘K 快速跳转、⌘⇧T 开关讲解页目录列、⌘+/-/0 调字号、? 快捷键表、Esc 逐层关；
⌘[ ⌘] 和鼠标侧键前进后退。会跟浏览器自己的快捷键打架的（⌘[ ⌘] ⌘K ⌘+ ⌘- ⌘0）只在 Tower.app 里拦（UA 含 TowerApp/，见 ios WebViewController），
浏览器里放行；Esc、? 浏览器里也生效。内嵌面板（iframe）里按键：字号键本页处理，其余转给父页（postMessage，父页校验 origin 和 source）。
入口跟 mirror_settings 一样：mirror_nav.tabs() 带 CSS+JS，内嵌会话页由 mirror_embed.js 带 JS。"""
import json
import tower_app.features.web.chat.keyboard_bindings as bindings
import tower_app.features.web.chat.mirror_ui_waitlist as waitlist
import tower_app.features.web.core.mirror_plugins as plugins

# (id, 键位文字, 说明, 只在 Tower.app)
KEYS = (
    ("back", "⌘ [", "后退", True), ("fwd", "⌘ ]", "前进", True),
    ("quick", "⌘ K", "快速跳转到某个会话（输编号或名字）", True),
    ("palette", "⌘ P / Ctrl P", "搜索会话、讲解页或当前产物并跳转", False),
    ("up", "⌘ +", "字号放大一档", True), ("dn", "⌘ -", "字号缩小一档", True), ("z", "⌘ 0", "字号恢复标准", True),
    ("browser", "⌘ ⇧ B", "会话页：开关右侧浏览器", True),
    ("toc", "⌘ ⇧ T", "展开/收起讲解页的目录列（读讲解页时）", True),
    ("jq", "⌥ ↑ / ⌥ ↓", "会话页：跳到上一问 / 下一问（输入框有草稿时不抢）", False),
    ("hubnav", "⌘ ← / ⌘ →", "会话页：切换左栏分类（全部 / 工作 / 个人 / 停放）", False),
    ("sessnav", "⌘ ↑ / ⌘ ↓", "会话页：按左栏顺序切上一个 / 下一个会话", False),
    ("wlj", "⌘ U", "直接跳转到当前推荐的待你指示会话", False),
    ("wlu", "⌘ ⇧ U", "打开待你指示列表，↑↓ 选、Enter 进、Tab 切全部/工作/个人、Esc 关", False),
    ("esc", "Esc", "逐层关弹层；在搜索等输入框里只失焦，不清空（会话页输入框见下一组）", False), ("help", "?", "显示这张表（输入时不触发）", False),
)
if not waitlist.ON:
    KEYS = tuple(k for k in KEYS if k[0] not in ("wlj", "wlu"))

# 会话页输入框里的键（跟终端 claude 一致）：(键位, 说明)；只展示，不在这里绑定
INPUT_KEYS = (
    ("Enter", "发送"), ("Shift Enter", "换行"),
    ("↑ / ↓", "翻上一条 / 下一条发过的话（光标在首行 / 末行时）"),
    ("/", "指令面板：输入筛选，↑↓ 选，Tab 补全；/model /clear /exit 发送前先确认"),
    ("Esc", "刚发出消息后：打断并把话放回输入框；先关 / 面板和确认框"),
    ("Esc Esc", "输入框空：打开 rewind 列表；有字：清空输入框（↑ 取回）"),
    ("⇧ Tab", "切换权限模式，输入框上方的小标签显示当前模式"),
    ("!", "以 ! 开头的消息网页不转发（终端会当 shell 命令）"),
)

CODEX_INPUT_KEYS = (
    ("Enter", "空闲时发送，运行中追加到当前轮次"), ("Shift Enter", "换行"),
    ("↑ / ↓", "翻本线程发过的消息"), ("/", "选择 Codex 自身技能，未知指令不会执行"),
    ("Esc", "空输入框且正在运行时请求停止，保留对话记录"),
    ("Esc Esc", "空输入框查看回退历史；有草稿时清空并可用 ↑ 取回"),
    ("⇧ Tab", "显式选择权限或计划模式；不推测当前配置"), ("!", "作为普通文本发送，不执行 shell"),
)

CSS = """.tk[hidden]{display:none}.tk{position:fixed;inset:0;z-index:2147483100;display:flex;justify-content:center;align-items:flex-start;padding-top:12vh;background:rgba(0,0,0,.4)}
.tk-p{width:min(560px,92vw);max-height:76vh;overflow:auto;border-radius:14px;background:var(--bg);color:var(--fg);border:1px solid var(--line);box-shadow:0 14px 44px rgba(0,0,0,.4);font-size:var(--fz)}
.tk-q{display:block;width:100%;box-sizing:border-box;padding:14px 16px;border:0;border-bottom:1px solid var(--line);background:none;color:var(--fg);font:inherit;outline:none}
.tk-l{list-style:none;margin:0;padding:6px}.tk-l li{display:flex;gap:10px;align-items:center;padding:9px 12px;border-radius:9px;cursor:pointer}
.tk-l li small{margin-left:auto;font-size:var(--fz-s);color:var(--mute);white-space:nowrap}.tk-l li[aria-selected=true]{background:var(--sel)}.tk-l li.no{color:var(--mute);cursor:default}
.tk-h{margin:0;padding:14px 18px 6px;font-size:var(--fz-h);font-weight:650}.tk-t{width:100%;border-collapse:collapse}
.tk-t td{padding:7px 18px;border-top:1px solid var(--line)}.tk-t td:first-child{white-space:nowrap}.tk-t kbd{font:600 var(--fz-s) var(--mono);padding:2px 7px;border-radius:6px;background:var(--sunk);border:1px solid var(--line)}
.tk-t td small{color:var(--faint);font-size:var(--fz-xs)}.tk-n{margin:0;padding:8px 18px 14px;font-size:var(--fz-s);color:var(--mute)}"""

_JS_HEAD = """<script>(function(){if(window.__tnKeys)return;window.__tnKeys=1;
"""
_JS_BODY = """
const bindings=window.towerKeys;
var KEYS=%s,IK=%s,CXIK=%s,APP=/Tower(App|Lite)\\//.test(navigator.userAgent),EMB=self!==top,LV=[90,100,115,130,145],K="tn-ui",$=function(i){return document.getElementById(i)};
function typing(t){return !!t&&(t.tagName==="INPUT"||t.tagName==="TEXTAREA"||t.tagName==="SELECT"||t.isContentEditable)}
function cur(){try{return +localStorage.getItem(K)||100}catch(e){return 100}}
function apply(v){var r=document.documentElement;r.style.setProperty("--ui",window.tnScale?window.tnScale(v):v/100);r.dataset.ui=v}
function ui(id){var i=LV.indexOf(cur());if(i<0)i=1;var v=id==="z"?100:LV[Math.max(0,Math.min(LV.length-1,i+(id==="up"?1:-1)))];apply(v);try{localStorage.setItem(K,v)}catch(e){}}
addEventListener("storage",function(e){if(e.key===K&&+e.newValue)apply(+e.newValue)});  // 父页改字号，内嵌 iframe 跟着
var box=null,mode="",items=[],ix=0,SRC=null;
function mk(){if(box)return;box=document.createElement("div");box.className="tk";box.hidden=true;box.id="tnKeys";
box.addEventListener("mousedown",function(e){if(e.target===box)shut()});document.body.appendChild(box)}
function shut(){if(box)box.hidden=true;mode=""}
function isOpen(){return !!box&&!box.hidden}
function help(){mk();if(isOpen()&&mode==="help"){shut();return}mode="help";
var codex=!!document.querySelector('#say[data-codex="1"]'),inputRow=function(k){return"<tr><td><kbd>"+(k[0]==='⇧ Tab'?bindings.label('mode'):k[0])+"</kbd></td><td>"+k[1]+"</td></tr>"};
box.innerHTML='<div class="tk-p" role="dialog" aria-label="快捷键"><h3 class="tk-h">快捷键</h3><table class="tk-t">'+bindings.rows.map(row=>[row.id,bindings.label(row.id),row.group+' · '+row.label,row.app]).concat(KEYS.filter(row=>row[0]==='esc')).map(function(k){return"<tr><td><kbd>"+k[1]+"</kbd></td><td>"+k[2]+(k[3]?" <small>仅 Tower.app</small>":"")+"</td></tr>"}).join("")+
'</table><h3 class="tk-h">'+(codex?'Codex 会话输入框':'会话输入框（跟终端 claude 一样）')+'</h3><table class="tk-t">'+(codex?CXIK.map(inputRow):IK.map(inputRow)).join("")+
'</table><p class="tk-n">'+(APP?"现在在 Tower.app 里，全部生效。":"现在在浏览器里：标「仅 Tower.app」的不拦截，交给浏览器自己处理。")+"</p></div>";box.hidden=false}
function side(){if(SRC&&Date.now()-SRC.t<30000)return Promise.resolve(SRC.a);
return fetch("/s",{credentials:"same-origin"}).then(function(r){return r.text()}).then(function(h){var d=new DOMParser().parseFromString(h,"text/html"),a=[].map.call(d.querySelectorAll(".side a[data-pid]"),function(x){
var n=x.querySelector(".nm");return{name:(n||x).textContent.trim(),href:x.getAttribute("href"),pid:x.dataset.pid}});
var seen={};a.forEach(function(x){if(x.pid)seen[x.pid]=1});
[].forEach.call(d.querySelectorAll(".subw[data-sub]"),function(w){var id=w.dataset.sub;if(!id||seen[id])return;seen[id]=1;
a.push({name:(w.getAttribute("data-sub-name")||id).trim(),href:"/s/"+encodeURIComponent(id),pid:id,sub:1})});
var cnt={};a.forEach(function(x){cnt[x.name]=(cnt[x.name]||0)+1});
a.forEach(function(x){if(cnt[x.name]>1)x.name+=" · "+String(x.pid).split(":").pop()});
SRC={t:Date.now(),a:a};return a}).catch(function(){return[]})}
function paintQ(){var l=box.querySelector(".tk-l");l.innerHTML="";if(!items.length){var n=document.createElement("li");n.className="no";n.textContent="没有匹配的会话";l.appendChild(n);return}
items.forEach(function(s,i){var li=document.createElement("li");li.setAttribute("role","option");li.setAttribute("aria-selected",i===ix?"true":"false");li.textContent=s.name;li.onclick=function(){pick(s)};l.appendChild(li)});
var c=l.children[ix];if(c&&c.scrollIntoView)c.scrollIntoView({block:"nearest"})}
function filt(all,q){q=q.trim().toLowerCase().replace(/^#/,"");if(!q)return all.slice(0,30);var num=/^\\d+$/.test(q);
return all.map(function(s){var t=s.name.toLowerCase(),p=num&&t.indexOf("#"+q+" ")===0?0:t.indexOf(q);return{s:s,p:p}}).filter(function(x){return x.p>=0}).sort(function(a,b){return a.p-b.p}).map(function(x){return x.s}).slice(0,30)}
function pick(s){shut();var w=[].filter.call(document.querySelectorAll(".side .subw[data-sub]"),function(x){return x.dataset.sub===s.pid})[0];if(w){w.click();return}
var a=[].filter.call(document.querySelectorAll(".side a[data-pid]"),function(x){return x.dataset.pid===s.pid})[0];if(a)a.click();else location.href=s.href}  // /s 页点现成的左栏链接，走不整页刷新的切换
function quick(){mk();if(isOpen()&&mode==="quick"){shut();return}mode="quick";
box.innerHTML='<div class="tk-p" role="dialog" aria-label="快速跳转"><input class="tk-q" placeholder="输入会话编号或名字，回车跳转" autocomplete="off" spellcheck="false"><ul class="tk-l" role="listbox"></ul></div>';box.hidden=false;
var q=box.querySelector(".tk-q"),all=[];ix=0;items=[];function re(){items=filt(all,q.value);ix=0;paintQ()}
q.addEventListener("input",re);q.addEventListener("keydown",function(e){if(e.key==="ArrowDown"||e.key==="ArrowUp"){e.preventDefault();if(items.length){ix=(ix+(e.key==="ArrowDown"?1:items.length-1))%%items.length;paintQ()}}
else if(e.key==="Enter"){e.preventDefault();if(items[ix])pick(items[ix])}});q.focus();side().then(function(a){all=a;if(mode==="quick")re()})}
function run(id){if(EMB&&id!=="up"&&id!=="dn"&&id!=="z"){try{parent.postMessage({type:"tn-key",id:id},location.origin)}catch(e){}return}
if(id==="back")history.back();else if(id==="fwd")history.forward();else if(id==="quick")quick();else if(id==="help")help();
else if(id==="browser"){if(window.tnBrowser)window.tnBrowser()}
else if(id==="toc"){if(window.tnToc)window.tnToc()}else ui(id)}
window.tnKey=run;
function sidebarNav(e,key){
var side=$("sidelist"),field=e.target;
if(!side||isOpen()||e.defaultPrevented||(field&&field.selectionStart!==field.selectionEnd))return;
var selection=window.getSelection&&window.getSelection();if(selection&&!selection.isCollapsed)return;
var hubs=key==="ArrowUp"||key==="ArrowDown",back=key==="ArrowUp"||key==="ArrowLeft";
var rows=hubs?Array.from(side.querySelectorAll("[data-hub-tab]")):
Array.from(side.querySelectorAll(".pr>a[data-pid]")).filter(function(row){return row.offsetParent!==null});
var current=rows.findIndex(function(row){return hubs?row.getAttribute("aria-selected")==="true":row.classList.contains("sel")||row.querySelector(".subw.subsel")});
if(!rows.length||(rows.length===1&&current===0))return;
var next=current<0?(back?rows.length-1:0):(current+(back?-1:1)+rows.length)%%rows.length;
e.preventDefault();e.stopImmediatePropagation();rows[next].click();
if(!hubs)rows[next].scrollIntoView({block:"nearest"})}
const directions={hubUp:'ArrowUp',hubDown:'ArrowDown',sessLeft:'ArrowLeft',sessRight:'ArrowRight'};
const pluginClicks=__PLUGIN_CLICKS__;
function localAction(id){
 if(id==='focus')return document.querySelector('#say textarea')?.focus();
 if(id==='reload')return location.reload();
 const selectors={terminal:'.head .acts>.macbtn',fold:'#fdl'};
 if(id in pluginClicks){const [sel,skip]=pluginClicks[id];if(skip&&document.documentElement.dataset[skip])return;document.querySelector(sel)?.click();return}
 document.querySelector(selectors[id])?.click()}
addEventListener("keydown",function(e){if(e.isComposing||e.keyCode===229){if(e.key==="Escape"&&window.tnEsc)window.tnEsc(e);return}var k=e.key,t=e.target;
var id=bindings.action(e);if(directions[id])return sidebarNav(e,directions[id]);
if(k==="Escape"){if(isOpen()){e.preventDefault();e.stopImmediatePropagation();shut()}else if(typing(t)){if(window.tnEsc&&window.tnEsc(e))return;e.stopImmediatePropagation();t.blur()}return}  // 输入框里 Esc 只失焦，不清空
if(!id||id==='help'&&typing(t))return;
if(['focus','terminal','fold','reload'].includes(id)||id in pluginClicks){
 if(id==='reload'&&!APP)return;e.preventDefault();if(!e.repeat)localAction(id);return}
if(id==='palette'||!KEYS.some(row=>row[0]===id)||id==='wlj'||id==='wlu')return;
var only=KEYS.find(row=>row[0]===id)[3];if(only&&!APP)return;e.preventDefault();run(id)},true);
addEventListener("mouseup",function(e){if(!APP||(e.button!==3&&e.button!==4))return;e.preventDefault();run(e.button===3?"back":"fwd")});
addEventListener("message",function(e){if(e.origin!==location.origin)return;var d=e.data||{};
if(d.type==="tn-key"){var frames=document.querySelectorAll(".sp-f,.fp-f,#st-chat-frame,#st-bk-frame,#st-hc-frame");
if(Array.from(frames).some(function(f){return e.source===f.contentWindow})&&KEYS.some(function(k){return k[0]===d.id}))run(d.id)}
else if(d.type==="tn-insert"&&EMB&&e.source===parent&&typeof d.text==="string"){
var field=document.querySelector("#say textarea");if(!field||field.disabled||field.readOnly)return;
var canSend=d.send===true&&!field.value.trim();
field.setRangeText(d.text,field.selectionStart||0,field.selectionEnd||0,"end");
field.dispatchEvent(new Event("input",{bubbles:true}));field.focus();
if(canSend){var form=field.form||field.closest("form");if(form){if(form.requestSubmit)form.requestSubmit();else form.dispatchEvent(new Event("submit",{bubbles:true,cancelable:true}))}}}
})})()</script>""" % (json.dumps(KEYS, ensure_ascii=False), json.dumps(INPUT_KEYS, ensure_ascii=False), json.dumps(CODEX_INPUT_KEYS, ensure_ascii=False))
_js_cache = {}


def js():
    """快捷键脚本，合并开着的插件提供的快捷键组与点击动作，按开着的插件组合缓存。"""
    key = plugins.active_key()
    if key not in _js_cache:
        clicks = {}
        for one in bindings.plugin_groups():
            for item in one["items"]:
                if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("click"), str):
                    clicks[item["id"]] = [item["click"], item.get("skip_if_attr", "")]
        _js_cache[key] = _JS_HEAD + bindings.runtime() + _JS_BODY.replace("__PLUGIN_CLICKS__", json.dumps(clicks, ensure_ascii=False))
    return _js_cache[key]


def __getattr__(name):
    if name == "JS":
        return js()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
