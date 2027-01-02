"""side_embed.py — 功能页装进会话页右侧格子时的样子：`?embed=1` 且是下面这几页才算。

只留内容：不出导航、设置、机器状态轮询、提醒和 Bark 运行时，允许同源嵌入，版式按格子实际宽度走。
标记在每个请求开头记下（一个请求一条线程），导航、设置注入、统一回包处各自来问，各页的函数不用改。
其他路径带 embed=1（会话页、访客分享）与这里无关；这几页不带标记时输出一字不变。
格子本体见 chat/mirror_ui_sidepane.py，两边通过 window.tnSide 说话。"""
import json
import re
from contextvars import ContextVar
from urllib.parse import parse_qs

from tower_app.features.web.core.mirror_plugins import EMBED_FRAMES, EMBED_PAGES, EMBED_SUBPAGES

PATHS = frozenset(("/todo", *EMBED_PAGES, *EMBED_SUBPAGES))
_on = ContextVar("side_embed", default=False)

CSS = """html,body{background:var(--bg)!important}body{margin-left:0!important}body.tn-pad{padding-bottom:0!important}
body::before,body::after{display:none!important}
.bar:has(>.ttl),.qh{display:none!important}  /* 标题和刷新钮在格子顶栏上 */
.bar{left:0!important}main.ts{left:0!important;bottom:0!important}.bar:has(>.ttl)+main.ts{top:0!important}
.bar:has(>.ttl)+main.ts::before{content:"正在打开…";position:absolute;inset:96px 0 auto;text-align:center;font-size:var(--fz-s);color:var(--faint)}.bar:has(>.ttl)+main.ts iframe{position:relative;background:none}  /* 任务中控是外部网站，头一次要等几秒 */
.cr{padding-top:16px!important}
.sbar{padding-right:2px!important}.sback,.snav>*{white-space:nowrap}  /* 睡眠页：手机上给右上角浮着的按钮留的空，这里用不着 */
.st-back{visibility:hidden}  /* 管家的「‹」回会话：格子自己有关闭钮 */
@media(min-width:900px){.wrap{height:100dvh!important}}.od{padding-top:0!important}.od-bar{top:0!important}.od-chat{top:0!important;bottom:0!important}.od-sw [data-side=talk]{display:none}"""

# 页内自己的后退：格子里往真的后退记录加东西，按一下后退会先退格子、再带走会话页。只记在这里，退完了才轮到真的。
# 一步要么是页面自己压的状态 s，要么是 # 跳转（记下原来的 # 和滚动位置）
PAST = r"""(function(){var past=[],back=history.back.bind(history),top=function(){return past.length&&past[past.length-1].s||null};
history.pushState=function(s){past.push({s:s})};history.replaceState=function(s){if(past.length)past[past.length-1].s=s};
Object.defineProperty(history,'state',{configurable:true,get:top});
history.jump=function(h){if(h!==location.hash)past.push({at:location.hash,y:scrollY});location.replace(h)};
history.back=function(){if(!past.length)return back();var e=past.pop();setTimeout(function(){
 if('at' in e){location.replace(e.at||'#');scrollTo(0,e.y)}else dispatchEvent(new PopStateEvent('popstate',{state:top()}))},0)}})();"""

# 公司页写到一半的批注：收起、刷新时存下，下次打开取回一次就删（留着的话，发出去以后再载入又会冒出来）
NOTES = r"""function notes(){return Array.prototype.slice.call(document.querySelectorAll('.cn-form'))}
var gotNotes=false;
function keepNotes(){var d={},n=notes();if(gotNotes&&n.length)try{n.forEach(function(f){var v=f.querySelector('textarea').value;if(v)d[f.dataset.company]=v});sessionStorage.setItem('mirror-draft:/c',JSON.stringify(d))}catch(e){}}
function backNotes(){gotNotes=true;var n=notes();if(n.length)try{var d=JSON.parse(sessionStorage.getItem('mirror-draft:/c')||'{}');sessionStorage.removeItem('mirror-draft:/c');
n.forEach(function(f){var t=f.querySelector('textarea'),v=d[f.dataset.company];if(v&&!t.value){t.value=v;t.dispatchEvent(new Event('input',{bubbles:true}))}})}catch(e){}}"""

