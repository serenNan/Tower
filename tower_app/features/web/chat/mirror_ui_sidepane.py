"""mirror_ui_sidepane.py — 会话页右侧的功能格：电脑上点竖条里的 额度 / 接单 / 问题记录 / 待办 / 讲解页 / 公司 / 台账 / 雷达 / 管家 / 运营 / 任务中控，在对话右边打开，不离开会话。语音要占麦克风，仍整页打开。

只在会话界面、宽屏横屏时接管普通点击；Cmd/Ctrl/Shift/Alt 点、手机、竖屏照旧整页打开。再点同一个入口就关掉。
结构：.wrap 里 #main 的兄弟节点 aside.sidepane 占位，里面 .sp-in 绝对定位装标题栏和 iframe；放大只挪 .sp-in 的左边，
对话不重排、iframe 不重载。格子开着时原来的右栏让位。对话留不下 460 时不占位、直接盖住对话，不硬挤。
Esc 第一下只关格子，绝不打断会话：回复框里的走 window.tnEsc 链（这里包在最外层），别处的在 window 捕获阶段先接住；
按住不放的重复键也一并吞掉。上面还有别的弹层时让它们先关。
每次换页都新建 iframe（改 src 会往后退记录里加东西）；旧的先盖着，新的画出来或等满 2 秒才撤，不闪白、也不露「正在打开」。鼠标移到入口上就先把页面取好。
关掉、切会话即卸载。内嵌页那边见 core/side_embed.py。
也能放会话（tnSide.open("/s/<pane>?embed=1", 名字)）：手机盖满全屏、按返回先关它；内置浏览器开着、会话浮出去时不收，盖住对话。
框里的会话自己认出外层（文末 inner）：点链接交给外层照原来的方式开，Esc 只关格子、不停那边的活。
CSS / JS 并进 mirror_sessions_ui（共用 $ / P / mounts / rwOn / inC / inOpen）。"""

import json

from tower_app.features.web.core import mirror_icons as icons
from tower_app.features.web.core.mirror_plugins import ALL, EMBED_PAGES, WARM

_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">%s</svg>'
GROW = _SVG % '<path d="M15 3h6v6M21 3l-7 7M9 21H3v-6M3 21l7-7"/>'
SHRINK = _SVG % '<path d="M4 14h6v6M10 14l-7 7M20 10h-6V4M14 10l7-7"/>'
AGAIN = _SVG % '<path d="M20 11a8 8 0 1 0-2.3 6.7M20 5v6h-6"/>'
SHUT = _SVG % '<path d="M18 6 6 18M6 6l12 12"/>'

