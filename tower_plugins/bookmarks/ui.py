"""ui.py — 消息书签前端（气泡一键打标 + 顶栏居中浮窗 + 左侧刻度条金色高亮与悬停提示联动）。"""
from tower_app.features.web.core import mirror_icons as icons

BM_SVG = icons.svg("bookmark")
EDIT_SVG = icons.svg("pencil")
CLOSE_SVG = icons.svg("x")


def button():
    return (
        '<button type="button" class="pill ico bm-open-btn" id="bmOpenBtn" '
        'aria-label="消息书签" title="消息书签">'
        + BM_SVG
        + '<span class="bm-badge" id="bmBadge" hidden>0</span>'
        + "</button>"
    )


CSS = r"""
:root{--bm-c:#c88a04;--bm-c:light-dark(#c88a04,#f0b429);--bm-soft:color-mix(in srgb,var(--bm-c) 15%,transparent)}
html[data-theme="dark"]{--bm-c:#f0b429}
@keyframes bm-in{from{opacity:0;transform:translate(-50%,-4px)}to{opacity:1;transform:translate(-50%,0)}}
.bm-open-btn{position:relative}
.bm-open-btn.has-bm{color:var(--bm-c)!important}
.bm-open-btn.has-bm svg{fill:color-mix(in srgb,var(--bm-c) 26%,transparent)}
.bm-badge{
  position:absolute;top:1px;right:1px;min-width:15px;height:15px;padding:0 4px;border-radius:999px;
  background:var(--bm-c);color:var(--bg,#fff);font:700 10px/15px var(--sans);text-align:center;
  font-variant-numeric:tabular-nums;pointer-events:none;
}
.bm-badge[hidden]{display:none!important}
html body .chat>.b.bm-on{box-shadow:inset 3px 0 0 var(--bm-c)}
html body .chat>.b.bm-flash{
  border-radius:var(--r,12px);
  box-shadow:0 0 0 2px var(--bm-c),0 0 14px color-mix(in srgb,var(--bm-c) 28%,transparent)!important;
}
html body .chat>.b:has(>.bm-foot){position:relative}
.chat>.b>.bm-foot{
  display:flex;align-items:center;justify-content:flex-end;gap:6px;margin-top:4px;min-height:22px;order:99;
}
.chat>.b>.bm-foot>.bm-tag{
  margin-right:auto;display:inline-flex;align-items:center;gap:4px;padding:1px 7px;border-radius:999px;
  background:var(--bm-soft);color:var(--bm-c);font:600 var(--fz-xs,11.5px)/1.5 var(--sans);
  max-width:calc(100% - 42px);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
}
.chat>.b>.bm-foot>.bm-tag[hidden]{display:none!important}
.chat>.b>.bm-foot>.bm-b{
  display:inline-flex;align-items:center;justify-content:center;flex:none;
  width:26px;height:26px;padding:0;margin:0;border:1px solid transparent;border-radius:var(--r-sm,8px);
  background:transparent;color:var(--faint);cursor:pointer;opacity:0;
  transition:opacity .12s,background-color .12s,color .12s,border-color .12s;
}
.chat>.b:hover>.bm-foot>.bm-b,
.chat>.b.bm-on>.bm-foot>.bm-b,
.chat>.b>.bm-foot>.bm-b:focus-visible{opacity:1}
.chat>.b>.bm-foot>.bm-b:hover{background:var(--sunk);color:var(--fg)}
.chat>.b.bm-on>.bm-foot>.bm-b{color:var(--bm-c)}
.chat>.b>.bm-foot>.bm-b svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.chat>.b.bm-on>.bm-foot>.bm-b svg{fill:color-mix(in srgb,var(--bm-c) 32%,transparent)}
.chat>.b>.bm-foot>.bm-b:focus-visible,.bm-ib:focus-visible,.bm-row-main:focus-visible{outline:2px solid var(--bm-c);outline-offset:1px}
/* 电脑端无备注气泡：AI/转发脱离文档流零占位，整行用户气泡同排贴右，气泡靠右样式左侧桥接零死区 */
@media (min-width:601px) and (hover:hover) and (pointer:fine){
  .chat>.b:not(.me)>.bm-foot:not(.bm-note){
    position:absolute;right:4px;bottom:0;margin:0;min-height:0;pointer-events:none;z-index:3;
  }
  html:not([data-chat-style="bubble"]) .chat>.b.me>.bm-foot:not(.bm-note){
    position:static;margin:0 0 0 4px;min-height:0;align-self:center;flex:none;order:2;
  }
  html[data-chat-style="bubble"] .chat>.b.me>.bm-foot:not(.bm-note){
    position:absolute;left:-32px;right:auto;top:8px;bottom:auto;margin:0;min-height:0;
    padding-right:8px;pointer-events:none;z-index:3;
  }
  html[data-chat-style="bubble"] .chat>.b.me:hover>.bm-foot:not(.bm-note),
  html[data-chat-style="bubble"] .chat>.b.me.bm-on>.bm-foot:not(.bm-note),
  html[data-chat-style="bubble"] .chat>.b.me>.bm-foot:not(.bm-note):focus-within{pointer-events:auto}
  .chat>.b:not(.me)>.bm-foot:not(.bm-note)>.bm-b,
  :where(html[data-chat-style="bubble"]) .chat>.b.me>.bm-foot:not(.bm-note)>.bm-b{pointer-events:none}
  .chat>.b:not(.me):hover>.bm-foot:not(.bm-note)>.bm-b,
  .chat>.b:not(.me).bm-on>.bm-foot:not(.bm-note)>.bm-b,
  .chat>.b:not(.me)>.bm-foot:not(.bm-note)>.bm-b:focus-visible,
  :where(html[data-chat-style="bubble"]) .chat>.b.me:hover>.bm-foot:not(.bm-note)>.bm-b,
  :where(html[data-chat-style="bubble"]) .chat>.b.me.bm-on>.bm-foot:not(.bm-note)>.bm-b,
  :where(html[data-chat-style="bubble"]) .chat>.b.me>.bm-foot:not(.bm-note)>.bm-b:focus-visible{
    pointer-events:auto;background:color-mix(in srgb,var(--card) 92%,transparent);
    border-color:color-mix(in srgb,var(--line) 80%,transparent);box-shadow:var(--sh);
  }
  .chat>.b:hover>.bm-foot:not(.bm-note)>.bm-b:hover,
  .chat>.b>.bm-foot:not(.bm-note)>.bm-b:hover{background:var(--sunk);color:var(--fg)}
  .chat>.b.bm-on:hover>.bm-foot:not(.bm-note)>.bm-b:hover,
  .chat>.b.bm-on>.bm-foot:not(.bm-note)>.bm-b:hover{background:var(--sunk);color:var(--bm-c)}
}

/* 左侧提问刻度条金色书签联动（覆盖普通/橙/蓝，不改布局） */
.qrb button[data-bm="1"][data-i]::before{
  background:var(--bm-c);height:2.5px;
  box-shadow:0 0 6px color-mix(in srgb,var(--bm-c) 40%,transparent);
}
.qrb button[data-bm="1"][data-i].hov::before,
.qrb button[data-bm="1"][data-i].cur.hov::before{
  background:color-mix(in srgb,var(--bm-c) 78%,var(--fg));
}
.qd button[data-bm="1"],
.qd button.sel[data-bm="1"],
.qd button[data-m][data-bm="1"],
.qd button.sel[data-m][data-bm="1"]{box-shadow:inset 3px 0 var(--bm-c)}

/* 顶栏居中书签浮窗 */
.bm-pop[hidden]{display:none!important}
.bm-pop{
  position:absolute;top:54px;left:50%;transform:translateX(-50%);z-index:46;
  width:min(460px,calc(100% - 24px));max-height:min(52vh,360px);overflow-y:auto;
  background:var(--card);color:var(--fg);border:1px solid var(--line);border-radius:var(--r-md,12px);
  box-shadow:0 12px 32px rgba(0,0,0,.16),0 2px 8px rgba(0,0,0,.07);
  padding:10px 10px 10px 12px;font:400 var(--fz-s,13px)/1.45 var(--sans);
  animation:bm-in .16s cubic-bezier(.22,1,.36,1);
}
.bm-hd{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;padding:0 2px}
.bm-ttl{display:inline-flex;align-items:center;gap:6px;font-weight:600;font-size:var(--fz-xs,12px);color:var(--mute)}
.bm-ttl svg{width:14px;height:14px;flex:none;stroke:var(--bm-c);fill:color-mix(in srgb,var(--bm-c) 28%,transparent);stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.bm-list{display:flex;flex-direction:column;gap:4px}
.bm-row{display:flex;align-items:center;gap:6px;padding:5px 6px;border-radius:var(--r-sm,8px)}
.bm-row:hover{background:var(--sel,var(--sunk))}
.bm-row-main{
  flex:1;min-width:0;display:flex;flex-direction:column;gap:2px;border:0;background:none;
  color:var(--fg);text-align:left;padding:2px 2px;cursor:pointer;font:inherit;
}
.bm-row-top{display:flex;align-items:center;gap:6px;font-size:var(--fz-xs,11.5px);color:var(--faint)}
.bm-row-chip{
  flex:none;max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  padding:1px 6px;border-radius:6px;background:var(--bm-soft);color:var(--bm-c);font-weight:600;
}
.bm-row-time{margin-left:auto;white-space:nowrap}
.bm-row-snip{font-size:var(--fz-s,13px);color:var(--fg);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bm-ib{
  display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;padding:0;margin:0;
  border:0;border-radius:var(--r-sm,8px);background:transparent;color:var(--mute);cursor:pointer;flex:none;
}
.bm-ib:hover{background:color-mix(in srgb,var(--fg) 8%,transparent);color:var(--fg)}
.bm-ib svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.bm-empty{padding:8px 4px;color:var(--mute);font-size:var(--fz-s,13px)}
.bm-note-bar{
  display:flex;align-items:center;gap:6px;margin-top:8px;padding-top:8px;border-top:1px solid var(--line);
}
.bm-note-bar[hidden]{display:none!important}
.bm-note-bar input{
  flex:1;min-width:0;height:32px;padding:0 9px;border:1px solid var(--line);border-radius:var(--r-sm,8px);
  background:var(--sunk);color:var(--fg);font:400 var(--fz-s,13px)/1.4 var(--sans);outline:0;
}
.bm-note-bar input:focus{border-color:var(--bm-c);background:var(--card)}
.bm-note-ok,.bm-note-no{
  flex:none;height:32px;padding:0 11px;border-radius:var(--r-sm,8px);font:500 var(--fz-xs,12px)/1 var(--sans);cursor:pointer;
}
.bm-note-ok{border:0;background:var(--fg);color:var(--bg)}
.bm-note-no{border:1px solid var(--line);background:transparent;color:var(--mute)}
@media (prefers-reduced-motion:reduce){.bm-pop{animation:none!important}}
@media (max-width:899px){
  .bm-pop{width:calc(100% - 16px);padding:10px}
}
@media (max-width:600px),(pointer:coarse),(hover:none){
  .chat>.b>.bm-foot>.bm-b{opacity:.75;width:40px;height:40px;border-radius:10px}
}
@media (max-width:899px),(pointer:coarse){
  .bm-row-main{min-height:40px;justify-content:center}
  .bm-ib{width:40px;height:40px;border-radius:10px}
  .bm-note-bar input{height:40px;font-size:16px}
  .bm-note-ok,.bm-note-no{height:40px;min-height:40px;padding:0 12px}
}
/* 别的会话来信只占一行：书签钮排在同一行、箭头左边，不另起一行；有备注的才在下面多一行 */
.chat>.b.peer.pline:not(.bt-pm)>.bm-foot:not(.bm-note){position:absolute;top:0;bottom:auto;right:24px;height:34px;min-height:0;margin:0;gap:0}
/* 机器人页的来信条右边是「右侧展开」，一条还可能归拢好几封：不放书签钮，收藏过的只在左边留一道金线，在顶栏书签里取消 */
.chat>.b.peer.pline.bt-pm>.bm-foot:not(.bm-note){display:none}
html body .chat>.b.peer.pline.bt-pm.bm-on summary{background-image:linear-gradient(var(--bm-c),var(--bm-c));background-size:3px 18px;background-position:0 9px;background-repeat:no-repeat}
.chat>.b.peer.pline.bm-on:not(#_b){box-shadow:none}
.chat>.b.peer.pline:not(.bt-pm).bm-on:has(>.bm-foot:not(.bm-note)) .pt{margin-right:30px}
@media (hover:hover) and (pointer:fine){.chat>.b.peer.pline:not(.bt-pm):not(.bm-on):hover .pt{visibility:hidden}}
@media (max-width:600px),(pointer:coarse),(hover:none){
  .chat>.b.peer.pline:not(.bt-pm)>.bm-foot:not(.bm-note){height:40px}
  .chat>.b.peer.pline:not(.bt-pm):not(.bm-on)>.pmd:not([open])~.bm-foot{display:none}  /* 没收藏的点开才给书签钮 */
  .chat>.b.peer.pline:not(.bt-pm).bm-on:has(>.bm-foot:not(.bm-note)) .ps{margin-right:42px}
  .chat>.b.peer.pline:not(.bt-pm):is(.bm-on,:has(>.pmd[open])):has(>.bm-foot:not(.bm-note)) .pt{margin-right:44px}
}
/* 手机：时间、书签标签、书签钮、铅笔合成气泡底下一行（自己的消息时间在 .wm，AI 的写在 data-at） */
.mtile[data-m="bm"] .tcnt{background:var(--bm-c);color:var(--bg)}
@media (max-width:600px){:where(html:not(.mac-browser-open)) body{
  .chat>.b.ai>.bm-foot[data-at]::before{content:attr(data-at);flex:none;color:var(--faint);font-size:var(--fz-xs)}
  .chat>.b>.bm-foot{min-height:40px;margin-top:0;gap:8px}
  .chat>.b>.bm-foot>.bm-tag{display:block;padding:1px 9px}
  .chat>.b>.bm-foot>.bm-b{margin-left:auto}
}}
"""

