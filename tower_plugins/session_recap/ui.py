"""ui.py — 「近期完成」极简提示（电脑右栏展开时贴右侧任务栏顶部自动淡出，右栏折叠或手机端轻条回退）。"""
from tower_app.features.web.core import mirror_icons as icons

HISTORY_SVG = icons.svg("history")
REFRESH_SVG = icons.svg("refresh-cw")
CLOSE_SVG = icons.svg("x")
CHECK_SVG = icons.svg("check")


def button():
    return (
        '<button type="button" class="pill ico sr-open-btn" id="srOpenBtn" '
        'aria-label="近期完成" title="近期完成（满 10 分钟自动提示）">'
        + HISTORY_SVG
        + "</button>"
    )


CSS = """@keyframes sr-in{from{opacity:0;transform:translate(-50%,-6px)}to{opacity:1;transform:translate(-50%,0)}}
@keyframes sr-in-rail{from{opacity:0;transform:translateY(-8px)}to{opacity:1;transform:translateY(0)}}
@keyframes sr-spin{to{transform:rotate(360deg)}}
@keyframes sr-dot{0%,100%{opacity:.4}50%{opacity:1}}
.sr-pop[hidden]{display:none!important}
.sr-pop{
  position:absolute;top:54px;left:50%;transform:translateX(-50%);z-index:34;
  width:min(440px,calc(100% - 28px));max-height:min(44vh,300px);overflow:hidden;
  display:flex;flex-direction:column;
  background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:var(--r,12px);
  box-shadow:var(--sh);
  padding:10px 11px 11px 13px;font:var(--fz-s,13px)/1.5 var(--sans);
  animation:sr-in .2s cubic-bezier(.22,1,.36,1);
  transition:opacity .22s ease,transform .22s ease;
}
.sr-pop[data-dock="rail"]{
  transform:none;max-height:min(40vh,280px);
  box-shadow:var(--sh);
  animation:sr-in-rail .2s cubic-bezier(.22,1,.36,1);
}
.sr-pop.sr-leaving{opacity:0;pointer-events:none;transform:translate(-50%,-6px)}
.sr-pop[data-dock="rail"].sr-leaving{transform:translateY(-8px)}

/* 右栏折叠或手机端：单行极轻胶囊回退，绝不大块挡住聊天正文 */
.sr-pop[data-dock="compact"]:not(.sr-expanded){
  width:min(420px,calc(100% - 24px));padding:6px 8px 6px 11px;border-radius:999px;
  background:color-mix(in srgb,var(--card) 94%,var(--bg));
  box-shadow:var(--sh);
}
.sr-pop[data-dock="compact"]:not(.sr-expanded) .sr-hd,
.sr-pop[data-dock="compact"]:not(.sr-expanded) .sr-list,
.sr-pop[data-dock="compact"]:not(.sr-expanded) .sr-msg{display:none}
.sr-bar{display:none;align-items:center;gap:6px;min-width:0}
.sr-pop[data-dock="compact"]:not(.sr-expanded) .sr-bar{display:flex}
.sr-bar-main{
  flex:1;min-width:0;display:flex;align-items:center;gap:6px;border:0;background:none;
  padding:2px 0;margin:0;color:var(--fg);text-align:left;cursor:pointer;font:inherit;
}
.sr-bar-main:focus-visible{outline:2px solid var(--fg);outline-offset:2px;border-radius:6px}
.sr-bar-ic{width:14px;height:14px;flex:none;color:var(--acc);display:inline-flex;align-items:center;justify-content:center}
.sr-bar-ic svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.sr-bar-tag{flex:none;font-size:var(--fz-xs,11.5px);font-weight:600;color:var(--mute)}
.sr-bar-txt{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:var(--fz-xs,12.5px);color:var(--fg)}
.sr-bar-more{
  flex:none;padding:1px 6px;border-radius:999px;background:var(--sunk);color:var(--mute);
  font-size:var(--fz-xs,11.5px);font-weight:600;font-variant-numeric:tabular-nums;
}

.sr-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;flex:none}
.sr-ttl{display:inline-flex;align-items:center;gap:6px;font-weight:600;font-size:var(--fz-xs,12px);color:var(--mute)}
.sr-ttl svg{width:14px;height:14px;flex:none;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.sr-acts{display:inline-flex;align-items:center;gap:2px;flex:none}
.sr-ib{
  display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;padding:0;margin:0;
  border:0;border-radius:var(--r-sm,8px);background:transparent;color:var(--mute);cursor:pointer;flex:none;
  transition:background-color .12s,color .12s;
}
.sr-ib:hover{background:var(--sel,var(--sunk));color:var(--fg)}
.sr-ib:focus-visible{outline:2px solid var(--fg);outline-offset:1px}
.sr-ib svg{width:14px;height:14px;flex:none;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.sr-ib.spin svg{animation:sr-spin .85s linear infinite}
.sr-list{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:5px;overflow-y:auto;min-height:0}
.sr-item{display:flex;align-items:flex-start;gap:7px;color:var(--fg);font-size:var(--fz-s,13px);line-height:1.48;word-break:break-word}
.sr-ck{width:14px;height:14px;margin-top:3px;flex:none;color:var(--acc);display:inline-flex;align-items:center;justify-content:center}
.sr-ck svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}
.sr-msg{display:flex;align-items:center;gap:8px;color:var(--mute);font-size:var(--fz-s,13px);padding:2px 0}
.sr-dot{width:7px;height:7px;border-radius:50%;background:var(--acc);flex:none;animation:sr-dot 1s ease-in-out infinite}

/* 自动消失细进度条（悬停或聚焦暂停，手动回看隐藏） */
.sr-prog{
  position:absolute;left:0;right:0;bottom:0;height:2px;pointer-events:none;
  background:color-mix(in srgb,var(--line) 45%,transparent);overflow:hidden;
}
.sr-prog[hidden]{display:none!important}
.sr-prog>i{
  display:block;width:100%;height:100%;background:var(--acc);opacity:.72;
  transform-origin:left center;transform:scaleX(1);will-change:transform;
}

@media (prefers-reduced-motion:reduce){.sr-pop,.sr-ib.spin svg,.sr-dot,.sr-prog>i{animation:none!important;transition:none!important}}
@media (max-width:899px){
  .sr-pop{top:52px;left:50%;width:calc(100% - 16px);padding:10px 10px 11px 12px}
  .sr-pop[data-dock="compact"]:not(.sr-expanded){width:calc(100% - 16px);padding:4px 6px 4px 12px}
}
@media (max-width:899px),(pointer:coarse){
  .sr-ib{width:40px;height:40px;border-radius:10px}
  .sr-ib svg{width:16px;height:16px}
  .sr-bar-main{min-height:40px}
}"""


