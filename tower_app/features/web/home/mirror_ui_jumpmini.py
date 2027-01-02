"""mirror_ui_jumpmini.py — 手机上的提问导航：平时只是状态行右端「12/12」几个小字，不另占地方；点开是一排四个图标，可以连点。
目录在手机上是底部半屏。没有状态行的页（运营、管家、子任务）仍用 mirror_ui_jump 的圆点。JS 并进 JUMP_JS 的同一个闭包。"""
from tower_app.features.web.core import mirror_ui_lineicon as lineicon

UP = '<path d="M12 19V5M6 11l6-6 6 6"/>'
DOWN = '<path d="M12 5v14M6 13l6 6 6-6"/>'
LAST = '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>'
LIST = '<path d="M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01"/>'
BOTH = '<path d="M7 9.5l5-5 5 5M7 14.5l5 5 5-5"/>'
CLOSE = '<path d="M6 6l12 12M18 6L6 18"/>'

MINI_CSS = """
.qj [data-q]:not(.qnav-dot)::before{display:inline-block;vertical-align:-.15em;margin-right:4px}@media (min-width:701px){.qj [data-q=d]:not(.qnav-dot)::before{margin-right:0}}
.qj [data-q="-1"]::before{__UP__}.qj [data-q="1"]::before{__DOWN__}.qj [data-q=recent]::before{__LAST__}.qj [data-q=d]::before{__LIST__}
@media (max-width:700px){
.cp-top:has(.qj){position:relative;min-height:17px}
.cp-top .cp-top-r>.qj{position:static;display:flex;align-items:center;gap:0}
.cp-top .cp-top-r>.qj .qnav-dot{position:relative;display:flex;align-items:center;gap:3px;width:auto;min-width:44px;justify-content:flex-end;height:17px;padding:0;border:0;background:none;box-shadow:none;opacity:1;color:var(--mute);font-size:max(calc(12px*var(--ui,1)),calc(var(--fz)*.75));font-variant-numeric:tabular-nums}
.cp-top .cp-top-r>.qj .qnav-dot::before{__BOTH__;position:static;inset:auto}
.cp-top .cp-top-r>.qj .qnav-dot::after{content:"";position:absolute;inset:-10px -8px -14px}  /* 看着小，手指能点的仍有 41 高 */
.cp-top .cp-top-r>.qj.qnav-open{position:absolute;z-index:7;right:var(--qx,-2px);bottom:-6px;height:44px;padding:0 2px 0 12px;box-sizing:border-box;border:1px solid var(--line);border-radius:22px;background:var(--card);box-shadow:var(--sh)}
.cp-top .cp-top-r>.qj.qnav-open .qnav-dot{height:42px;min-width:0;margin-right:4px}.cp-top .cp-top-r>.qj.qnav-open .qnav-dot::after{inset:0 -4px 0 -12px}
.cp-top .cp-top-r>.qj .qnav-actions{position:static;min-width:0;padding:0;gap:0;border:0;background:none;box-shadow:none}
.cp-top .cp-top-r>.qj.qnav-open .qnav-actions{flex-direction:row}
.cp-top .cp-top-r>.qj .qnav-actions button{display:flex;align-items:center;justify-content:center;width:44px;min-width:0;height:42px;padding:0;border-radius:21px;background:none;color:var(--fg);font-size:0}
.cp-top .cp-top-r>.qj .qnav-actions button::before{width:20px;height:20px;margin:0}
.cp-top .cp-top-r>.qj .qnav-actions button:active{background:var(--sel)}
.cp-top .cp-top-r>.qj .qnav-actions .lg{display:none}
/* 有的主题给导航按钮强加底色和边框（带 !important）：住进状态行后一律素的，只有展开的那一整条有底 */
html:not(#_q):not(#_r) body .cp-top .qj :is(button,.qnav-actions){background:none!important;border-color:transparent!important;box-shadow:none!important;backdrop-filter:none!important}
html:not(#_q):not(#_r) body .cp-top .qj .qnav-actions button:active{background:var(--sel)!important}
}
/* 那一排展开时「最新」先让开，不叠在一起 */
.main.qtop-on.qtop-on .cw>.latest{visibility:hidden}
/* 半屏目录 */
.qds{position:fixed;inset:0;z-index:70;font:var(--fz)/1.5 var(--sans)}html:has(.qds)>tower-voice{visibility:hidden}  /* 目录开着时语音小球先藏起来，不压在字上 */
.qds-bg{position:absolute;inset:0;background:rgba(0,0,0,.42)}
.qds-box{position:absolute;left:0;right:0;bottom:0;height:58%;display:flex;flex-direction:column;border-top:1px solid var(--line);border-radius:20px 20px 0 0;background:linear-gradient(var(--card),var(--card)),var(--bg);color:var(--fg);box-shadow:var(--sh);animation:qds .2s ease-out}
@keyframes qds{from{transform:translateY(40%);opacity:.4}}@media (prefers-reduced-motion:reduce){.qds-box{animation:none}}
.qds-h{flex:none;display:flex;align-items:center;gap:8px;padding:12px 8px 4px 18px;position:relative;font-size:var(--fz)}
.qds-h::before{content:"";position:absolute;left:50%;top:7px;width:38px;height:4px;margin-left:-19px;border-radius:2px;background:var(--line)}
.qds-h small{color:var(--mute);font-size:var(--fz-s)}
.qds-x{margin-left:auto;width:44px;height:44px;display:grid;place-items:center;border:0;background:none;color:var(--mute);cursor:pointer}.qds-x::before{__CLOSE__}
.qds .qd{position:static;flex:1;min-height:0;width:auto;max-height:none;padding:0 8px calc(12px + env(safe-area-inset-bottom));border:0;border-radius:0;background:none;box-shadow:none;overscroll-behavior:contain;counter-reset:q var(--qo,0)}
.qds .qd button{align-items:center;min-height:48px;border-radius:12px;font-size:var(--fz);counter-increment:q}
.qds .qd button::before{content:counter(q);flex:none;min-width:22px;color:var(--faint);font-size:var(--fz-s);font-weight:400;text-align:right;font-variant-numeric:tabular-nums}.qds .qd button.cur::before{color:var(--acc)}
html:not(#_q):not(#_r) body .qds .qd{border:0!important;background:none!important;box-shadow:none!important;backdrop-filter:none!important}  /* 主题给浮层加的框不要套进来 */
/* 圆角行上不画左边线，回过卡的那几问改用序号的颜色认 */
.qds .qd button[data-m]{box-shadow:none}.qds .qd button[data-m=quote]::before{color:var(--wait)}.qds .qd button[data-m=reply]::before{color:var(--oth)}
@media (hover:none){.qds .qd button:not(.cur):hover{background:none}}
"""
for name, shape, size in (("UP", UP, "14px"), ("DOWN", DOWN, "14px"), ("LAST", LAST, "14px"), ("LIST", LIST, "14px"),
                          ("BOTH", BOTH, "14px"), ("CLOSE", CLOSE, "20px")):
    MINI_CSS = MINI_CSS.replace(f"__{name}__", lineicon.css(shape, size))