JS = (
    """
// ---- 消息书签插件（气泡一键打标 + 顶栏居中浮窗 + 左侧刻度条金色高亮联动） ----
(function(){
if(window.tnBookmarks)return;
var BM_IC='"""
    + BM_SVG
    + """',BM_ED='"""
    + EDIT_SVG
    + """',BM_X='"""
    + CLOSE_SVG
    + """';
var bmItems=[],bmById=new Map(),bmByTurn=new Map();
var bmPop=null,bmListEl=null,bmCntEl=null,bmNoteBar=null,bmNoteInp=null,bmRo=null;
var bmEditId="",bmCtrl=null,bmSeq=0,bmJumpSeq=0,bmFlashEl=null,bmFlashT=0;

function bmTok(){
  if(typeof f!=="undefined"&&f&&f.dataset&&f.dataset.tok)return f.dataset.tok;
  if(typeof document!=="undefined"&&document.body&&document.body.dataset&&document.body.dataset.csrf)return document.body.dataset.csrf;
  return "";
}
function bmCanUse(){
  var m=$("main");
  if(!m||m.inert)return false;
  return !!(bmTok()&&!window.__shareInit&&typeof P==="string"&&P&&$("chat"));
}
function bmIsOpen(){return !!(bmPop&&!bmPop.hidden)}
function bmHasTopOverlay(){
  if(typeof document==="undefined"||!document.querySelector)return false;
  return !!document.querySelector('dialog[open],#lb:not([hidden]),#cfm:not([hidden]),#icf:not([hidden]),.pdpop:not([hidden]),.pal:not([hidden]),.tn-vw-win:not([hidden]),.tn-edmenu:not([hidden]),.qd,.stg.open');
}
function bmToast(msg){
  var n=$("saymsg");
  if(!n||!msg)return;
  n.textContent=msg;
  setTimeout(function(){if(n.textContent===msg)n.textContent=""},3200);
}
function bmRebuildIndex(){
  bmById.clear();bmByTurn.clear();
  bmItems.forEach(function(it){
    if(!it||!it.id)return;
    bmById.set(it.id,it);
    var tk=it.turn_id||it.id;
    if(tk){
      var arr=bmByTurn.get(tk);
      if(!arr){arr=[];bmByTurn.set(tk,arr)}
      arr.push(it);
    }
  });
}
function bmFindBubble(id){
  var ch=$("chat");
  if(!ch||!id)return null;
  if(typeof CSS!=="undefined"&&CSS.escape){
    var hit=ch.querySelector('[data-id="'+CSS.escape(id)+'"]');
    if(hit)return hit;
  }
  var all=ch.querySelectorAll("[data-id]");
  for(var i=0;i<all.length;i++){if(all[i].dataset&&all[i].dataset.id===id)return all[i]}
  return null;
}
function bmOwnerTurnId(el){
  if(!el||!el.classList)return "";
  if(el.classList.contains("me"))return (el.dataset&&el.dataset.id)||"";
  var pv=el.previousElementSibling,hops=0;
  while(pv&&hops<60){
    if(pv.classList&&pv.classList.contains("me")&&pv.dataset&&pv.dataset.id)return pv.dataset.id;
    pv=pv.previousElementSibling;hops++;
  }
  return (el.dataset&&el.dataset.id)||"";
}
function bmBubbleRole(el){
  if(!el||!el.classList)return "ai";
  if(el.classList.contains("me"))return "me";
  if(el.classList.contains("peer"))return "peer";
  return "ai";
}
function bmBubbleSnippet(el){
  if(!el)return "";
  var src=el.querySelector(".in")||el;
  var clone=src.cloneNode?src.cloneNode(true):null;
  if(clone&&clone.querySelectorAll){
    clone.querySelectorAll(".bm-b,.bm-tag,button,script,style").forEach(function(n){n.remove()});
    return String(clone.textContent||"").replace(/\\s+/g," ").trim().slice(0,120);
  }
  return String(src.textContent||"").replace(/\\s+/g," ").trim().slice(0,120);
}
function bmBubbleTime(el){
  if(!el)return "";
  if(el.dataset&&el.dataset.t)return String(el.dataset.t).trim().slice(0,32);
  var wm=el.querySelector&&el.querySelector(".wm,.tm");
  if(wm&&wm.textContent){
    var m=String(wm.textContent).match(/(\\d{1,2}[-/]\\d{1,2}\\s+\\d{1,2}:\\d{2}|\\d{1,2}:\\d{2})/);
    if(m)return m[1];
  }
  return "";
}
function bmSyncTopbar(){
  var btn=$("bmOpenBtn"),badge=$("bmBadge");
  var n=bmItems.length;
  if(btn)btn.classList.toggle("has-bm",n>0);
  if(badge){badge.textContent=n>99?"99+":String(n);badge.hidden=!n}
  if(bmCntEl)bmCntEl.textContent=String(n);
}
function bmIsEligibleBubble(el){
  if(!el||!el.classList||!el.classList.contains("b")||!el.dataset||!el.dataset.id)return false;
  var ok=el.classList.contains("me")||el.classList.contains("ai")||el.classList.contains("peer");
  if(!ok)return false;
  return !(el.classList.contains("pend")||el.classList.contains("img")||el.classList.contains("tg")||el.classList.contains("bg")||el.classList.contains("done")||el.classList.contains("thk")||el.classList.contains("cmpd")||el.classList.contains("ans")||el.classList.contains("agt")||el.classList.contains("agent")||el.classList.contains("rwcut"));
}
function bmDecorateBubbles(){
  var ch=$("chat");
  if(!ch||!ch.children||!bmCanUse())return;
  var rows=ch.children;
  for(var i=0;i<rows.length;i++){
    var el=rows[i];
    if(!bmIsEligibleBubble(el))continue;
    var id=el.dataset.id;
    var item=bmById.get(id)||null;
    el.classList.toggle("bm-on",!!item);
    var foot=el.querySelector(":scope > .bm-foot");
    if(!foot){
      foot=document.createElement("div");foot.className="bm-foot";
      if(el.dataset.at)foot.dataset.at=el.dataset.at;
      var tagEl=document.createElement("span");tagEl.className="bm-tag";tagEl.hidden=true;
      var btn=document.createElement("button");
      btn.type="button";btn.className="bm-b";btn.innerHTML=BM_IC;
      btn.addEventListener("click",function(ev){
        ev.stopPropagation();
        var host=this.parentNode&&this.parentNode.parentNode;
        if(host&&host.dataset&&host.dataset.id)bmToggle(host);
      });
      foot.appendChild(tagEl);foot.appendChild(btn);
      el.appendChild(foot);
    }
    var bEl=foot.querySelector(".bm-b"),tEl=foot.querySelector(".bm-tag");
    if(bEl){
      bEl.title=item?"取消书签":"收藏为书签";
      bEl.setAttribute("aria-label",item?"取消书签":"收藏为书签");
      bEl.setAttribute("aria-pressed",item?"true":"false");
    }
    var hasNote=!!(item&&item.note);
    if(foot.classList)foot.classList.toggle("bm-note",hasNote);
    if(tEl){
      if(hasNote){tEl.textContent=item.note;tEl.hidden=false}
      else{tEl.hidden=true}
    }
  }
}
function bmMatchesTurn(qItem){
  if(!qItem||!qItem.id)return null;
  var arr=bmByTurn.get(qItem.id);
  if(arr&&arr.length)return arr;
  var single=bmById.get(qItem.id);
  return single?[single]:null;
}
function bmApplyRail(){
  if(typeof c==="undefined"||!c||!c.parentNode||typeof qlist!=="function")return;
  var a=qlist();
  var r=c.parentNode.querySelector(".qrb");
  if(r){
    var bs=r.querySelectorAll("button");
    for(var i=0;i<bs.length;i++){
      var matched=bmMatchesTurn(a[i]);
      if(matched)bs[i].dataset.bm="1";
      else delete bs[i].dataset.bm;
    }
  }
  var d=document.querySelector(".qd");
  if(d){
    var dbs=d.querySelectorAll("button");
    for(var j=0;j<dbs.length;j++){
      var dm=bmMatchesTurn(a[j]);
      if(dm)dbs[j].dataset.bm="1";
      else delete dbs[j].dataset.bm;
    }
  }
}
(window.tnRowDeco=window.tnRowDeco||[]).push(bmDecorateBubbles);  // 接旧消息时先补好书签行再对位置，晚一步补会把眼前内容顶下去
function bmWrapJump(){
  if(typeof qrail==="function"&&!qrail._bmWrap){
    var origRail=qrail;
    var wRail=function(){var res=origRail.apply(this,arguments);try{bmDecorateBubbles();bmApplyRail()}catch(e){}return res};
    wRail._bmWrap=1;
    qrail=wRail;
  }
  if(typeof qdir==="function"&&!qdir._bmWrap){
    var origDir=qdir;
    var wDir=function(){var res=origDir.apply(this,arguments);try{bmApplyRail()}catch(e){}return res};
    wDir._bmWrap=1;
    qdir=wDir;
  }
  if(typeof qpaint==="function"&&!qpaint._bmWrap){
    var origPaint=qpaint;
    var wPaint=function(i,a){
      var d=origPaint.apply(this,arguments);
      try{
        var t=document.querySelector(".qrt");
        var matched=a&&a[i]?bmMatchesTurn(a[i]):null;
        if(t&&matched&&matched.length){
          var qa=t.querySelector(".qa");
          if(qa){
            var notes=matched.map(function(x){return x.note?"书签 · "+x.note:"已加书签"}).slice(0,2).join(" / ");
            qa.textContent=qa.textContent?(notes+" · "+qa.textContent):notes;
            qa.hidden=false;
          }
        }
      }catch(e){}
      return d;
    };
    wPaint._bmWrap=1;
    qpaint=wPaint;
  }
}
function bmRenderPop(){
  if(!bmListEl)return;
  bmSyncTopbar();
  bmListEl.textContent="";
  if(!bmItems.length){
    var emp=document.createElement("div");emp.className="bm-empty";
    emp.textContent="还没有书签，点任意消息右下角的书签图标即可标记。";
    bmListEl.appendChild(emp);
  }else{
    bmItems.forEach(function(it){
      var row=document.createElement("div");row.className="bm-row";
      var main=document.createElement("button");main.type="button";main.className="bm-row-main";
      var top=document.createElement("span");top.className="bm-row-top";
      if(it.note){
        var chip=document.createElement("span");chip.className="bm-row-chip";chip.textContent=it.note;
        top.appendChild(chip);
      }else{
        var who=document.createElement("span");who.textContent=it.role==="me"?"我":"助手";
        top.appendChild(who);
      }
      if(it.time){
        var tm=document.createElement("span");tm.className="bm-row-time";tm.textContent=it.time;
        top.appendChild(tm);
      }
      var snip=document.createElement("span");snip.className="bm-row-snip";snip.textContent=it.snippet||"（已标记消息）";
      main.appendChild(top);main.appendChild(snip);
      main.addEventListener("click",function(){bmJump(it.id)});

      var ed=document.createElement("button");ed.type="button";ed.className="bm-ib";
      ed.title="编辑备注";ed.setAttribute("aria-label","编辑备注");ed.innerHTML=BM_ED;
      ed.addEventListener("click",function(ev){ev.stopPropagation();bmStartEdit(it.id)});

      var del=document.createElement("button");del.type="button";del.className="bm-ib";
      del.title="移除书签";del.setAttribute("aria-label","移除书签");del.innerHTML=BM_X;
      del.addEventListener("click",function(ev){ev.stopPropagation();bmRemoveById(it.id)});

      row.appendChild(main);row.appendChild(ed);row.appendChild(del);
      bmListEl.appendChild(row);
    });
  }
  if(bmNoteBar){
    bmNoteBar.hidden=!bmEditId;
    if(bmEditId&&bmNoteInp){
      var cur=bmById.get(bmEditId);
      bmNoteInp.value=(cur&&cur.note)||"";
      setTimeout(function(){if(bmNoteInp&&!bmNoteBar.hidden)bmNoteInp.focus()},10);
    }
  }
}
function bmStartEdit(id){
  bmEditId=id;
  bmRenderPop();
}
function bmFocusBubble(el){
  if(!el)return;
  if(el.querySelectorAll){
    var dets=el.querySelectorAll("details");
    for(var i=0;i<dets.length;i++)dets[i].open=true;
  }
  if(el.classList&&!el.classList.contains("open")&&el.querySelector&&el.querySelector(".more")){
    el.classList.add("open");
    if(typeof more==="function"){try{more(el)}catch(e){}}
  }
  if(bmFlashEl&&bmFlashEl.classList)bmFlashEl.classList.remove("bm-flash");
  bmFlashEl=el;
  if(el.classList)el.classList.add("bm-flash");
  clearTimeout(bmFlashT);
  bmFlashT=setTimeout(function(){if(bmFlashEl&&bmFlashEl.classList)bmFlashEl.classList.remove("bm-flash")},1800);
  if(typeof el.scrollIntoView==="function"){
    try{el.scrollIntoView({block:"center",behavior:"auto"})}catch(e){el.scrollIntoView()}
  }
  if(typeof stick!=="undefined")stick=false;
  if(typeof sync==="function")sync();
}
function bmJump(id){
  if(!id)return;
  bmClose();
  var pane0=P,jseq=++bmJumpSeq;
  var el=bmFindBubble(id);
  if(el){bmFocusBubble(el);return}
  if(typeof loadUntil==="function"){
    var tries=0;
    (function tryLoad(){
      if(jseq!==bmJumpSeq||P!==pane0)return;
      var hit=bmFindBubble(id);
      if(hit){bmFocusBubble(hit);return}
      if(typeof loading!=="undefined"&&loading){
        if(tries++<50)setTimeout(tryLoad,80);
        return;
      }
      loadUntil(id,function(found){
        if(jseq!==bmJumpSeq||P!==pane0)return;
        var node=found||bmFindBubble(id);
        if(node)bmFocusBubble(node);
      });
    })();
  }
}
function bmApplyServerItems(pane0,items){
  if(typeof P!=="string"||P!==pane0)return;
  bmItems=Array.isArray(items)?items:[];
  bmRebuildIndex();
  bmSyncTopbar();
  bmDecorateBubbles();
  bmApplyRail();
  if(bmIsOpen())bmRenderPop();
}
function bmFetchList(){
  if(!bmCanUse())return;
  var pane0=P,seq=++bmSeq;
  if(bmCtrl){try{bmCtrl.abort()}catch(e){}bmCtrl=null}
  var ctrl=typeof AbortController==="function"?new AbortController():null;
  bmCtrl=ctrl;
  fetch("/bookmarks/list",{
    method:"POST",credentials:"same-origin",
    headers:{"Content-Type":"application/json","X-Board-Token":bmTok()},
    signal:ctrl?ctrl.signal:undefined,
    body:JSON.stringify({pane:pane0})
  }).then(function(r){return r.ok?r.json().catch(function(){return null}):null}).then(function(d){
    if(seq!==bmSeq||!d||!d.ok)return;
    bmCtrl=null;
    bmApplyServerItems(pane0,d.items);
  }).catch(function(){});
}
function bmToggle(el){
  if(!bmCanUse()||!el||!el.dataset||!el.dataset.id)return;
  var pane0=P,id=el.dataset.id,seq=++bmSeq;
  if(bmCtrl){try{bmCtrl.abort()}catch(e){}bmCtrl=null}
  var payload={
    pane:pane0,id:id,turn_id:bmOwnerTurnId(el),role:bmBubbleRole(el),
    snippet:bmBubbleSnippet(el),time:bmBubbleTime(el)
  };
  fetch("/bookmarks/toggle",{
    method:"POST",credentials:"same-origin",
    headers:{"Content-Type":"application/json","X-Board-Token":bmTok()},
    body:JSON.stringify(payload)
  }).then(function(r){return r.ok?r.json().catch(function(){return null}):null}).then(function(d){
    if(seq!==bmSeq)return;
    if(!d||!d.ok){bmToast("书签保存失败，请稍后重试");return}
    if(bmEditId===id&&!d.bookmarked)bmEditId="";
    bmApplyServerItems(pane0,d.items);
  }).catch(function(){if(seq===bmSeq)bmToast("书签保存失败，请检查网络")});
}
function bmRemoveById(id){
  if(!bmCanUse()||!id)return;
  var pane0=P,seq=++bmSeq;
  if(bmCtrl){try{bmCtrl.abort()}catch(e){}bmCtrl=null}
  fetch("/bookmarks/toggle",{
    method:"POST",credentials:"same-origin",
    headers:{"Content-Type":"application/json","X-Board-Token":bmTok()},
    body:JSON.stringify({pane:pane0,id:id})
  }).then(function(r){return r.ok?r.json().catch(function(){return null}):null}).then(function(d){
    if(seq!==bmSeq)return;
    if(!d||!d.ok){bmToast("移除书签失败，请稍后重试");return}
    if(bmEditId===id)bmEditId="";
    bmApplyServerItems(pane0,d.items);
  }).catch(function(){if(seq===bmSeq)bmToast("移除书签失败，请检查网络")});
}
function bmSaveNote(){
  if(!bmCanUse()||!bmEditId||!bmNoteInp)return;
  var pane0=P,id=bmEditId,note=String(bmNoteInp.value||"").trim().slice(0,24),seq=++bmSeq;
  if(bmCtrl){try{bmCtrl.abort()}catch(e){}bmCtrl=null}
  bmEditId="";
  fetch("/bookmarks/note",{
    method:"POST",credentials:"same-origin",
    headers:{"Content-Type":"application/json","X-Board-Token":bmTok()},
    body:JSON.stringify({pane:pane0,id:id,note:note})
  }).then(function(r){return r.ok?r.json().catch(function(){return null}):null}).then(function(d){
    if(seq!==bmSeq)return;
    if(d&&d.ok)bmApplyServerItems(pane0,d.items);
    else{bmToast("备注保存失败，请稍后重试");if(bmIsOpen())bmRenderPop()}
  }).catch(function(){if(seq===bmSeq){bmToast("备注保存失败，请检查网络");if(bmIsOpen())bmRenderPop()}});
}
function bmPos(){
  if(!bmPop||!bmPop.parentNode)return;
  var host=bmPop.parentNode,ch=$("chat");
  var hr=host.getBoundingClientRect();
  var hd=host.querySelector(".head");
  var top=hd?Math.max(52,Math.round(hd.getBoundingClientRect().bottom-hr.top+8)):54;
  var blockers=document.querySelectorAll(".tn-wl:not([hidden]),#csBar:not([hidden])");
  for(var i=0;i<blockers.length;i++){
    var wr=blockers[i].getBoundingClientRect();
    if(wr.height>0&&wr.bottom>hr.top&&wr.top<hr.top+180){
      top=Math.max(top,Math.round(wr.bottom-hr.top+8));
    }
  }
  bmPop.style.top=top+"px";
  if(window.innerWidth<=899||!ch){bmPop.style.left="";bmPop.style.maxWidth="";return}
  var cr=ch.getBoundingClientRect();
  if(cr.width<=0){bmPop.style.left="";bmPop.style.maxWidth="";return}
  bmPop.style.left=Math.round(cr.left-hr.left+cr.width/2)+"px";
  bmPop.style.maxWidth=Math.max(260,Math.round(cr.width-24))+"px";
}
function bmEnsureDom(){
  var host=$("main");
  if(!host)return null;
  var exist=host.querySelector("#bmPop");
  if(exist){
    bmPop=exist;bmListEl=exist.querySelector(".bm-list");bmCntEl=exist.querySelector("#bmPopCnt");
    bmNoteBar=exist.querySelector(".bm-note-bar");bmNoteInp=exist.querySelector("#bmNoteInp");
    return bmPop;
  }
  var box=document.createElement("section");
  box.id="bmPop";box.className="bm-pop";box.hidden=true;
  box.setAttribute("role","region");box.setAttribute("aria-label","消息书签");
  box.innerHTML='<div class="bm-hd"><span class="bm-ttl">'+BM_IC+'<span>本会话书签（<span id="bmPopCnt">0</span>）</span></span>'
    +'<button type="button" class="bm-ib bm-cls" aria-label="关闭书签" title="关闭（Esc）">'+BM_X+'</button></div>'
    +'<div class="bm-list"></div>'
    +'<div class="bm-note-bar" hidden><input type="text" id="bmNoteInp" maxlength="24" placeholder="写一句短备注（留空显示首句）">'
    +'<button type="button" class="bm-note-ok">保存</button>'
    +'<button type="button" class="bm-note-no">取消</button></div>';
  host.appendChild(box);
  bmPop=box;bmListEl=box.querySelector(".bm-list");bmCntEl=box.querySelector("#bmPopCnt");
  bmNoteBar=box.querySelector(".bm-note-bar");bmNoteInp=box.querySelector("#bmNoteInp");
  box.querySelector(".bm-cls").addEventListener("click",bmClose);
  box.querySelector(".bm-note-ok").addEventListener("click",bmSaveNote);
  box.querySelector(".bm-note-no").addEventListener("click",function(){bmEditId="";bmRenderPop()});
  bmNoteInp.addEventListener("keydown",function(e){
    if(e.isComposing||e.keyCode===229)return;
    if(e.key==="Enter"){e.preventDefault();bmSaveNote()}
    else if(e.key==="Escape"){e.preventDefault();e.stopImmediatePropagation();bmEditId="";bmRenderPop()}
  });
  return bmPop;
}
function bmOpen(){
  if(!bmCanUse()||!bmEnsureDom())return;
  bmPos();
  bmRenderPop();
  bmPop.hidden=false;
}
function bmClose(){
  bmEditId="";
  if(bmPop)bmPop.hidden=true;
}
function bmMount(){
  bmClose();
  bmSeq++;bmJumpSeq++;
  if(bmCtrl){try{bmCtrl.abort()}catch(e){}bmCtrl=null}
  if(bmRo){try{bmRo.disconnect()}catch(e){}bmRo=null}
  bmItems=[];bmRebuildIndex();bmSyncTopbar();
  if(!bmCanUse())return;
  bmEnsureDom();
  bmWrapJump();
  bmDecorateBubbles();
  bmFetchList();
  var ch=$("chat");
  if(ch&&typeof ResizeObserver==="function"){
    bmRo=new ResizeObserver(function(){if(bmIsOpen())bmPos()});
    bmRo.observe(ch);
  }
  var ob=$("bmOpenBtn");
  if(ob&&!ob._bmWired){
    ob._bmWired=1;
    ob.addEventListener("click",function(){if(bmIsOpen())bmClose();else bmOpen()});
  }
  if(!window._bmEscWrap){
    window._bmEscWrap=1;
    var prevEsc=window.tnEsc;
    window.tnEsc=function(e){
      if(e&&(e.isComposing||e.keyCode===229))return prevEsc?prevEsc(e):false;
      if(bmIsOpen()){
        var inPop=bmPop&&bmPop.contains&&e&&e.target&&bmPop.contains(e.target);
        if(!inPop&&bmHasTopOverlay())return prevEsc?prevEsc(e):false;
        if(e&&e.preventDefault)e.preventDefault();
        if(e&&e.stopImmediatePropagation)e.stopImmediatePropagation();
        if(bmEditId){bmEditId="";bmRenderPop()}else bmClose();
        return true;
      }
      return prevEsc?prevEsc(e):false;
    };
  }
  if(!window._bmWinEvents&&typeof window.addEventListener==="function"){
    window._bmWinEvents=1;
    window.addEventListener("resize",function(){if(bmIsOpen())bmPos()});
    window.addEventListener("keydown",function(e){
      if(e.key==="Escape"&&!e.isComposing&&e.keyCode!==229&&bmIsOpen()){
        var inPop=bmPop&&bmPop.contains&&e.target&&bmPop.contains(e.target);
        if(!inPop&&bmHasTopOverlay())return;
        e.preventDefault();e.stopImmediatePropagation();
        if(bmEditId){bmEditId="";bmRenderPop()}else bmClose();
      }
    },true);
  }
}
if(typeof hooks!=="undefined"&&Array.isArray(hooks))hooks.push(function(){
  if(!bmCanUse())return;
  bmDecorateBubbles();bmApplyRail();
  if(bmIsOpen())bmPos();
});
mounts.push(bmMount);
window.tnBookmarks={open:bmOpen,close:bmClose,pos:bmPos,isOpen:bmIsOpen,count:function(){return bmItems.length},refreshRail:bmApplyRail};
})();
"""
)
