"""mirror_ui_railsize.py — 会话页右栏拖边线调大小（只宽屏，>=1100px 横屏；纯前端，不请求、不起定时器）。
左边线 .rrz（挂在 .main 里）左右拖改右栏宽度 --rw（260~560px，且中间对话栏至少留 460px）；
上下两半之间的 .rsp 上下拖改高度比 --rt/--rb（上半 Git、下半任务卡，每块至少 120px），默认 1:1 对半；存的是上半占比（键 tower-rail-split2，旧键 tower-rail-split 存的是任务卡占比，读到时换成 1-旧值）。
变量写在 <html> 上，feed 重绘右栏（swapHtml 换 innerHTML）不会冲掉；位置存 localStorage（读写都 try/catch），刷新保持；双击手柄恢复默认。
拖动用 pointer 事件 + requestAnimationFrame 合并，拖动中不触发任何数据请求。
RAILSIZE_CSS / RAILSIZE_JS 并进 mirror_sessions_ui（共用 $ / mounts）。"""

# 放进会话页 <head>：上次右栏是开着的，就先按原来的宽度把位置留好，免得对话画出来以后又被右栏挤一下。右栏摆出来（railHold）就撤掉，半秒还没内容也撤
HEAD = """<script>(function(){try{var m=location.pathname.match(/^\\/s\\/([^\\/]+)$/),w=parseFloat(localStorage.getItem("tower-rail-w")),d=document.documentElement;if(!m||localStorage.getItem("tower-rail-on")!=="1")return;
var f=(JSON.parse(localStorage.getItem("tower-fold-sessions")||"{}")||{})[decodeURIComponent(m[1])];if(f&&f.r===1)return;if(w>=260&&w<=560)d.style.setProperty("--rw",w+"px");d.dataset.railhold="1"}catch(e){}})()</script>"""

RAILSIZE_CSS = """.rrz,.rsp{display:none}
@media (min-width:1100px) and (orientation:landscape){
html[data-railhold] body:not(.emb,.home) .main{padding-right:var(--rw,320px)}
.main.railon>.rrz{display:block;position:absolute;top:0;bottom:0;right:var(--rw,320px);width:10px;margin-right:-5px;z-index:35;cursor:col-resize;touch-action:none}
.rrz:hover,body.rz-drag .rrz{background:linear-gradient(90deg,transparent 4px,var(--faint) 4px,var(--faint) 6px,transparent 6px)}
.rail>.rsp{display:block;flex:none;position:relative;height:10px;cursor:row-resize;touch-action:none}
.rail>.rsp::after{content:"";position:absolute;left:35%;right:35%;top:4px;height:2px;border-radius:2px;background:var(--line)}
.rail>.rsp:hover::after,body.rz-drag .rail>.rsp::after{background:var(--faint)}
body.rz-drag{user-select:none}body.rz-drag .main,body.rz-drag .main .sht,body.rz-drag .main .rail{transition:none!important}}"""