MINI_JS = r"""
/* ---- 手机：提问导航并进状态行 ---- */
function qnav(){var w=c&&c.parentNode;return w&&w.querySelector(".qj")||document.querySelector(".cp-top .qj")}
function qmini(){return !!document.querySelector(".cp-top .qj")}
/* 该待在哪就搬到哪：窄屏且有状态行就进状态行，否则回对话框右下角。状态行随后才建、窗口会变宽变窄，所以谁变了谁来叫一次 */
function qplace(){var n=qnav(),w=c&&c.parentNode;if(!n||!w)return;
var top=document.querySelector(".cp-top"),say=document.querySelector("#say.st-say-main");
if(n.parentNode!==w&&document.body.classList&&document.body.classList.contains("kb"))return;  // 键盘弹着时状态行只是暂时收起，别搬出来盖字
var home=w;if(top&&!say&&window.matchMedia&&window.matchMedia("(max-width:700px)").matches&&qshown(top))home=top.querySelector(".cp-top-r");
if(!home||n.parentNode===home)return;
qcollapse();home.appendChild(n);if(w.classList)w.classList.toggle("qj-in",home===w);var d=n.querySelector(".qnav-dot");
if(home===w){d.textContent="•";return}
d.textContent="";top.hidden=false;var k=qcurIdx();qcount(k,k<0?0:qlist().length)}
/* 列表里第一问其实是整个会话的第几问（从 0 数）：更早的没列出来，也要算进去 */
function qoff(a){if(!QTOTAL||!QINDEX.length)return 0;var id=QINDEX[QINDEX.length-1].id;for(var i=a.length-1;i>=0;i--)if(a[i].id===id)return Math.max(0,QTOTAL-i-1);return 0}
/* 状态行自己 hidden 只是还没内容，放进去就露出来；被页面样式藏掉的（助手弹窗）放进去就看不见了，不能搬 */
function qshown(top){var h=top.hidden;top.hidden=false;var on=getComputedStyle(top).display!=="none";top.hidden=h;return on}
function qcount(k,n){if(!qmini())return;var o=n?qoff(qlist()):0,t=n?(o+k+1)+"/"+(o+n):"",d=document.querySelector(".cp-top .qnav-dot");if(d.textContent!==t)d.textContent=t}
/* 点开那一下看语音小球在不在右边：会压到就整条挪到它左边 */
function qdodge(n){if(!n.style||!qmini())return;n.style.removeProperty("--qx");var v=document.querySelector("tower-voice"),o=v&&v.shadowRoot&&v.shadowRoot.querySelector("#orb");if(!o)return;
var a=n.getBoundingClientRect(),b=o.getBoundingClientRect();if(!b.width||b.left>=a.right||b.right<=a.left||b.top>=a.bottom||b.bottom<=a.top)return;
var x=a.right-b.left+4;if(a.left-x>=4)n.style.setProperty("--qx",Math.round(x)+"px")}
/* 半屏目录：盖在整页上，点空白、往下划、关闭按钮、Esc、手机返回都能收 */
function qsheet(html,a){var o=qoff(a),n=a.length;document.body.insertAdjacentHTML("beforeend",'<div class="qds"><div class="qds-bg"></div><div class="qds-box"><div class="qds-h"><b>提问目录</b><small>共 '+(o+n)+' 问'+(o?"，列出最近 "+n+" 问":"")+'</small><button type="button" class="qds-x" aria-label="关闭目录"></button></div>'+html+"</div></div>");
var box=document.querySelector(".qds-box"),d=box.querySelector(".qd");if(d.style)d.style.setProperty("--qo",o);if(window.tnSwipe){window.tnSwipe(box.querySelector(".qds-h"),function(){return true},qshut);window.tnSwipe(d,function(){return !d.scrollTop},qshut)}
if(window.tnLayer)window.tnLayer.push(qshut)}
function qsheetOff(){var s=document.querySelector(".qds");if(!s)return;s.remove();if(window.tnLayer)window.tnLayer.pop()}
/* 高亮的那一问跟状态行写的是同一问 */
function qsheetAt(){var d=document.querySelector(".qds .qd"),b=null,k;if(!d)return;qrailCur();k=qcurAt>=0?qcurAt:qcurIdx();d.querySelectorAll("button").forEach(function(x,i){x.classList.toggle("cur",i===k);if(i===k)b=x});if(b)d.scrollTop=b.offsetTop-d.offsetTop-d.clientHeight/2}
"""