JS = (
    """
// ---- 「近期完成」极简提示（电脑右栏展开时贴右栏顶部自动淡出；折叠/手机端极轻单行条回退） ----
(function(){
if(window.tnSessionRecap)return;
var SR_WAIT_MS=10*60*1000;
var SR_AUTO_MS=9000;
var SR_RESUME_MIN_MS=1500;
var SR_LEAVE_MS=220;
var SR_H='"""
    + HISTORY_SVG
    + """',SR_R='"""
    + REFRESH_SVG
    + """',SR_X='"""
    + CLOSE_SVG
    + """',SR_C='"""
    + CHECK_SVG
    + """';
var srEl=null,srList=null,srMsg=null,srRef=null,srBarTxt=null,srBarMore=null,srProg=null,srProgFill=null;
var srRo=null,srMo=null;
var srTimer=0,srAutoT=0,srLeaveT=0,srSettleT=0,srCtrl=null,srSeq=0;
var srCurSig="",srCurPane="",srLastPane="",srAutoOn=false,srPinned=false,srPaused=false;
var srHover=false,srFocus=false,srRemain=0,srStartAt=0;

function srTok(){
  if(typeof f!=="undefined"&&f&&f.dataset&&f.dataset.tok)return f.dataset.tok;
  if(typeof document!=="undefined"&&document.body&&document.body.dataset&&document.body.dataset.csrf)return document.body.dataset.csrf;
  return "";
}
function srCanUse(){
  var m=$("main");
  if(!m||m.inert)return false;
  return !!(srTok()&&!window.__shareInit&&typeof P==="string"&&P);
}
function srKey(prefix,pane){return "tn-sr-"+prefix+":"+pane}
function srGet(k){try{return sessionStorage.getItem(k)||""}catch(e){return ""}}
function srSet(k,v){try{sessionStorage.setItem(k,String(v))}catch(e){}}
function srTouch(pane){if(pane)srSet(srKey("last",pane),Date.now())}
function srIsOpen(){return !!(srEl&&!srEl.hidden)}
function srHasTopOverlay(){
  if(typeof document==="undefined"||!document.querySelectorAll)return false;
  var nodes=document.querySelectorAll('dialog[open],.lb:not([hidden]),.tnp:not([hidden]),#stg:not([hidden]),#cfm:not([hidden]),#icf:not([hidden]),.pdpop:not([hidden]),.tk:not([hidden]),.mm:not([hidden]),.rwmask,details.menu[open],.tn-edmenu:not([hidden]),.qd,.bm-pop:not([hidden])');
  for(var i=0;i<nodes.length;i++){
    var n=nodes[i];
    if(n.closest&&n.closest("[hidden]"))continue;
    if(typeof getComputedStyle==="function"){
      var cs=getComputedStyle(n);
      if(cs&&(cs.display==="none"||cs.visibility==="hidden"))continue;
    }
    return true;
  }
  return false;
}

function srStopAuto(){
  clearTimeout(srAutoT);srAutoT=0;
  clearTimeout(srLeaveT);srLeaveT=0;
  srAutoOn=false;srPaused=false;srRemain=0;srStartAt=0;
  if(srProg)srProg.hidden=true;
  if(srProgFill){srProgFill.style.transition="none";srProgFill.style.transform="scaleX(1)"}
  if(srEl)srEl.classList.remove("sr-leaving");
}
function srRunAutoTimer(ms){
  clearTimeout(srAutoT);srAutoT=0;
  clearTimeout(srLeaveT);srLeaveT=0;
  if(!srAutoOn||srPinned||!srIsOpen())return;
  srRemain=Math.max(100,ms);
  srStartAt=Date.now();
  srPaused=false;
  var frac=Math.max(0,Math.min(1,srRemain/SR_AUTO_MS));
  if(srProg)srProg.hidden=false;
  if(srProgFill){
    srProgFill.style.transition="none";
    srProgFill.style.transform="scaleX("+frac.toFixed(4)+")";
    try{void srProgFill.offsetWidth}catch(e){}
    srProgFill.style.transition="transform "+srRemain+"ms linear";
    srProgFill.style.transform="scaleX(0)";
  }
  srAutoT=setTimeout(function(){
    srAutoT=0;
    if(!srAutoOn||srPinned||!srIsOpen())return;
    if(srHover||srFocus)return;
    if(srEl)srEl.classList.add("sr-leaving");
    srLeaveT=setTimeout(function(){srLeaveT=0;srHide(true)},SR_LEAVE_MS);
  },srRemain);
}
function srStartAuto(ms){
  srStopAuto();
  if(srPinned)return;
  srAutoOn=true;
  srRemain=ms||SR_AUTO_MS;
  var hidden=typeof document!=="undefined"&&!!document.hidden;
  if(srHover||srFocus||hidden){
    srPaused=true;
    if(srProg)srProg.hidden=false;
    if(srProgFill){srProgFill.style.transition="none";srProgFill.style.transform="scaleX(1)"}
    return;
  }
  srRunAutoTimer(srRemain);
}
function srPauseAuto(){
  if(!srAutoOn||srPinned||srPaused)return;
  var elapsed=srStartAt?Date.now()-srStartAt:0;
  srRemain=Math.max(SR_RESUME_MIN_MS,srRemain-elapsed);
  clearTimeout(srAutoT);srAutoT=0;
  clearTimeout(srLeaveT);srLeaveT=0;
  srPaused=true;
  if(srEl)srEl.classList.remove("sr-leaving");
  if(srProgFill){
    var frac=Math.max(0,Math.min(1,srRemain/SR_AUTO_MS));
    srProgFill.style.transition="none";
    srProgFill.style.transform="scaleX("+frac.toFixed(4)+")";
  }
}
function srResumeAuto(){
  var hidden=typeof document!=="undefined"&&!!document.hidden;
  if(!srAutoOn||srPinned||!srPaused||srHover||srFocus||hidden||!srIsOpen())return;
  srRunAutoTimer(Math.max(SR_RESUME_MIN_MS,srRemain));
}

function srCancel(){
  srSeq++;
  clearTimeout(srTimer);srTimer=0;
  clearTimeout(srSettleT);srSettleT=0;
  srStopAuto();
  if(srCtrl){try{srCtrl.abort()}catch(e){}srCtrl=null}
  if(srRef)srRef.classList.remove("spin");
}
function srHide(markSeen){
  srStopAuto();
  srPinned=false;srHover=false;srFocus=false;
  if(markSeen&&srCurPane&&srCurSig)srSet(srKey("seen",srCurPane),srCurSig);
  if(srEl){
    srEl.classList.remove("sr-expanded","sr-leaving");
    srEl.hidden=true;
  }
}
function srRailRect(){
  if(typeof window==="undefined"||window.innerWidth<1100)return null;
  var main=$("main"),rail=$("rail"),body=document.body;
  if(!main||!rail||rail.hidden)return null;
  if(!main.classList||!main.classList.contains("railon"))return null;
  if(body&&body.classList&&(body.classList.contains("nofr")||body.classList.contains("spo")||body.classList.contains("spx")))return null;
  if(typeof getComputedStyle==="function"){
    var cs=getComputedStyle(rail);
    if(cs&&(cs.display==="none"||cs.visibility==="hidden"||parseFloat(cs.opacity||"1")<0.1))return null;
  }
  var rr=rail.getBoundingClientRect();
  if(!rr||rr.width<180||rr.height<120)return null;
  if(rr.left>=window.innerWidth-40||rr.right>window.innerWidth+12)return null;
  return rr;
}
function srEnsureDom(){
  var host=$("main");
  if(!host)return null;
  var exist=host.querySelector("#srPop");
  if(exist){
    srEl=exist;srList=exist.querySelector(".sr-list");srMsg=exist.querySelector(".sr-msg");srRef=exist.querySelector(".sr-ref");
    srBarTxt=exist.querySelector(".sr-bar-txt");srBarMore=exist.querySelector(".sr-bar-more");
    srProg=exist.querySelector(".sr-prog");srProgFill=exist.querySelector(".sr-prog>i");
    return srEl;
  }
  var box=document.createElement("section");
  box.id="srPop";box.className="sr-pop";box.hidden=true;
  box.setAttribute("role","region");box.setAttribute("aria-label","近期完成");
  box.innerHTML='<div class="sr-bar">'
    +'<button type="button" class="sr-bar-main" title="展开全部近期完成">'
    +'<span class="sr-bar-ic">'+SR_C+'</span>'
    +'<span class="sr-bar-tag">近期完成</span>'
    +'<span class="sr-bar-txt"></span>'
    +'<span class="sr-bar-more" hidden></span>'
    +'</button>'
    +'<button type="button" class="sr-ib sr-bar-cls" aria-label="关闭" title="关闭（Esc）">'+SR_X+'</button>'
    +'</div>'
    +'<div class="sr-hd"><span class="sr-ttl">'+SR_H+'<span>近期完成</span></span>'
    +'<span class="sr-acts">'
    +'<button type="button" class="sr-ib sr-ref" aria-label="刷新" title="重新概括">'+SR_R+'</button>'
    +'<button type="button" class="sr-ib sr-cls" aria-label="关闭" title="关闭（Esc）">'+SR_X+'</button>'
    +'</span></div>'
    +'<div class="sr-msg" hidden></div>'
    +'<ul class="sr-list"></ul>'
    +'<div class="sr-prog" hidden><i></i></div>';
  box.querySelector(".sr-cls").addEventListener("click",function(){srHide(true)});
  box.querySelector(".sr-bar-cls").addEventListener("click",function(){srHide(true)});
  box.querySelector(".sr-ref").addEventListener("click",function(){srFetch(true,true)});
  box.querySelector(".sr-bar-main").addEventListener("click",function(){
    srPinned=true;srStopAuto();
    box.classList.add("sr-expanded");
    srPos();
  });
  box.addEventListener("mouseenter",function(){srHover=true;srPauseAuto()});
  box.addEventListener("mouseleave",function(){srHover=false;srResumeAuto()});
  box.addEventListener("focusin",function(){srFocus=true;srPauseAuto()});
  box.addEventListener("focusout",function(e){
    if(box.contains&&e&&e.relatedTarget&&box.contains(e.relatedTarget))return;
    srFocus=false;srResumeAuto();
  });
  host.appendChild(box);
  srEl=box;srList=box.querySelector(".sr-list");srMsg=box.querySelector(".sr-msg");srRef=box.querySelector(".sr-ref");
  srBarTxt=box.querySelector(".sr-bar-txt");srBarMore=box.querySelector(".sr-bar-more");
  srProg=box.querySelector(".sr-prog");srProgFill=box.querySelector(".sr-prog>i");
  return srEl;
}
function srShowLoading(){
  if(!srEnsureDom())return;
  srStopAuto();
  srPinned=true;
  srEl.classList.add("sr-expanded");
  srList.textContent="";srList.hidden=true;
  srMsg.innerHTML='<span class="sr-dot"></span><span>正在概括近期完成了什么…</span>';
  srMsg.hidden=false;
  if(srRef)srRef.classList.add("spin");
  srEl.hidden=false;
  srPos();
}
function srShowMsg(text){
  if(!srEnsureDom())return;
  srStopAuto();
  srPinned=true;
  srEl.classList.add("sr-expanded");
  srList.textContent="";srList.hidden=true;
  srMsg.textContent=text;
  srMsg.hidden=false;
  if(srRef)srRef.classList.remove("spin");
  srEl.hidden=false;
  srPos();
}
function srShowItems(items,sig,pane0,manual){
  if(!srEnsureDom())return;
  srStopAuto();
  srPinned=!!manual;
  srCurSig=sig||"";srCurPane=pane0||"";
  srEl.classList.toggle("sr-expanded",!!manual);
  srMsg.hidden=true;srMsg.textContent="";
  srList.textContent="";
  items.forEach(function(txt){
    var li=document.createElement("li");li.className="sr-item";
    var ck=document.createElement("span");ck.className="sr-ck";ck.innerHTML=SR_C;
    var sp=document.createElement("span");sp.textContent=String(txt||"");
    li.appendChild(ck);li.appendChild(sp);
    srList.appendChild(li);
  });
  if(srBarTxt)srBarTxt.textContent=String(items[0]||"");
  if(srBarMore){
    if(items.length>1){srBarMore.textContent="+"+(items.length-1);srBarMore.hidden=false}
    else{srBarMore.hidden=true}
  }
  srList.hidden=false;
  if(srRef)srRef.classList.remove("spin");
  srEl.hidden=false;
  srPos();
  if(!manual)srStartAuto(SR_AUTO_MS);
}
function srPos(){
  if(!srEl||!srEl.parentNode)return;
  if(!srCanUse()){srHide(false);return}
  var host=srEl.parentNode,ch=$("chat");
  var hr=host.getBoundingClientRect();
  var rr=srRailRect();
  if(rr){
    srEl.dataset.dock="rail";
    srEl.style.left=Math.round(rr.left-hr.left+8)+"px";
    srEl.style.top=Math.round(Math.max(8,rr.top-hr.top+8))+"px";
    srEl.style.width=Math.max(180,Math.round(rr.width-16))+"px";
    srEl.style.maxWidth="";
    return;
  }
  srEl.dataset.dock="compact";
  srEl.style.width="";
  var hd=host.querySelector(".head");
  var top=hd?Math.max(52,Math.round(hd.getBoundingClientRect().bottom-hr.top+8)):54;
  var blockers=document.querySelectorAll(".tn-wl:not([hidden]),#csBar:not([hidden])");
  for(var i=0;i<blockers.length;i++){
    var wr=blockers[i].getBoundingClientRect();
    if(wr.height>0&&wr.bottom>hr.top&&wr.top<hr.top+180){
      top=Math.max(top,Math.round(wr.bottom-hr.top+8));
    }
  }
  srEl.style.top=top+"px";
  if(window.innerWidth<=899||!ch){srEl.style.left="";srEl.style.maxWidth="";return}
  var cr=ch.getBoundingClientRect();
  if(cr.width<=0){srEl.style.left="";srEl.style.maxWidth="";return}
  var cx=Math.round(cr.left-hr.left+cr.width/2);
  srEl.style.left=cx+"px";
  srEl.style.maxWidth=Math.max(240,Math.round(cr.width-28))+"px";
}
function srFetch(manual,force){
  if(!srCanUse())return;
  var pane0=P;
  srCancel();
  var seq=++srSeq;
  var ctrl=typeof AbortController==="function"?new AbortController():null;
  srCtrl=ctrl;
  if(manual)srShowLoading();
  fetch("/session-recap/run",{
    method:"POST",
    credentials:"same-origin",
    headers:{"Content-Type":"application/json","X-Board-Token":srTok()},
    signal:ctrl?ctrl.signal:undefined,
    body:JSON.stringify({pane:pane0,force:!!force})
  }).then(function(r){
    return r.json().catch(function(){return {ok:false}}).then(function(d){return {ok:r.ok&&d&&d.ok,d:d||{}}});
  }).then(function(res){
    if(seq!==srSeq)return;
    srCtrl=null;
    if(srRef)srRef.classList.remove("spin");
    if(typeof P!=="string"||P!==pane0)return;
    if(!res.ok){
      if(manual)srShowMsg(res.d.error||"暂时无法生成近期完成概括");
      return;
    }
    var items=Array.isArray(res.d.items)?res.d.items:[];
    var sig=String(res.d.sig||"");
    if(!items.length){
      if(manual)srShowMsg("这个会话近期还没有已完成的事项");
      return;
    }
    if(!manual&&sig&&srGet(srKey("seen",pane0))===sig)return;
    srTouch(pane0);
    srShowItems(items,sig,pane0,manual);
  }).catch(function(err){
    if(seq!==srSeq)return;
    srCtrl=null;
    if(srRef)srRef.classList.remove("spin");
    if(manual&&!(err&&err.name==="AbortError"))srShowMsg("概括请求失败，请稍后重试");
  });
}
function srSchedule(pane0){
  clearTimeout(srTimer);srTimer=0;
  if(!srCanUse()||pane0!==P)return;
  srTimer=setTimeout(function(){
    srTimer=0;
    if(typeof P!=="string"||P!==pane0)return;
    if(typeof document!=="undefined"&&document.hidden)return;
    srFetch(false,false);
  },SR_WAIT_MS);
}
function srMount(){
  if(srLastPane&&srLastPane!==P)srTouch(srLastPane);
  srCancel();
  srHide(false);
  if(srRo){try{srRo.disconnect()}catch(e){}srRo=null}
  if(srMo){try{srMo.disconnect()}catch(e){}srMo=null}
  srCurSig="";srCurPane="";
  srLastPane=typeof P==="string"?P:"";
  if(!srCanUse())return;
  srEnsureDom();
  var ch=$("chat"),rl=$("rail"),mn=$("main");
  if(typeof ResizeObserver==="function"&&(ch||rl)){
    srRo=new ResizeObserver(function(){if(srIsOpen())srPos()});
    if(ch)srRo.observe(ch);
    if(rl)srRo.observe(rl);
  }
  if(typeof MutationObserver==="function"&&(document.body||mn)){
    srMo=new MutationObserver(function(){
      if(!srIsOpen())return;
      if(!srCanUse()){srHide(false);return}
      srPos();
      clearTimeout(srSettleT);
      srSettleT=setTimeout(function(){srSettleT=0;if(srIsOpen())srPos()},240);
    });
    if(document.body)srMo.observe(document.body,{attributes:true,attributeFilter:["class"]});
    if(mn)srMo.observe(mn,{attributes:true,attributeFilter:["class"]});
  }
  if(rl&&!rl._srTrWired&&typeof rl.addEventListener==="function"){
    rl._srTrWired=1;
    rl.addEventListener("transitionend",function(){if(srIsOpen())srPos()});
  }
  if(mn&&!mn._srTrWired&&typeof mn.addEventListener==="function"){
    mn._srTrWired=1;
    mn.addEventListener("transitionend",function(e){if(e&&e.target===mn&&srIsOpen())srPos()});
  }
  var btn=$("srOpenBtn");
  if(btn&&!btn._srWired){
    btn._srWired=1;
    btn.addEventListener("click",function(){
      if(srIsOpen())srHide(true);
      else srFetch(true,false);
    });
  }
  var pane0=P,lastRaw=Number(srGet(srKey("last",pane0))||0);
  if(lastRaw>0&&(Date.now()-lastRaw)>=SR_WAIT_MS){
    srFetch(false,false);
  }else if(!lastRaw){
    srTouch(pane0);
  }
  srSchedule(pane0);
  if(!window._srEscWrap){
    window._srEscWrap=1;
    var prevEsc=window.tnEsc;
    window.tnEsc=function(e){
      if(e&&(e.isComposing||e.keyCode===229))return prevEsc?prevEsc(e):false;
      if(srIsOpen()){
        var inPop=srEl&&srEl.contains&&e&&e.target&&srEl.contains(e.target);
        if(!inPop&&srHasTopOverlay())return prevEsc?prevEsc(e):false;
        if(e&&e.preventDefault)e.preventDefault();
        if(e&&e.stopImmediatePropagation)e.stopImmediatePropagation();
        srHide(true);
        return true;
      }
      return prevEsc?prevEsc(e):false;
    };
  }
  if(!window._srWinEvents&&typeof window.addEventListener==="function"){
    window._srWinEvents=1;
    window.addEventListener("resize",function(){if(srIsOpen())srPos()});
    window.addEventListener("keydown",function(e){
      if(e.key==="Escape"&&!e.isComposing&&e.keyCode!==229&&srIsOpen()){
        var inPop=srEl&&srEl.contains&&e&&e.target&&srEl.contains(e.target);
        if(!inPop&&srHasTopOverlay())return;
        e.preventDefault();e.stopImmediatePropagation();srHide(true);
      }
    },true);
    document.addEventListener("visibilitychange",function(){
      if(!srCanUse())return;
      if(document.hidden){srTouch(P);srPauseAuto();return}
      srResumeAuto();
      var last=Number(srGet(srKey("last",P))||0);
      if(last>0&&(Date.now()-last)>=SR_WAIT_MS&&!srIsOpen())srFetch(false,false);
      else if(!srTimer)srSchedule(P);
    });
  }
}
if(typeof hooks!=="undefined"&&Array.isArray(hooks))hooks.push(function(){if(srIsOpen())srPos()});
mounts.push(srMount);
window.tnSessionRecap={
  open:function(force){srFetch(true,!!force)},
  close:function(){srHide(true)},
  pos:srPos,
  showItems:srShowItems,
  waitMs:SR_WAIT_MS,
  autoMs:SR_AUTO_MS
};
})();
"""
)