BRIDGE = (r"""(function(){
var W=window,host=W.parent;if(host===W||!host.tnSide)return;
W.__towerReminders=true;  // 到点提醒由外层弹，这里不再轮询
"""+PAST+r"""
addEventListener('DOMContentLoaded',function(){requestAnimationFrame(function(){requestAnimationFrame(function(){host.tnSide.ready(W)})})});  // 画出来了：外层撤掉盖着的旧页
if(/TowerApp\//.test(navigator.userAgent))W.tnCopy=function(t){return host.tnCopy(t)};  // App 只认外层发来的复制
W.tnBadge=function(k,n,own){if(host.tnBadge)host.tnBadge(k,n,own)};
var SHEETS='dialog[open],[role=dialog],[role=alertdialog],[role=menu],.rm-overlay,.ip-dlg,.lb,.zm,.cr-chat',busy=false;
function sheet(d){return Array.prototype.some.call((d||document).querySelectorAll(SHEETS),function(x){return x.checkVisibility({visibilityProperty:true})})}
addEventListener('keydown',function(e){
 if(e.key==='Escape')busy=sheet();  // 先记下按键这一刻有没有弹层：弹层自己会关，格子留着
 else if((e.metaKey||e.ctrlKey)&&/^Arrow/.test(e.key)&&!/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)&&host.tnSide.arrow(e)){e.preventDefault();e.stopImmediatePropagation()}
},true);
function esc(e){if(e.key!=='Escape'||busy||e.repeat||e.defaultPrevented||e.isComposing||e.keyCode===229)return;e.preventDefault();host.tnSide.esc()}
addEventListener('keydown',esc);
document.addEventListener('load',function(e){  // 讲解页正文是再套的一层，按键传不出来：每次载入补挂；正文里放大的图、查找框自己吃 Esc
 if(e.target.tagName!=='IFRAME')return;try{var w=e.target.contentWindow,d=w.document;
 w.addEventListener('keydown',function(e){if(e.key==='Escape')busy=sheet()||sheet(d)||/^(INPUT|TEXTAREA|SELECT)$/.test((d.activeElement||{}).tagName)},true);w.addEventListener('keydown',esc)}catch(x){}
},true);
var SUB_FRAMES=__SUB_FRAMES__;
addEventListener('message',function(e){  // 插件沙盒内嵌子页的按键由它自己递出来；外站那层递的不认
 if(e.data==='tower-esc'&&Array.prototype.some.call(document.querySelectorAll('iframe'),function(f){var s=f.getAttribute('src')||'';return f.contentWindow===e.source&&SUB_FRAMES.some(function(p){return s===p||s.indexOf(p+'?')===0||s.indexOf(p+'/')===0})}))host.tnSide.esc()});
function raw(p){return /^\/(f|[a-z0-9-]+\/file|session-file)\//.test(p+'/')}  // 文件、图片：就在格子里看
if(W.navigation)navigation.addEventListener('navigate',function(e){  // 脚本里直接改地址的：会话页、没带标记的功能页装不进来，交给外层
 var d=e.destination,u=new URL(d.url);if(!e.cancelable||d.sameDocument||e.downloadRequest!=null||!/^(push|replace)$/.test(e.navigationType)||u.origin!==location.origin||u.searchParams.get('embed')==='1'||raw(u.pathname))return;
 e.preventDefault();host.tnSide.link(u.pathname+u.search+u.hash)});
addEventListener('click',function(e){
 if(e.defaultPrevented||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
 var a=e.target.closest&&e.target.closest('a[href]');if(!a||a.target==='_blank'||a.hasAttribute('download'))return;
 var u=new URL(a.href,location.href);if(u.origin!==location.origin||raw(u.pathname))return;
 if(u.pathname===location.pathname&&u.hash){if(u.search===location.search){e.preventDefault();history.jump(u.hash)}return}
 e.preventDefault();host.tnSide.link(u.pathname+u.search+u.hash)});
"""+NOTES+r"""
addEventListener('DOMContentLoaded',backNotes);addEventListener('pagehide',keepNotes);
W.tnSideBye=function(){  // 要卸掉了：让页面自己存草稿；待办输入框、公司批注的留给下次打开
 var a=document.activeElement,t=document.getElementById('ta');if(a&&a.blur)a.blur();
 if(t&&t.value)try{sessionStorage.setItem('mirror-draft:/todo',t.value)}catch(e){}
 keepNotes()};
})()""").replace("__SUB_FRAMES__", json.dumps((*EMBED_SUBPAGES, *EMBED_FRAMES)))


def mark(path, query):
    """每个请求开头调一次。"""
    _on.set(path in PATHS and parse_qs(query).get("embed") == ["1"])


def on():
    return _on.get()


def wrap(page):
    """桥接脚本要赶在页面自己的脚本前面，样式要压在页面样式后面。"""
    page = re.sub(r"<head\b[^>]*>", lambda m: f"{m[0]}<script>{BRIDGE}</script>", page, count=1, flags=re.I)
    return page.replace("</head>", f"<style>{CSS}</style></head>", 1)


def csp(value):
    return value.replace("frame-ancestors 'none'", "frame-ancestors 'self'")