CSS = """.sidepane{display:none}.sp-in{z-index:36}
@media (min-width:900px) and (orientation:landscape){.sidepane{display:block;flex:none;width:var(--sp-w,420px)}}
.sp-in{position:absolute;top:0;right:0;bottom:0;width:var(--sp-w,420px);display:flex;flex-direction:column;background:var(--bg);border-left:1px solid var(--line)}
body.spx .sp-in{left:var(--sp-l,0px);width:auto}body.spt .sidepane{width:0}
.sp-h{flex:none;box-sizing:border-box;display:flex;align-items:center;gap:4px;min-height:46px;padding:6px 10px 6px 16px;border-bottom:1px solid var(--line)}
.sp-h b{flex:1;min-width:0;font-size:var(--fz);font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sp-h button{flex:none;display:grid;place-items:center;width:32px;height:32px;padding:0;border:0;border-radius:8px;background:none;color:var(--faint);cursor:pointer}
.sp-h button:hover{background:var(--sunk);color:var(--fg)}.sp-h button:focus-visible{outline:2px solid var(--acc);outline-offset:-2px}
.sp-h svg{width:18px;height:18px}
.sp-ses .sp-h :is(.sp-at,.sp-go){display:inline-flex;align-items:center;gap:5px;width:auto;height:30px;padding:0 10px;border:1px solid var(--line);background:var(--card);color:var(--fg);font:500 13px var(--sans)}.sp-ses .sp-h :is(.sp-at,.sp-go):hover{background:var(--sel)}
.sp-at svg,.sp-bk svg{fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}.sp-h .sp-at svg{width:14px;height:14px}
body.spm .sidepane{display:block}body.spm .sp-in{position:fixed;inset:0;width:auto;border:0;z-index:58}body.spm .sp-h{padding:calc(env(safe-area-inset-top) + 3px) 8px 3px 4px}
body.spm .sp-h button{width:40px;height:40px}body.spm .sp-h .sp-bk{display:grid}body.spm .sp-h .sp-at{width:auto;height:40px}body.spm .sp-h :is(.sp-go,.sp-g,.sp-s,.sp-x),body.spm .sp-rz{display:none}
html:has(>body.spm)>tower-voice{visibility:hidden}.sp-h button[hidden],.sp-h .sp-s,.sp-h :is(.sp-at,.sp-go,.sp-bk),body.spx .sp-h .sp-g{display:none}body.spx .sp-h .sp-s{display:grid}body.spt .sp-h .sp-s{display:none}
.sp-b{position:relative;flex:1;min-height:0;isolation:isolate}.sp-b iframe{position:absolute;inset:0;width:100%;height:100%;border:0;background:none}.sp-f{z-index:2}.sp-o{z-index:1;pointer-events:none}.sp-w{opacity:0;pointer-events:none}.sp-k{display:none}
@media (prefers-reduced-motion:no-preference){.sp-in{animation:sp-in .16s ease-out}@keyframes sp-in{from{opacity:0}}.sp-b{animation:sp-b .18s ease-out}@keyframes sp-b{from{transform:translateX(14px)}}}
.sp-in::after{content:"正在打开…";position:absolute;z-index:-1;inset:96px 0 auto;text-align:center;font-size:var(--fz-s);color:var(--faint);animation:sp-w 1s .8s backwards}@keyframes sp-w{from{opacity:0}}  /* 垫在网页底下，网页一出来就盖住；快的时候不露 */
.sp-rz{position:absolute;z-index:1;top:0;bottom:0;left:-5px;width:10px;cursor:col-resize;touch-action:none}body.spx .sp-rz{display:none}
.sp-rz:hover,.sp-rz:focus-visible,body.spdrag .sp-rz{outline:0;background:linear-gradient(90deg,transparent 4px,var(--faint) 4px,var(--faint) 6px,transparent 6px)}
body.spdrag{user-select:none;-webkit-user-select:none}body.spdrag iframe{pointer-events:none}
body.spo #rail,body.spo .main>.rrz{display:none}body.spo .main.railon{padding-right:0}body.spo .main.railon .sht{right:0}body.spo .main.railon .latest{left:50%}
body.spo .wlg[data-at="float"]{right:calc(var(--sp-w,420px) + 12px)}body.spx .wlg[data-at="float"],body.spx .tn-pomo[data-host="float"]{display:none}  /* 没选会话时铃铛、番茄钟浮在右上角，别压住格子的按钮；番茄钟自己跟着铃铛排 */
.tn a[data-side]{background:var(--line);color:var(--fg)}"""

