"""mirror_ui_pinsort.py — 会话列表「置顶」段的拖动排序前端：鼠标按住移动 5px 起拖；触屏/笔拖动行尾手柄排序，不影响点击进会话。
鼠标拖行抬起，触屏在原位高亮源行，插入处画线；松手 POST /pins/order（X-Board-Token，同 /pins）。SORT_JS 并进 mirror_sessions_ui.JS 的闭包（共用 sl / lp / lastSide / held）；
pdU 是「别用长轮询的列表覆盖」的截止时间：拖动中为 Infinity，保存成功后再留 1.5 秒，防止在途的旧响应把顺序弹回去（mirror_ui_chat 的 hook 读它）。"""

SORT_CSS = """.pr.pinned{-webkit-user-select:none;user-select:none}.pr.pinned a{-webkit-user-drag:none}
.pin-grip{display:none}
@media (any-pointer:coarse){.pin-grip{display:grid;place-items:center;align-self:stretch;flex:0 0 40px;min-height:40px;touch-action:none;color:var(--faint);font-size:22px;cursor:grab}.pr.pact .pin-grip{visibility:hidden}}
@media (hover:hover){.pr.pinned>a:first-child{cursor:grab}}.dragging,.dragging .pr.pinned>a:first-child{cursor:grabbing}
.pr.lift{z-index:5;background:var(--card);border-radius:8px;box-shadow:0 6px 18px rgba(0,0,0,.2);outline:1px solid var(--line);pointer-events:none}.pr.lift .pin{display:none!important}
.pr.ins-b::before,.pr.ins-a::after{content:"";position:absolute;left:10px;right:10px;height:2px;border-radius:1px;background:var(--acc);z-index:6}.pr.ins-b::before{top:-1px}.pr.ins-a::after{bottom:-1px}
.touch-sort .pr.lift{z-index:auto;background:var(--line);outline:none;box-shadow:none}
.touch-sort .lift .nm{font-weight:650}
.touch-sort .pr.ins-b::before,.touch-sort .pr.ins-a::after{left:4px;right:4px;height:1px;background:color-mix(in srgb,var(--line) 65%,var(--fg));border-radius:0;pointer-events:none}"""

SORT_JS = """
var pdU=0,dg=null,sup=false;
function pRows(){return[].slice.call(sl.querySelectorAll(".pr.pinned"))}
// 保存完整 DOM 顺序，筛选隐藏的置顶项也必须保留。
function pIds(){return pRows().map(function(x){return x.querySelector("[data-pid]").dataset.pid})}
function pMarks(){pRows().forEach(function(x){x.classList.remove("ins-b","ins-a")})}
function pEnd(keep){if(!dg)return;var r=dg.r;r.style.transform="";r.classList.remove("lift");pMarks();sl.classList.remove("dragging","touch-sort");
try{sl.releasePointerCapture(dg.id)}catch(e){}if(dg.on){sup=true;setTimeout(function(){sup=false},80)}dg=null;if(!keep)pdU=0}
function pCancel(){if(dg)pEnd()}
function pBegin(){dg.on=true;pdU=Infinity;clearTimeout(lp);held=false;dg.r.classList.add("lift");sl.classList.add("dragging");
if(dg.touch){sl.classList.add("touch-sort");dg.r.classList.add("ins-b")}
try{sl.setPointerCapture(dg.id)}catch(e){}if(navigator.vibrate)navigator.vibrate(10)}
function pSave(ids){var side=document.querySelector(".side"),tok=(side&&side.dataset.tok)||"";
fetch("/pins/order",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tok},body:JSON.stringify({order:ids})})
.then(function(r){if(!r.ok)throw 0}).then(function(){if(!dg)pdU=Date.now()+1500}).catch(function(){if(!dg){pdU=0;lastSide=""}})}
if(sl){
sl.addEventListener("pointerdown",function(e){if(dg||e.button>0||(typeof autoOn!=="undefined"&&autoOn))return;  // 自动排序时置顶行不可拖
var r=e.target.closest(".pr.pinned");if(!r||e.target.closest(".pin"))return;
if(e.pointerType!=="mouse"&&!e.target.closest(".pin-grip"))return;
dg={r:r,x:e.clientX,y:e.clientY,id:e.pointerId,touch:e.pointerType!=="mouse",on:false,ref:null,after:false,ids:pIds()};
if(e.target.closest(".pin-grip"))pBegin()});
sl.addEventListener("pointermove",function(e){if(!dg||e.pointerId!==dg.id)return;
if(!dg.on){if(Math.hypot(e.clientX-dg.x,e.clientY-dg.y)<=5)return;pBegin()}
var r=dg.r,scroll=sl.closest(".side")||sl,b=scroll.getBoundingClientRect();
if(!dg.touch)r.style.transform="translateY("+(e.clientY-dg.y)+"px)";
if(e.clientY<b.top+40)scroll.scrollTop-=10;else if(e.clientY>b.bottom-40)scroll.scrollTop+=10;
// 原位仍是合法落点；尤其在筛选状态下，松手不能把隐藏行挪过来。
if(dg.touch){var home=r.getBoundingClientRect();if(e.clientY>=home.top&&e.clientY<home.top+home.height){
pMarks();r.classList.add("ins-b");dg.ref=null;return}}
var o=pRows().filter(function(x){return x!==r&&x.parentNode===r.parentNode&&x.style.display!=="none"}),ref=null;
for(var i=0;i<o.length;i++){var q=o[i].getBoundingClientRect();if(e.clientY<q.top+q.height/2){ref=o[i];break}}
pMarks();dg.after=!ref;dg.ref=ref||o[o.length-1]||null;if(dg.ref)dg.ref.classList.add(dg.after?"ins-a":"ins-b")});
sl.addEventListener("pointerup",function(e){if(!dg||e.pointerId!==dg.id)return;var d=dg,r=d.r;
if(!d.on)return pEnd();if(d.ref)d.ref.parentNode.insertBefore(r,d.after?d.ref.nextSibling:d.ref);
var ids=pIds(),same=ids.join()===d.ids.join();pEnd(true);if(same)pdU=Date.now()+300;else pSave(ids)});
sl.addEventListener("pointercancel",function(e){if(dg&&e.pointerId===dg.id)pEnd()});
sl.addEventListener("lostpointercapture",function(e){if(e.target===sl&&dg&&e.pointerId===dg.id)pEnd()});
sl.addEventListener("touchmove",function(e){if(dg&&dg.on){e.preventDefault();e.stopImmediatePropagation()}},{capture:true,passive:false});
sl.addEventListener("dragstart",function(e){if(e.target.closest(".pr.pinned"))e.preventDefault()});
sl.addEventListener("click",function(e){if(sup){e.preventDefault();e.stopPropagation();sup=false}},true)}"""