RAILSIZE_JS = r"""
// 右栏拖边线调大小：--rw 宽度、--rt/--rb 上下高度比，都写在 <html> 上；存 localStorage，双击手柄恢复默认
(function(){var KW="tower-rail-w",KS="tower-rail-split2",KO="tower-rail-split",MINW=260,MAXW=560,MINCHAT=460,MINH=120,root=document.documentElement,drag=null,last=null,raf=0;
function lget(k){try{return localStorage.getItem(k)}catch(e){return null}}
function lset(k,v){try{localStorage.setItem(k,v)}catch(e){}}
function ldel(k){try{localStorage.removeItem(k)}catch(e){}}
function mainBox(){var m=$("main");return m?m.getBoundingClientRect():null}
function clampW(w){var b=mainBox(),mx=Math.max(MINW,Math.min(MAXW,(b?b.width:innerWidth)-MINCHAT));return Math.round(Math.max(MINW,Math.min(w,mx)))}  // 对话栏不能被挤到不可用
function setW(w){var c=clampW(w);root.style.setProperty("--rw",c+"px");return c}
function setSplit(f){f=Math.round(f*1000)/1000;root.style.setProperty("--rt",f);root.style.setProperty("--rb",Math.round((1-f)*1000)/1000);return f}
function migrate(){var o=parseFloat(lget(KO));if(lget(KO)===null)return;if(lget(KS)===null&&o>0&&o<1)lset(KS,Math.round((1-o)*1000)/1000);ldel(KO)}  // 旧键存「任务卡（当时在上）占比」，对调后上半是 Git：换成 1-旧值，任务卡大小不变；新键已有就不覆盖
function init(){migrate();var w=parseFloat(lget(KW)),s=parseFloat(lget(KS));if(w>0)setW(w);if(s>0&&s<1)setSplit(s)}  // 乱值/取不到就保持默认
function frame(){raf=0;if(!drag||!last)return;
if(drag.k==="w"){var b=mainBox();if(b)drag.v=setW(b.right-last.clientX+drag.off)}
else{var t=document.querySelector(".rtop"),u=document.querySelector(".rbot");if(!t||!u)return;var a=t.getBoundingClientRect(),tot=a.height+u.getBoundingClientRect().height;
if(tot>=2*MINH)drag.v=setSplit(Math.max(MINH,Math.min(last.clientY-a.top-drag.off,tot-MINH))/tot)}}
document.addEventListener("pointerdown",function(e){if(e.button>0||!e.target.closest)return;var w=e.target.closest(".rrz"),s=w?null:e.target.closest(".rsp"),el=w||s;if(!el)return;
e.preventDefault();var rt=document.querySelector(".rtop"),rl=document.querySelector(".rail");drag={k:w?"w":"s",el:el,id:e.pointerId,v:null,mv:false,off:s?(rt?e.clientY-rt.getBoundingClientRect().bottom||0:0):(rl?e.clientX-rl.getBoundingClientRect().left||0:0)};last=e;  // off：抓手点离右栏左边线/上半下沿的偏移，拖动时保持不跳
try{el.setPointerCapture(e.pointerId)}catch(x){}document.body.classList.add("rz-drag")});
document.addEventListener("pointermove",function(e){if(!drag||e.pointerId!==drag.id)return;last=e;drag.mv=true;if(!raf)raf=requestAnimationFrame(frame)});
function end(){if(!drag)return;if(drag.mv)frame();try{drag.el.releasePointerCapture(drag.id)}catch(x){}document.body.classList.remove("rz-drag");
if(drag.mv&&drag.v!==null)lset(drag.k==="w"?KW:KS,drag.v);drag=null;last=null}  // 只有真拖过才改值、存盘；单击不动什么都不变
function drop(e){if(!drag||e.pointerId!==drag.id)return;last=e;end()}
document.addEventListener("pointerup",drop);document.addEventListener("pointercancel",drop);
document.addEventListener("lostpointercapture",function(e){if(drag&&e.pointerId===drag.id)end()});window.addEventListener("blur",end);  // 切走窗口/弹右键菜单收不到 pointerup：按最后一次有效位置落定
document.addEventListener("dblclick",function(e){if(!e.target.closest)return;
if(e.target.closest(".rrz")){ldel(KW);root.style.removeProperty("--rw")}
else if(e.target.closest(".rsp")){ldel(KS);root.style.removeProperty("--rt");root.style.removeProperty("--rb")}});
window.addEventListener("resize",function(){if(!raf)raf=requestAnimationFrame(function(){raf=0;init()})});  // 缩窗：按当前可用宽度重夹，不改存的值
mounts.push(function(){var m=$("main");if(m&&!m.querySelector(".rrz")){var h=document.createElement("div");h.className="rrz";h.setAttribute("role","separator");h.setAttribute("aria-orientation","vertical");h.title="左右拖动调整右栏宽度，双击恢复";m.appendChild(h)}init()});
init()})();
"""