JS = r"""
(function(){var box=null;
// 上面有没有别的弹层。只认看得见的：设置、开新会话、机器状态这些面板平时也在页面里，不能用 rwOverlayOpen
var LAYERS="dialog[open],[role=dialog],[role=alertdialog],[role=menu],.tk,#cfm,.lb,.mmbox,.mdbox,.lt-menu,.qd,.qnav-open,.tbctx,.pdpop,.tn-pomo-pop,.notify-menu,details.menu[open]";
function above(){if(rwOn||inC&&!inC.hidden||inOpen()||/(^| )(sheet|gsopen|matopen)( |$)/.test(document.body.className))return true;
return Array.prototype.some.call(document.querySelectorAll(LAYERS),function(x){return !(box&&box.contains(x))&&rwSee(x)})}
// 自己就是右格里的那条会话：网址、讲解页、别的会话都交给外层开，不在框里跳；Esc 只关格子
function inner(){var host=null;try{host=window.parent.tnSide;if(!host||!host.owns||!host.owns(self))return}catch(e){return}
function esc(e){if(e.key!=="Escape"||e.isComposing||e.keyCode===229||!e.repeat&&above())return false;e.preventDefault();e.stopImmediatePropagation();if(!e.repeat)host.esc();return true}  // host.esc 会把按住不放的后续几下也吞掉，免得焦点回到外层后停掉那边
var esc0=window.tnEsc;window.tnEsc=function(e){return esc(e)||(esc0?esc0(e):false)};
window.addEventListener("keydown",function(e){if(!/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName||""))esc(e)},true);
window.addEventListener("click",function(e){var t=e.target;if(!t.closest||e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
var w=t.closest(".peer .who[data-from]"),p=w&&w.closest(".peer").querySelector(".pp"),a=w?null:t.closest(".chat a[href]");
if(w?!p||!p.textContent.trim():!a||/^(#|javascript:)/.test(a.getAttribute("href"))||a.querySelector("img"))return;
e.preventDefault();e.stopImmediatePropagation();if(w)host.link("/s/"+encodeURIComponent(p.textContent.trim()));else host.tap(a)},true)}
if(self!==top)return inner();
if(document.body.classList.contains("emb")||!document.querySelector(".wrap"))return;
var ON={},KW="tower-sidepane-w",KO="tower-sidepane",MIN=360,MAX=720,CHAT=460;
var cur="",owner="",ses=null,lay=false,big=false,want=0,held=false,via=null,watch=null,tried=false,late=0,swap=0,hover=0,warm={},pool={},pk=[],PMAX=4;
function wide(){var c=document.documentElement.classList;return matchMedia("(min-width:900px) and (orientation:landscape)").matches&&!c.contains("mac-browser-open")&&!c.contains("mac-session-float")}
function phone(){return !matchMedia("(min-width:900px) and (orientation:landscape)").matches}
function wrap(){return document.querySelector(".wrap")}
function left(){var s=document.querySelector(".wrap>.side");return s&&!document.body.classList.contains("nofl")?s.offsetWidth:0}
function room(){return wrap().clientWidth-left()-CHAT}
function set(k,on){if(document.body.classList.contains(k)!==on)document.body.classList.toggle(k,on)}
function said(){document.dispatchEvent(new Event("tn-side"))}  // 右边开着哪条会话变了
function fit(){if(!box)return;var full=!!ses&&phone();set("spm",full);
if(full){["spt","spx"].forEach(function(k){set(k,false)});$("main").inert=true;if(!lay&&window.tnLayer){lay=true;window.tnLayer.push(function(){lay=false;close()})}return}
if(lay){lay=false;window.tnLayer.pop()}var r=room(),tight=r<MIN,w=Math.round(Math.max(MIN,Math.min(want||420,MAX,r)));
document.body.style.setProperty("--sp-w",w+"px");wrap().style.setProperty("--sp-l",left()+"px");
set("spt",tight);set("spx",big||tight);$("main").inert=big||tight;var h=$("main").querySelector(".head");if(h&&h.offsetHeight)box.querySelector(".sp-h").style.minHeight=h.offsetHeight+"px";
if(!wide()&&!ses){var v=via;close();if(v&&Date.now()-v.t<5000)whole(v.u)}}
// 右边开不了：整页打开（core/mirror_ui_dock.py 的 HOME 认 whole，不再转回来）
function whole(url){var u=new URL(url,location.href);if(document.documentElement.dataset.dock!==undefined)u.searchParams.set("whole","1");location.href=u}
function mark(){document.body.dataset.spAt=cur;document.querySelectorAll(".tn a[href]").forEach(function(a){if(cur&&a.getAttribute("href")===cur)a.dataset.side="1";else delete a.dataset.side})}
function keep(url){try{if(url)sessionStorage.setItem(KO,JSON.stringify({p:P,u:url,b:big,n:ses?ses.name:""}));else sessionStorage.removeItem(KO)}catch(e){}}
function frame(){return box&&box.querySelector(".sp-f")}
function again(){try{return frame().contentDocument.querySelector("#qrf,#ip-refresh")}catch(e){return null}}  // 页面自己的刷新钮，藏在里面由顶栏代按
function bye(t){var f=t||frame();if(f)try{f.contentWindow.tnSideBye()}catch(e){}}
function build(){box=document.createElement("aside");box.className="sidepane";
box.innerHTML='<div class="sp-in"><div class="sp-rz" role="separator" aria-orientation="vertical" aria-label="拖动调整宽度" title="左右拖动调整宽度，双击恢复" tabindex="0"></div><div class="sp-h"><button type="button" class="sp-bk" aria-label="返回">__BACK__</button><b></b><button type="button" class="sp-at" title="把它的名字放进回复框">__AT__引用</button><button type="button" class="sp-go" title="切到这个会话">切过去</button><button type="button" class="sp-r" aria-label="刷新" title="刷新" hidden>__AGAIN__</button><button type="button" class="sp-g" aria-label="放大" title="放大">__GROW__</button><button type="button" class="sp-s" aria-label="还原" title="还原">__SHRINK__</button><button type="button" class="sp-x" aria-label="关闭" title="关闭（Esc）">__SHUT__</button></div><div class="sp-b"></div></div>';
$("main").after(box);
box.addEventListener("click",function(e){var b=e.target.closest("button");if(!b)return;if(b.className==="sp-x"||b.className==="sp-bk")close(true);else if(b.className==="sp-at")cite();else if(b.className==="sp-go")link("/s/"+encodeURIComponent(ses.pane));else if(b.className==="sp-r"){var r=again();if(r)r.click()}else zoom(b.className==="sp-g")});
drag(box.querySelector(".sp-rz"));
if(window.ResizeObserver){watch=new ResizeObserver(fit);watch.observe(wrap());var s=document.querySelector(".wrap>.side");if(s)watch.observe(s)}}
function store(){try{if(want)localStorage.setItem(KW,want);else localStorage.removeItem(KW)}catch(e){}}
function drag(h){var at=null;
h.addEventListener("pointerdown",function(e){if(e.button||!e.isPrimary)return;e.preventDefault();at={x:e.clientX,w:box.offsetWidth};h.setPointerCapture(e.pointerId);document.body.classList.add("spdrag")});
h.addEventListener("pointermove",function(e){if(!at)return;want=Math.max(MIN,Math.min(at.w+at.x-e.clientX,MAX,room()));at.m=1;fit()});
function end(){if(!at)return;document.body.classList.remove("spdrag");if(at.m){want=box.offsetWidth;store()}at=null}
["pointerup","pointercancel","lostpointercapture"].forEach(function(n){h.addEventListener(n,end)});
h.addEventListener("dblclick",function(){want=0;store();fit()});
h.addEventListener("keydown",function(e){if(e.key!=="ArrowLeft"&&e.key!=="ArrowRight"||e.metaKey||e.ctrlKey)return;e.preventDefault();want=Math.max(MIN,Math.min(box.offsetWidth+(e.key==="ArrowLeft"?16:-16),MAX,room()));store();fit()})}
function reseat(){window.dispatchEvent(new Event("resize"))}  // 顶栏的空处变了，语音小球跟着换地方
function zoom(on){big=on;fit();reseat();
try{var s=JSON.parse(sessionStorage.getItem(KO));keep(s.u)}catch(e){}}
__WARM__.split(" ").forEach(function(n){if(n)ON["/"+n]="warm"});  // 有 5 秒缓存：先取了用得上
__COLD__.split(" ").forEach(function(n){if(n)ON["/"+n]="cold"});
function has(p){return ON[p]&&document.querySelector('.tn a[href="'+p+'"]')}  // 左边没有这个入口（业务开关关掉了）就不在格子里开，也不恢复上次的
function poolDrop(f){var k=f&&f.dataset&&f.dataset.spKey;if(!k||pool[k]!==f)return;delete pool[k];pk=pk.filter(function(x){return x!==k})}
function poolPut(k,f){if(!k||!f)return;pk=pk.filter(function(x){return x!==k});pk.push(k);pool[k]=f;while(pk.length>PMAX){var drop=pk.shift(),df=pool[drop];delete pool[drop];if(df&&df!==frame()){try{df.contentWindow.tnSideBye()}catch(e){}df.remove()}}}
function parkOverlays(keepEl){if(!box)return;box.querySelectorAll(".sp-o").forEach(function(o){if(o===keepEl)return;if(o.dataset.spWarm==="1"&&pool[o.dataset.spKey]===o){o.className="sp-k";o.inert=true}else{poolDrop(o);o.remove()}})}
function cover(old){if(!old)return;if(old.dataset.spWarm==="1"&&!old.classList.contains("sp-w")){old.className="sp-o";old.inert=true;poolPut(old.dataset.spKey,old);parkOverlays(old);return}
poolDrop(old);bye(old);if(old.classList.contains("sp-w"))old.remove();else{old.className="sp-o";old.inert=true;parkOverlays(old)}}  // 连着换：还没画出来的那页直接扔，盖着的一直是最后看见的
// 在右边开一条会话；已经开着的就是它：只让它停到另一封来信的原句
function session(url,name){var u=new URL(url,location.href),q=u.searchParams,pane=decodeURIComponent(u.pathname.slice(3));if(!pane||pane===P)return false;
if(ses&&ses.pane===pane&&box){try{if(q.get("mail"))frame().contentWindow.tnLocate(q.get("from"),q.get("mail"))}catch(e){}return true}
if(window.tnDocPane&&tnDocPane.close)tnDocPane.close();
via=null;if(!box)build();cover(frame());ses={pane:pane,name:name||pane};box.classList.add("sp-ses");cur=u.pathname;owner=P;
var f=document.createElement("iframe");f.className="sp-f sp-w";f.title=ses.name;f.src=u.pathname+u.search;box.querySelector(".sp-r").hidden=true;
f.addEventListener("load",function(){if(box&&f===frame())requestAnimationFrame(function(){requestAnimationFrame(function(){if(f===frame())ready()})})});
box.querySelector(".sp-b").appendChild(f);clearTimeout(late);late=setTimeout(ready,2000);
box.setAttribute("aria-label",ses.name);box.querySelector("b").textContent=ses.name;set("spo",true);mark();fit();
if(!phone())keep(u.pathname+"?embed=1");reseat();said();return true}  // 刷新后接着开，但不再找一遍原句；手机上按返回就没了，不记
function cite(){var x=$("txt"),n=ses&&ses.name;if(!x||!n)return;if(phone())close();var at=x.selectionStart===undefined?x.value.length:x.selectionStart,pre=x.value.slice(0,at),tag=(pre&&!/\s$/.test(pre)?" ":"")+"@"+n+" ";
x.value=pre+tag+x.value.slice(at);x.dispatchEvent(new Event("input",{bubbles:true}));x.focus();x.setSelectionRange(at+tag.length,at+tag.length)}
// 框里点的链接：在外层的对话里照样点一次，讲解页、内置浏览器、外部浏览器各走各原来的路
function tap(a){var h=document.createElement("div");h.className="chat";h.style.display="none";h.innerHTML='<div class="in"></div>';h.firstChild.appendChild(document.importNode(a,true));document.body.appendChild(h);h.querySelector("a").click();h.remove()}
function open(url){var u=new URL(url,location.href),path=u.pathname==="/docs/r"?"/docs":(__SUB__[u.pathname]||u.pathname);if(!has(path)||!wide())return false;
if(window.tnDocPane&&tnDocPane.close)tnDocPane.close();
via=null;if(!box)build();if(ses){ses=null;box.classList.remove("sp-ses");said()}
var a=document.querySelector('.tn a[href="'+path+'"]'),s=a&&a.querySelector("span"),name=s?s.textContent:a?a.getAttribute("aria-label"):"",old=frame();
u.searchParams.set("embed","1");var key=u.pathname+u.search+u.hash,hit=ON[path]==="warm"&&pool[key];
if(hit&&hit.isConnected){clearTimeout(late);var seen=hit.className==="sp-o";if(old!==hit)cover(old);hit.className="sp-f";hit.inert=false;  // seen：新页还没出来就点回正看着的那页，不用再演
if(seen){clearTimeout(swap);parkOverlays(hit)}else if(old!==hit)show(hit);poolPut(key,hit);box.querySelector(".sp-r").hidden=!again();
box.setAttribute("aria-label",name);box.querySelector("b").textContent=name;cur=path;owner=P;set("spo",true);mark();fit();if(box)keep(url);reseat();return true}
cover(old);
var f=document.createElement("iframe");f.className="sp-f sp-w";f.title=name;f.dataset.spKey=key;if(ON[path]==="warm")f.dataset.spWarm="1";f.src=key;
box.querySelector(".sp-r").hidden=true;f.addEventListener("load",function(){if(!box||f!==frame())return;box.querySelector(".sp-r").hidden=!again();requestAnimationFrame(function(){requestAnimationFrame(function(){if(f===frame())ready()})})});  // 载完还没画：再等一帧，不然会空一下
box.querySelector(".sp-b").appendChild(f);if(ON[path]==="warm")poolPut(key,f);clearTimeout(late);late=setTimeout(ready,2000);
box.setAttribute("aria-label",name);box.querySelector("b").textContent=name;cur=path;owner=P;set("spo",true);mark();fit();if(box)keep(url);reseat();return true}
// 新页画好了（或等够了）：露出来，撤掉或藏起盖着的旧页。w 是来报信的那个窗口，已经被换掉的不算
function ready(w){var f=frame();if(!f||w&&f.contentWindow!==w)return;clearTimeout(late);if(!f.classList.contains("sp-w"))return;f.classList.remove("sp-w");show(f)}
// 新页叠在旧页上淡进来，演完才撤旧页；不演的时候当场撤
function show(f){clearTimeout(swap);if(window.tnSoft&&window.tnSoft(f))swap=setTimeout(function(){if(f===frame())parkOverlays(f)},320);else parkOverlays(f)}
function close(back,then){if(!box){if(then)then();return}clearTimeout(late);var inside=box.contains(document.activeElement);bye();Object.keys(pool).forEach(function(k){var pf=pool[k];if(pf&&pf!==frame()){try{pf.contentWindow.tnSideBye()}catch(e){}}});pool={};pk=[];if(watch)watch.disconnect();watch=null;box.remove();box=null;cur=owner="";big=false;via=null;var was=ses;ses=null;var had=lay;lay=false;
["spo","spx","spt","spm","spdrag"].forEach(function(k){set(k,false)});$("main").inert=false;keep("");mark();reseat();
if(was)said();if((back||inside)&&$("txt")&&!phone())$("txt").focus({preventScroll:true});
if(had)window.tnLayer.pop(then);else if(then)then()}  // 手机全屏那层占着一条后退记录：退完再去别处，不然地址和画面对不上
function link(url){var u=new URL(url,location.href);if(u.origin!==location.origin||open(url))return;if(u.pathname==="/s")return close(true);close(false,function(){
if(/^\/s\/[^\/]+$/.test(u.pathname)){if(decodeURIComponent(u.pathname.slice(3))!==P)window.towerReminderNavigate(url)}else if(ON[u.pathname])whole(url);else location.href=url})}
// 按下 Esc：接住了返回 true
function esc(e){if(e.key!=="Escape"||e.isComposing||e.keyCode===229)return false;
if(e.repeat){if(!held&&!cur)return false}else{held=false;if(!cur||above())return false;held=true;close(true)}
e.preventDefault();e.stopImmediatePropagation();return true}
var esc0=window.tnEsc;window.tnEsc=function(e){return esc(e)||(esc0?esc0(e):false)};
window.addEventListener("keydown",function(e){var t=e.target;if(!/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName||"")&&!t.isContentEditable)esc(e)},true);  // 焦点在输入框里的由快捷键脚本去问 tnEsc 链，这里不重复问：链上别的弹层刚关掉，格子要留着
window.addEventListener("keyup",function(e){if(e.key==="Escape")held=false},true);
document.addEventListener("click",function(e){var t=e.target.closest?e.target:null,a=t&&t.closest(".tn a[href]"),h=a&&a.getAttribute("href");if(e.button||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)return;
if(e.defaultPrevented)a=null;if(a&&ON[h]&&(wide()||document.documentElement.dataset.dock!==undefined)){e.preventDefault();if(h===cur)close();else if(!open(h))whole(h);return}
var s=cur&&t&&t.closest(".wrap>.side a[data-pid]");if(s&&s.dataset.pid===P){if(document.body.classList.contains("spt"))close();else if(big)zoom(false)}});  // 盖住对话时点当前会话：把对话露出来
document.addEventListener("tower-reminders-change",function(){var f=frame();try{f.contentDocument.dispatchEvent(new CustomEvent("tower-reminders-change"))}catch(e){}});
function takes(p){return !!has(p)&&wide()}  // 这个入口会开在格子里：整页那套预取就不用再取一遍
document.addEventListener("mouseover",function(e){var a=e.target.closest&&e.target.closest(".tn a[href]"),h=a&&a.getAttribute("href");clearTimeout(hover);
if(ON[h]==="warm"&&h!==cur&&takes(h)&&Date.now()-(warm[h]||0)>4500)hover=setTimeout(function(){warm[h]=Date.now();fetch(h+"?embed=1",{credentials:"same-origin"}).catch(function(){})},60)});
window.addEventListener("resize",fit);[document.body,document.documentElement].forEach(function(n){new MutationObserver(fit).observe(n,{attributes:true,attributeFilter:["class"]})});  // html 上的：Mac 内置浏览器开了、会话浮出去了
window.addEventListener("pageshow",function(){try{sessionStorage.removeItem("tn-whole")}catch(e){}});  // 后退回来的页不重跑 <head>

window.tnSide={link:link,open:session,tap:tap,owns:function(w){var f=ses&&frame();return !!f&&f.contentWindow===w},session:function(){return ses?ses.pane:""},close:close,ready:ready,takes:takes,active:function(){return cur},
esc:function(){held=true;setTimeout(function(){close(true)})},
arrow:function(e){var k=new KeyboardEvent("keydown",{key:e.key,code:e.code,metaKey:e.metaKey,ctrlKey:e.ctrlKey,shiftKey:e.shiftKey,altKey:e.altKey,bubbles:true,cancelable:true});document.body.dispatchEvent(k);return k.defaultPrevented}};
try{want=+localStorage.getItem(KW)||0}catch(e){}
mounts.push(function(){if(cur&&owner!==P)close();else mark();
if(tried)return;tried=true;try{var s=JSON.parse(sessionStorage.getItem(KO)||"null");if(s&&(s.d||s.p===P)){big=!!s.b||!!s.d&&!P;var w=new URL(s.u,location.href),q=new URLSearchParams(location.search);["reminder","reminder_at"].forEach(function(k){if(q.has(k))w.searchParams.set(k,q.get(k))});  // 提醒还没来得及确认的，跟着去整页
if(s.n){if(!phone())session(s.u,s.n);else keep("");return}
if(open(s.u)){if(s.d&&box)via={u:w,t:Date.now()}}else{big=false;if(s.d){keep("");whole(w)}}}}catch(e){}});  // 整页刷新后还停在这个会话，就把格子接着打开；d：直接打开功能页转过来的（core/mirror_ui_dock.py 的 HOME），开不了、或 Mac 内置浏览器随后弹回来挤掉了，就退回整页
})();
""".replace("__WARM__", json.dumps(" ".join(page[1:] for page in WARM if page in EMBED_PAGES))).replace("__SUB__", json.dumps({page: one.nav["path"] for one in ALL if one.nav and one.nav["embed"] for page in one.nav["pages"]})).replace("__COLD__", json.dumps(" ".join(page[1:] for page in EMBED_PAGES if page not in WARM))).replace("__GROW__", GROW).replace("__SHRINK__", SHRINK).replace("__SHUT__", SHUT).replace("__AGAIN__", AGAIN).replace("__BACK__", icons.svg("chevron-left")).replace("__AT__", icons.svg("at-sign"))
