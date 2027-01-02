"""ui.py — 折叠工具步骤人话摘要前端（方案 A：Alma 原味单行轻字，无框零噪音，免费小模型异步补齐 + 永久缓存）。"""
from tower_app.features.web.core import mirror_icons as icons

WRENCH_SVG = icons.svg("wrench", "ts-ic")
ERR_SVG = icons.svg("alert-circle", "ts-err-ic")
CHEV_SVG = icons.svg("chevron-right", "ts-chev")

CSS = r"""
.chat .tool-summary.ts-a{
  display:inline-flex;align-items:center;gap:6px;max-width:100%;min-height:32px;
  padding:3px 6px;margin-left:-6px;border-radius:var(--r-sm,8px);
  color:var(--mute);font:400 var(--fz-s,13px)/1.45 var(--sans);
  transition:color .14s,background-color .14s;
}
.chat .tool-summary.ts-a::before,
.chat .tool-summary.ts-a[aria-expanded="true"]::before{content:none}
.chat .tool-summary.ts-a:hover{color:var(--fg);background:color-mix(in srgb,var(--fg) 4%,transparent)}
.chat .tool-summary.ts-a.has-error{color:var(--old);flex-wrap:nowrap}
.chat .tool-summary.ts-a.has-error:hover{color:var(--old)}
.chat .tool-summary.ts-a .ts-ic,
.chat .tool-summary.ts-a .ts-err-ic,
.chat .tool-summary.ts-a .ts-chev{
  width:13px;height:13px;flex:none;fill:none;stroke:currentColor;
  stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round;
}
.chat .tool-summary.ts-a .ts-ic{opacity:.82}
.chat .tool-summary.ts-a .ts-err-ic{color:var(--old);opacity:.95}
.chat .tool-summary.ts-a .ts-chev{opacity:.62;transition:transform .16s ease}
.chat .tool-summary.ts-a[aria-expanded="true"] .ts-chev{transform:rotate(90deg)}
.chat .tool-summary.ts-a .ts-txt{
  min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
}
.chat .tool-summary.ts-a .ts-err-reason{
  flex:none;max-width:48%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;
  font-size:inherit;font-weight:600;color:var(--old);
}
.chat .tool-summary.ts-a .ts-sep{flex:none;color:var(--faint)}
.chat .tool-summary.ts-a .ts-meta{
  flex:none;font-size:var(--fz-xs,12px);color:var(--faint);
  font-variant-numeric:tabular-nums;white-space:nowrap;
}
.chat .tool-summary.ts-a.has-error .ts-meta{color:color-mix(in srgb,var(--old) 70%,var(--mute))}
.chat .tool-summary.ts-a.ts-loading .ts-txt{
  background:linear-gradient(90deg,var(--mute) 0%,var(--fg) 45%,var(--mute) 90%);
  background-size:200% 100%;-webkit-background-clip:text;background-clip:text;color:transparent;
  animation:ts-shimmer 1.25s linear infinite;
}
.chat .tool-summary.ts-a.ts-ready .ts-txt{animation:ts-fade .24s ease}
@keyframes ts-shimmer{from{background-position:100% 0}to{background-position:-100% 0}}
@keyframes ts-fade{from{opacity:.35;transform:translateY(1px)}to{opacity:1;transform:none}}
@media (max-width:899px),(pointer:coarse){
  .chat .tool-summary.ts-a{min-height:40px;padding:4px 6px}
}
@media (prefers-reduced-motion:reduce){
  .chat .tool-summary.ts-a .ts-chev,
  .chat .tool-summary.ts-a.ts-loading .ts-txt,
  .chat .tool-summary.ts-a.ts-ready .ts-txt{animation:none!important;transition:none!important}
}
"""

JS = (
    """
// ---- 折叠步骤人话摘要插件（方案 A：Alma 原味单行轻字 + 免费本地小模型异步补齐 + 指纹缓存） ----
(function(){
if(window.tnToolSummary)return;
var TS_WRENCH='"""
    + WRENCH_SVG
    + """',TS_ERR='"""
    + ERR_SVG
    + """',TS_CHEV='"""
    + CHEV_SVG
    + """';
var TS_CACHE_MAX=300,TS_MAX_POLLS=14;
var tsCache={},tsCacheKeys=[],tsPending=new Set(),tsJustReady=new Set();
var tsBatchT=0,tsPollT=0,tsCtrl=null,tsSeq=0,tsPollN=0;
var tsQueuedPayloads=new Map();

function tsTok(){
  if(typeof f!=="undefined"&&f&&f.dataset&&f.dataset.tok)return f.dataset.tok;
  if(typeof document!=="undefined"&&document.body&&document.body.dataset&&document.body.dataset.csrf)return document.body.dataset.csrf;
  return "";
}
function tsCanUse(){
  return !!(tsTok()&&!window.__shareInit&&typeof P==="string"&&P);
}
function tsStoreKey(pane,gkey){return pane+"|"+gkey}
function tsGetCached(pane,gkey){return tsCache[tsStoreKey(pane,gkey)]||""}
function tsPutCached(pane,gkey,text){
  if(!text)return;
  var k=tsStoreKey(pane,gkey);
  if(!(k in tsCache)){
    tsCacheKeys.push(k);
    while(tsCacheKeys.length>TS_CACHE_MAX){delete tsCache[tsCacheKeys.shift()]}
  }
  tsCache[k]=text;
}
function tsGroupInfo(rows){
  var ids=[],running=false,failed=0,steps=[];
  for(var i=0;i<rows.length;i++){
    var r=rows[i];
    if(r.dataset&&r.dataset.id)ids.push(r.dataset.id);
    if(r.querySelector&&r.querySelector(".phase")&&r.querySelector(".phase").textContent==="进行中")running=true;
    if(r.querySelector&&(r.querySelector(".m.run")||r.querySelector(".m.wait")))running=true;
    if(r.classList&&(r.classList.contains("err")||r.querySelector&&r.querySelector(".grp.err")))failed++;
    if(steps.length>=24)continue;
    var items=r.querySelectorAll?r.querySelectorAll(".t"):[];
    if(items&&items.length){
      for(var j=0;j<items.length&&steps.length<24;j++){
        var it=items[j];
        var vEl=it.querySelector(".tl .v"),oEl=it.querySelector(".tl .o"),mEl=it.querySelector(".tl .m");
        var v=vEl?String(vEl.textContent||"").trim():"";
        var o=oEl?String(oEl.textContent||"").trim():"";
        var m=mEl?String(mEl.textContent||"").trim():"";
        if(v||o)steps.push({v:v.slice(0,16),o:o.slice(0,120),m:m.slice(0,24),err:!!(it.classList&&it.classList.contains("err"))});
      }
    }else{
      var sumi=r.querySelector&&r.querySelector(".tsum .sumi");
      if(sumi&&sumi.textContent){
        steps.push({v:"步骤",o:String(sumi.textContent).trim().slice(0,120),m:"",err:!!(r.querySelector&&r.querySelector(".grp.err"))});
      }else if(r.classList&&r.classList.contains("bg")){
        var bgParts=[];
        for(var k=0;k<r.childNodes.length;k++){
          var nd=r.childNodes[k];
          if(nd&&nd.classList&&nd.classList.contains("tool-summary"))continue;
          var s=String(nd.textContent||"").trim();
          if(s)bgParts.push(s);
        }
        var txt=bgParts.join(" ").replace(/\\s+/g," ").trim().slice(0,120);
        if(txt)steps.push({v:"后台",o:txt,m:"",err:r.classList.contains("err")});
      }
    }
  }
  var last=rows[rows.length-1],settled=false;
  if(!running&&last){
    var nx=last.nextElementSibling;
    while(nx){
      if(nx.classList&&(nx.classList.contains("done")||nx.classList.contains("me")||(nx.classList.contains("ai")&&!nx.classList.contains("img")))){
        settled=true;break;
      }
      nx=nx.nextElementSibling;
    }
    if(!settled&&typeof c!=="undefined"&&c&&c.toolIdle)settled=true;
  }
  var ctx="";
  if(rows[0]){
    var pv=rows[0].previousElementSibling,hops=0;
    while(pv&&hops<16){
      if(pv.classList&&pv.classList.contains("me")){
        ctx=String(pv.textContent||"").replace(/\\s+/g," ").trim().slice(0,160);
        break;
      }
      pv=pv.previousElementSibling;hops++;
    }
  }
  var gkey=ids.length?("g:"+ids[0]+":"+ids.length+":"+ids[ids.length-1]):"";
  return {gkey:gkey,ids:ids,steps:steps,context:ctx,running:running,settled:settled,failed:failed,count:rows.length};
}
function tsRenderBtn(btn,rows,info){
  if(!btn||!info)return;
  var freshRaw=!btn.querySelector(".ts-txt")&&!btn.querySelector(".ts-err-reason");
  var termReason="",origText="",origSmallTxt="";
  if(freshRaw){
    var origStrong=btn.querySelector("strong"),origSmall=btn.querySelector("small");
    termReason=origStrong?String(origStrong.textContent||"").trim():"";
    origSmallTxt=origSmall?String(origSmall.textContent||"").trim():"";
    origText=String(btn.textContent||"").trim();
    btn.dataset.tsReason=termReason;
    btn.dataset.tsOrig=origText;
    btn.dataset.tsSmall=origSmallTxt;
  }else{
    termReason=btn.dataset.tsReason||"";
    origText=btn.dataset.tsOrig||"";
    origSmallTxt=btn.dataset.tsSmall||"";
  }
  var pane0=typeof P==="string"?P:"";
  var summary=info.gkey?tsGetCached(pane0,info.gkey):"";
  var isPending=!!(info.gkey&&tsPending.has(info.gkey)&&!summary);
  var isReady=!!(info.gkey&&tsJustReady.has(info.gkey)&&summary);

  btn.classList.add("ts-a");
  btn.classList.toggle("ts-loading",isPending&&!termReason);
  btn.classList.toggle("ts-ready",isReady);
  if(info.gkey)btn.dataset.tsKey=info.gkey;

  var metaParts=[info.count+" 组"];
  var metaSrc=(origSmallTxt||"")+" "+(origText||"");
  var mGrpFail=metaSrc.match(/(\\d+\\s*组失败)/);
  if(mGrpFail)metaParts.push(mGrpFail[1]);
  if(info.running)metaParts.push("进行中");
  var mStep=metaSrc.match(/(\\d+\\s*步没成)/);
  if(mStep)metaParts.push(mStep[1]);
  var metaTxt=metaParts.join(" · ");
  var frag=document.createDocumentFragment();
  var leadWrap=document.createElement("span");
  leadWrap.innerHTML=termReason?TS_ERR:TS_WRENCH;
  if(leadWrap.firstChild)frag.appendChild(leadWrap.firstChild);

  if(termReason){
    var st=document.createElement("strong");st.className="ts-err-reason";st.textContent=termReason;
    frag.appendChild(st);
    if(summary){
      var sep=document.createElement("span");sep.className="ts-sep";sep.textContent="·";
      var tx=document.createElement("span");tx.className="ts-txt";tx.textContent=summary;
      frag.appendChild(sep);frag.appendChild(tx);
    }
  }else{
    var mainTxt=document.createElement("span");mainTxt.className="ts-txt";
    mainTxt.textContent=summary||"执行过程";
    frag.appendChild(mainTxt);
  }

  var metaEl=document.createElement("span");metaEl.className="ts-meta";metaEl.textContent=metaTxt;
  frag.appendChild(metaEl);

  if(!termReason&&info.failed>0){
    var ew=document.createElement("span");ew.innerHTML=TS_ERR;
    if(ew.firstChild)frag.appendChild(ew.firstChild);
  }
  var cw=document.createElement("span");cw.innerHTML=TS_CHEV;
  if(cw.firstChild)frag.appendChild(cw.firstChild);

  btn.replaceChildren(frag);
  btn.title=summary?(summary+"（"+metaTxt+"）"):origText;
}
function tsDecorate(btn,rows){
  if(!btn||!rows||!rows.length)return;
  var info=tsGroupInfo(rows);
  tsRenderBtn(btn,rows,info);
  var pane0=typeof P==="string"?P:"";
  if(tsCanUse()&&info.gkey&&info.settled&&info.steps.length&&!tsGetCached(pane0,info.gkey)&&!tsPending.has(info.gkey)){
    tsQueuedPayloads.set(info.gkey,{key:info.gkey,ids:info.ids,steps:info.steps,context:info.context});
    tsScheduleBatch();
  }
}
function tsRefreshVisible(){
  if(typeof c==="undefined"||!c||typeof toolTurns!=="function")return;
  var groups=toolTurns(c.children);
  for(var i=0;i<groups.length;i++){
    var rows=groups[i],btn=null;
    for(var j=0;j<rows.length;j++){
      var b=rows[j].querySelector&&rows[j].querySelector(".tool-summary");
      if(b){btn=b;break}
    }
    if(btn){
      var info=tsGroupInfo(rows);
      var pane0=typeof P==="string"?P:"";
      var summary=info.gkey?tsGetCached(pane0,info.gkey):"";
      if(summary||tsPending.has(info.gkey)||!btn.classList.contains("ts-a")||btn.classList.contains("ts-loading")||btn.classList.contains("ts-ready")){
        // 先保留原错误 reason，仅刷新摘要部分
        if(!btn.classList.contains("ts-a")){
          tsRenderBtn(btn,rows,info);
        }else{
          var isPending=!!(info.gkey&&tsPending.has(info.gkey)&&!summary);
          var isReady=!!(info.gkey&&tsJustReady.has(info.gkey)&&summary);
          btn.classList.toggle("ts-loading",isPending&&!btn.querySelector(".ts-err-reason"));
          btn.classList.toggle("ts-ready",isReady);
          if(summary){
            var tx=btn.querySelector(".ts-txt");
            if(tx){
              tx.textContent=summary;
            }else if(btn.querySelector(".ts-err-reason")){
              var sep=document.createElement("span");sep.className="ts-sep";sep.textContent="·";
              var ntx=document.createElement("span");ntx.className="ts-txt";ntx.textContent=summary;
              var meta=btn.querySelector(".ts-meta");
              if(meta){btn.insertBefore(sep,meta);btn.insertBefore(ntx,meta)}
            }
            var mEl=btn.querySelector(".ts-meta");
            btn.title=summary+(mEl?"（"+mEl.textContent+"）":"");
          }
        }
      }
    }
  }
}
function tsCancelNet(){
  tsSeq++;
  clearTimeout(tsBatchT);tsBatchT=0;
  clearTimeout(tsPollT);tsPollT=0;
  tsPollN=0;
  tsQueuedPayloads.clear();
  tsPending.clear();
  if(tsCtrl){try{tsCtrl.abort()}catch(e){}tsCtrl=null}
}
function tsSendBatch(payloads,generate){
  if(!tsCanUse()||!payloads.length)return;
  var pane0=P,seq=++tsSeq;
  if(tsCtrl){try{tsCtrl.abort()}catch(e){}tsCtrl=null}
  var sentKeys=new Set();
  payloads.forEach(function(x){if(x&&x.key)sentKeys.add(x.key)});
  var ctrl=typeof AbortController==="function"?new AbortController():null;
  tsCtrl=ctrl;
  fetch("/tool-summary/batch",{
    method:"POST",
    credentials:"same-origin",
    headers:{"Content-Type":"application/json","X-Board-Token":tsTok()},
    signal:ctrl?ctrl.signal:undefined,
    body:JSON.stringify({pane:pane0,groups:payloads,generate:!!generate})
  }).then(function(r){
    return r.ok?r.json().catch(function(){return null}):null;
  }).then(function(d){
    if(seq!==tsSeq||typeof P!=="string"||P!==pane0)return;
    tsCtrl=null;
    if(!d||!d.ok){
      sentKeys.forEach(function(k){tsPending.delete(k)});
      tsRefreshVisible();
      return;
    }
    var sums=d.summaries||{};
    var newly=[];
    Object.keys(sums).forEach(function(k){
      var v=String(sums[k]||"").trim();
      if(!v)return;
      var wasPending=tsPending.has(k);
      tsPending.delete(k);
      if(!tsGetCached(pane0,k)&&wasPending){
        tsJustReady.add(k);
        newly.push(k);
      }
      tsPutCached(pane0,k,v);
    });
    var nextPend=new Set(Array.isArray(d.pending)?d.pending:[]);
    sentKeys.forEach(function(k){if(!nextPend.has(k))tsPending.delete(k)});
    nextPend.forEach(function(k){if(!tsGetCached(pane0,k))tsPending.add(k)});
    tsRefreshVisible();
    if(newly.length){
      setTimeout(function(){newly.forEach(function(k){tsJustReady.delete(k)})},320);
    }
    if(tsPending.size>0&&tsPollN<TS_MAX_POLLS&&!(typeof document!=="undefined"&&document.hidden)){
      tsPollN++;
      var delay=tsPollN<=4?1000:1600;
      clearTimeout(tsPollT);
      tsPollT=setTimeout(function(){
        tsPollT=0;
        if(typeof P!=="string"||P!==pane0||!tsPending.size)return;
        var pollGroups=[];
        if(typeof c!=="undefined"&&c&&typeof toolTurns==="function"){
          toolTurns(c.children).forEach(function(rows){
            var info=tsGroupInfo(rows);
            if(info.gkey&&tsPending.has(info.gkey))pollGroups.push({key:info.gkey,ids:info.ids});
          });
        }
        if(pollGroups.length)tsSendBatch(pollGroups,false);
        else{tsPending.clear();tsRefreshVisible()}
      },delay);
    }else if(tsPending.size>0){
      tsPending.clear();
      tsRefreshVisible();
    }
  }).catch(function(){
    if(seq!==tsSeq||typeof P!=="string"||P!==pane0)return;
    tsCtrl=null;
    sentKeys.forEach(function(k){tsPending.delete(k)});
    tsRefreshVisible();
  });
}
function tsScheduleBatch(){
  clearTimeout(tsBatchT);
  tsBatchT=setTimeout(function(){
    tsBatchT=0;
    if(!tsQueuedPayloads.size||!tsCanUse())return;
    var batch=Array.from(tsQueuedPayloads.values()).slice(0,40);
    tsQueuedPayloads.clear();
    var have=new Set(batch.map(function(x){return x.key}));
    if(tsPending.size&&typeof c!=="undefined"&&c&&typeof toolTurns==="function"){
      toolTurns(c.children).forEach(function(rows){
        if(batch.length>=40)return;
        var info=tsGroupInfo(rows);
        if(info.gkey&&tsPending.has(info.gkey)&&!have.has(info.gkey)){
          have.add(info.gkey);
          batch.push({key:info.gkey,ids:info.ids});
        }
      });
    }
    tsPollN=0;
    tsSendBatch(batch,true);
  },60);
}
function tsWrapPaint(){
  if(typeof paintToolTurn==="function"&&!paintToolTurn._tsWrap){
    var orig=paintToolTurn;
    var wrapped=function(rows,expanded,key){
      var btn=orig(rows,expanded,key);
      try{tsDecorate(btn,rows)}catch(e){}
      return btn;
    };
    wrapped._tsWrap=1;
    paintToolTurn=wrapped;
  }
}
function tsScanAll(){
  if(typeof c==="undefined"||!c||typeof toolTurns!=="function")return;
  var groups=toolTurns(c.children);
  for(var i=0;i<groups.length;i++){
    var rows=groups[i],btn=null;
    for(var j=0;j<rows.length;j++){
      var b=rows[j].querySelector&&rows[j].querySelector(".tool-summary");
      if(b){btn=b;break}
    }
    if(btn)tsDecorate(btn,rows);
  }
}
function tsMount(){
  tsCancelNet();
  tsWrapPaint();
  tsScanAll();
  if(!window._tsVisWired&&typeof document!=="undefined"&&typeof document.addEventListener==="function"){
    window._tsVisWired=1;
    document.addEventListener("visibilitychange",function(){
      if(!document.hidden&&tsCanUse())tsScanAll();
    });
  }
}
mounts.push(tsMount);
window.tnToolSummary={scan:tsScanAll,cacheSize:function(){return tsCacheKeys.length},pendingCount:function(){return tsPending.size}};
})();
"""
)
