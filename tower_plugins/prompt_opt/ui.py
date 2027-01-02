"""ui.py — 指令润色插件前端交互（方案 C：停顿防抖自动原地替换 + 语音助手同款全框四色流光 + 待发附件感知 + 跨会话自动发送 + 一键/⌘Z 撤销）。"""
from tower_app.features.web.core import mirror_icons as icons
from tower_plugins.prompt_opt import ui_att, ui_css, ui_handoff, ui_intent, ui_send

SPARKLE_SVG = icons.svg("sparkles")
SPIN_SVG = icons.svg("loader-2")
UNDO_SVG = icons.svg("rotate-ccw")

CSS = ui_css.CSS

JS = (
    """
// ---- 指令润色插件（方案 C：停顿自动原地替换 + 全输入框语音同款四色流光 + 附件感知 + ⌘Z/一键撤销） ----
(function(){
if(window.tnPromptOpt)return;
var PO_IC='"""
    + SPARKLE_SVG
    + """',PO_SP='"""
    + SPIN_SVG
    + """',PO_UN='"""
    + UNDO_SVG
    + """';
var PO_AUTO_KEY="tn-po-auto",PO_BULK_MS=160,PO_TYPE_MS=900,PO_BULK_MIN_DELTA=4;
var PO_SHORT_RE=/^(好|好的|可以|行|中|嗯|哦|对|是|收到|明白|没问题|选\\s*[a-dA-D1-9]|继续|合|合并|部|部署|停|停止|取消|算了|确认|同意|跳过|不用|不用了|知道了|可以了)[。！!？?，,]*$/;
var PO_SYS_RE=/^〔(等你|引用|任务|讲解页)〕/;
var PO_PATH_RE=/^(https?:\\/\\/|~\\/|\\/[^\\/\\s]+\\/[^\\s]+)/;
var PO_CODE_RE=/```|Traceback \\(most recent call last\\)|\\b(Error|Exception):|^\\s{2,}(at |File ")|^diff --git|^@@\\s*-/m;

var poBtn=null,poUndo=null,poBusy=false,poBusyAuto=false,poCtrl=null,poReqSeq=0,poActiveJob=null;
var poPrev=null,poAfter="",poLastAutoKey="",poNoteT=0,poDebT=0,poDebRaw=null,poDoneT=0;
var poAuto=true,poComposing=false,poSuppressInput=false,poLastLen=0,poCompStartLen=0,poCompEndVal="",poCompEndAt=0;
var poLastAttSig="",poLastAttCount=0,poAttObs=null;
var poSendQueued=false,poSendPane="",poWaitNoteMsg="";
"""
    + ui_att.ATT_HELPER_JS
    + ui_send.SEND_HELPER_JS
    + ui_handoff.HANDOFF_JS
    + ui_intent.INTENT_JS
    + """
try{poAuto=localStorage.getItem(PO_AUTO_KEY)!=="0"}catch(e){poAuto=true}

function poSaveAuto(){try{localStorage.setItem(PO_AUTO_KEY,poAuto?"1":"0")}catch(e){}}
function poCanUse(){
  return !!(typeof f!=="undefined"&&f&&!f.classList.contains("st-say-main")&&typeof t!=="undefined"&&t&&!window.__shareInit&&f.dataset&&f.dataset.tok&&f.dataset.canSend!=="0");
}
function poDraftOk(){
  if(!t)return false;
  var v=String(t.value||"").trim();
  return v.length>=2&&v.charAt(0)!=="/"&&v.charAt(0)!=="!";
}
function poAutoSkipReason(raw,hasAtt){
  var s=String(raw||"").trim();
  if(!s)return "empty";
  if(PO_PATH_RE.test(s)&&!/\\s/.test(s))return "path";
  if(s.charAt(0)==="/"||s.charAt(0)==="!"||PO_SYS_RE.test(s))return "cmd";
  if(PO_SHORT_RE.test(s))return "short";
  var minLen=(typeof hasAtt==="boolean"?hasAtt:poAttCount()>0)?4:8;
  if(s.length<minLen||s.length>1200)return "len";
  if(PO_CODE_RE.test(s))return "code";
  var lines=s.split("\\n");
  if(lines.length>=4){
    var codeLines=0;
    for(var i=0;i<lines.length;i++){
      if(/^\\s{2,}|[{};]|=>/.test(lines[i]))codeLines++;
    }
    if(codeLines>=3)return "code";
  }
  return "";
}
function poIsTouch(){
  return typeof matchMedia==="function"&&matchMedia("(pointer:coarse)").matches;
}
function poWaitHint(){
  return poIsTouch()?"润色完成后自动发送（点此取消）":"润色完成后自动发送（按 Esc 取消）";
}
function poClearWaitNote(){
  var n=$("saymsg");
  if(n&&n.classList)n.classList.remove("po-wait-cancel");
  if(!poWaitNoteMsg)return;
  if(n&&n.textContent===poWaitNoteMsg){
    clearTimeout(poNoteT);
    n.textContent="";
  }
  poWaitNoteMsg="";
}
function poCancelQueuedSend(){
  if(!poHolding())return false;
  poWantClear();poAbort();poSync();
  poNote("已取消自动发送，草稿已保留",2600);
  return true;
}
function poNote(msg,ms){
  var n=$("saymsg");if(!n)return;
  clearTimeout(poNoteT);
  n.textContent=msg;
  poNoteT=setTimeout(function(){if(n.textContent===msg){n.textContent="";if(msg===poWaitNoteMsg){poWaitNoteMsg="";if(n.classList)n.classList.remove("po-wait-cancel")}}},ms||4000);
}
function poSetGlow(st){
  clearTimeout(poDoneT);
  if(!f)return;
  f.classList.remove("po-polishing","po-done");
  if(st==="polishing"){
    f.classList.add("po-polishing");
  }else if(st==="done"){
    void f.offsetWidth;
    f.classList.add("po-done");
    poDoneT=setTimeout(function(){if(f)f.classList.remove("po-done")},880);
  }
}
function poSetSendWait(on){
  if(!on)poClearWaitNote();
  if(!f)return;
  f.classList.toggle("po-send-wait",!!on);
  var n=$("saymsg");
  if(n&&n.classList)n.classList.toggle("po-wait-cancel",!!on);
  var sb=f.querySelector("button[type=submit]");
  if(sb){
    if(on){
      sb.title=poIsTouch()?"润色完成后将自动发送（点提示或星标取消）":"润色完成后将自动发送（按 Esc 取消）";
      sb.setAttribute("aria-label","润色完成后将自动发送");
    }else{
      sb.removeAttribute("title");
      sb.setAttribute("aria-label","发送");
    }
  }
}
function poFlushSend(pane0){
  var curPane=typeof P==="string"?P:"";
  if(curPane!==pane0||!f||!f.isConnected||!poCanUse())return;
  f.dataset.poSendNow="1";
  try{
    if(typeof f.requestSubmit==="function")f.requestSubmit();
    else f.dispatchEvent(new Event("submit",{bubbles:true,cancelable:true}));
  }finally{delete f.dataset.poSendNow}
  poTrace(t&&String(t.value||"").trim()?"flush_refused":"flush",0);  // 框里还有字：核心没收，它自己会写原因
}
function poAbort(){
  poReqSeq++;
  clearTimeout(poDebT);poDebT=0;poDebRaw=null;
  if(poActiveJob){poActiveJob.cancelled=true;poActiveJob.queued=false;poActiveJob=null}
  poSendQueued=false;poSendPane="";
  poSetSendWait(false);
  if(poCtrl){try{poCtrl.abort()}catch(e){}poCtrl=null}
  poBusy=false;poBusyAuto=false;
  poSetGlow("idle");
}
function poClearUndo(){
  poPrev=null;
  if(poUndo)poUndo.hidden=true;
}
function poSync(){
  var curAttSig=poAttSig(),curAttCnt=poAttCount();
  if(curAttSig!==poLastAttSig){
    var removed=curAttCnt<poLastAttCount;
    poLastAttSig=curAttSig;
    poLastAttCount=curAttCnt;
    if(removed){
      clearTimeout(poDebT);poDebT=0;poDebRaw=null;
      if(poBusyAuto||poSendQueued)poAbort();
    }else if(curAttCnt>0&&poAuto&&!poComposing&&poCanUse()&&t){
      var baseRaw=(poPrev!==null&&t.value===poAfter)?poPrev:t.value;
      if(!poAutoSkipReason(baseRaw,true)&&(baseRaw+"\\0"+curAttSig)!==poLastAutoKey){
        if(poBusyAuto||poSendQueued)poAbort();
        if(!poBusy)poScheduleAuto(PO_BULK_MS,baseRaw);
      }
    }
  }
  if(!poBtn)return;
  poBtn.classList.toggle("auto-on",poAuto&&poCanUse());
  if(poBusy){
    poBtn.disabled=false;
    poBtn.classList.add("busy");
    poBtn.setAttribute("aria-busy","true");
    poBtn.title=poSendQueued?"润色完成后将自动发送（点击取消）":(poBusyAuto?"自动润色中…（点击取消）":"润色中…（再次点击取消）");
    poBtn.setAttribute("aria-label","取消润色");
    if(poBtn._ic!==2){poBtn._ic=2;poBtn.innerHTML=PO_SP}
  }else{
    var can=poCanUse(),ok=can&&poDraftOk(),empty=can&&!String((t&&t.value)||"").trim();
    poBtn.disabled=!(ok||empty);
    poBtn.classList.remove("busy");
    poBtn.removeAttribute("aria-busy");
    poBtn.title=ok?(poAuto?"立即润色指令（自动润色已开 · 空框点可关）":"一键润色指令（自动润色已关 · 空框点可开）")
      :(poAuto?"自动润色已开（点击关闭）":"自动润色已关（点击开启）");
    poBtn.setAttribute("aria-label",empty?(poAuto?"关闭自动润色":"开启自动润色"):"润色指令");
    if(poBtn._ic!==1){poBtn._ic=1;poBtn.innerHTML=PO_IC}
  }
  if(poUndo)poUndo.hidden=!(poPrev!==null&&!poBusy&&poCanUse());
}
function poFireInput(){
  if(!t)return;
  poSuppressInput=true;
  try{
    if(typeof inFire==="function")inFire();
    else t.dispatchEvent(new Event("input",{bubbles:true}));
  }finally{poSuppressInput=false}
}
function poRequest(isAuto,overrideRaw,queueSend){
  if(!poCanUse())return false;
  var curVal=t.value,raw=(typeof overrideRaw==="string"&&overrideRaw)?overrideRaw:curVal;
  var pane0=typeof P==="string"?P:"";
  var attSig=poAttSig(),hasAtt=poAttCount()>0,autoKey=raw+"\\0"+attSig;
  var keepPrev=(typeof overrideRaw==="string"&&overrideRaw&&poPrev===overrideRaw&&curVal===poAfter);
  if(isAuto){
    if(poComposing||poBusy||autoKey===poLastAutoKey||(curVal===poAfter&&!keepPrev)||poAutoSkipReason(raw,hasAtt))return false;
    poLastAutoKey=autoKey;
  }
  var seq=++poReqSeq;
  var ctrl=typeof AbortController==="function"?new AbortController():null;
  var job={
    seq:seq,ctrl:ctrl,pane:pane0,tok:f.dataset.tok,desktop:f.dataset.codex==="1",
    identity:typeof scIdentity==="function"?scIdentity():"",
    draftKey:typeof dk==="function"?dk():"",
    pdKey:typeof pdKey==="function"?pdKey():"",pd:[],topicRef:"",
    raw:raw,curVal:curVal,attSig:attSig,files:[],queued:false,detached:false,cancelled:false,sendId:""
  };
  poActiveJob=job;
  poCtrl=ctrl;poBusy=true;poBusyAuto=!!isAuto;
  if(queueSend)poArmJobQueue(job);
  poSetGlow("polishing");
  poSync();
  poCollectAttachments().then(function(attPayload){
    if(job.cancelled)return null;
    if(!job.detached){
      if(seq!==poReqSeq)return null;
      var curPane=typeof P==="string"?P:"";
      if(curPane!==pane0||!t||t.value!==curVal||poAttSig()!==attSig){
        poAbort();poSync();
        return null;
      }
    }
    var payload={pane:job.pane,draft:job.raw,auto:!!isAuto};
    if(attPayload&&attPayload.length)payload.attachments=attPayload;
    return fetch("/prompt-opt/run",{
      method:"POST",
      credentials:"same-origin",
      headers:{"Content-Type":"application/json","X-Board-Token":job.tok},
      signal:ctrl?ctrl.signal:undefined,
      body:JSON.stringify(payload)
    }).then(function(r){
      return r.json().catch(function(){return {ok:false,error:"润色接口返回异常（"+r.status+"）"}}).then(function(d){return {ok:r.ok&&d&&d.ok,d:d}})
    });
  }).then(function(res){
    if(!res||job.cancelled)return;
    if(job.detached){
      var bgOut=res.ok?String((res.d&&res.d.prompt)||"").trim():"";
      poDeliverDetached(job,bgOut||job.raw);
      return;
    }
    if(seq!==poReqSeq)return;
    var wantSend=job.queued&&poSendQueued&&poSendPane===pane0;
    poActiveJob=null;poCtrl=null;poBusy=false;poBusyAuto=false;poSendQueued=false;poSendPane="";poSetSendWait(false);
    var curPane=typeof P==="string"?P:"";
    if(curPane!==pane0||!t||t.value!==curVal||poAttSig()!==attSig){
      poSetGlow("idle");poSync();
      return;
    }
    if(!res.ok){
      poSetGlow("idle");poSync();
      if(wantSend){
        poNote("润色暂不可用，已自动发送原文",3000);
        poFlushSend(pane0);
        return;
      }
      if(!isAuto)poNote((res.d&&res.d.error)||"润色失败，请稍后重试",4500);
      return;
    }
    var out=String((res.d&&res.d.prompt)||"").trim();
    if(!out||out===curVal.trim()||out===raw.trim()){
      poSetGlow("idle");poSync();
      if(wantSend){poFlushSend(pane0);return}
      if(!isAuto&&!out)poNote("润色结果为空，已保留原文",3500);
      return;
    }
    if(!keepPrev)poPrev=raw;
    poAfter=out;
    t.value=out;
    poFireInput();
    if(wantSend){
      poSetGlow("idle");poSync();
      poFlushSend(pane0);
      return;
    }
    if(document.activeElement===t){try{t.setSelectionRange(out.length,out.length)}catch(e){}}
    poSetGlow("done");
    poSync();
    var srcs=Array.isArray(res.d.sources)?res.d.sources.slice(0,5):[];
    var prefix=isAuto?"已自动润色":"已润色";
    if(Date.now()-poToldAt>5000)poNote(srcs.length?prefix+"（"+srcs.join(" · ")+"），可点撤销或 ⌘Z 还原":prefix+"，可点撤销或 ⌘Z 还原",4200);
  }).catch(function(err){
    if(job.cancelled)return;
    if(job.detached){
      poDeliverDetached(job,job.raw);
      return;
    }
    if(seq!==poReqSeq)return;
    var wantSend=job.queued&&poSendQueued&&poSendPane===pane0;
    poActiveJob=null;poCtrl=null;poBusy=false;poBusyAuto=false;poSendQueued=false;poSendPane="";poSetSendWait(false);
    poSetGlow("idle");poSync();
    var curPane=typeof P==="string"?P:"";
    if(wantSend&&curPane===pane0&&t&&t.value===curVal&&poAttSig()===attSig){
      poNote("润色超时，已自动发送原文",3000);
      poFlushSend(pane0);
      return;
    }
    if(isAuto||(err&&err.name==="AbortError"))return;
    poNote("润色请求失败，请检查小模型服务",4500);
  });
  return true;
}
function poAutoDelay(delta,inputType){
  var it=String(inputType||"");
  if(delta>=PO_BULK_MIN_DELTA||it==="insertFromPaste"||it==="insertFromDrop"||it==="insertDictationResult"||it==="insertReplacementText")return PO_BULK_MS;
  return PO_TYPE_MS;
}
function poScheduleAuto(delayMs,overrideRaw,queueSend){
  clearTimeout(poDebT);poDebT=0;poDebRaw=null;
  if(!poAuto||poComposing||!poCanUse())return;
  var curVal=t?t.value:"",raw=(typeof overrideRaw==="string"&&overrideRaw)?overrideRaw:curVal;
  var attSig=poAttSig(),hasAtt=poAttCount()>0,autoKey=raw+"\\0"+attSig;
  var keepPrev=(typeof overrideRaw==="string"&&overrideRaw&&poPrev===overrideRaw&&curVal===poAfter);
  if(!raw||autoKey===poLastAutoKey||(curVal===poAfter&&!keepPrev)||poAutoSkipReason(raw,hasAtt))return;
  poDebRaw=typeof overrideRaw==="string"?overrideRaw:null;
  var wait=typeof delayMs==="number"?delayMs:PO_TYPE_MS;
  poDebT=setTimeout(function(){
    var r0=poDebRaw;
    poDebT=0;poDebRaw=null;
    poRequest(true,r0,!!queueSend);
  },wait);
}
function poToggleAuto(silent){
  poAuto=!poAuto;
  poSaveAuto();
  if(!poAuto){
    clearTimeout(poDebT);poDebT=0;
    if(poBusyAuto)poAbort();
  }else{
    poScheduleAuto();
  }
  poSync();
  if(!silent)poNote(poAuto?"已开启自动润色（停顿自动原地润色）":"已关闭自动润色（仍可手动点星标润色）",2800);
}
function poRun(){
  if(!poCanUse())return;
  if(poWant&&poWant.job){poCancelQueuedSend();return}
  if(poBusy){poAbort();poSync();poNote("已取消润色",2200);return}
  if(!String(t.value||"").trim()){poToggleAuto(false);return}
  if(!poDraftOk())return;
  clearTimeout(poDebT);poDebT=0;
  poRequest(false);
}
function poDoUndo(){
  if(poPrev===null||!t)return;
  var orig=poPrev;
  poClearUndo();poAfter="";poLastAutoKey=orig+"\\0"+poAttSig();
  t.value=orig;
  poFireInput();
  t.focus();
  try{t.setSelectionRange(orig.length,orig.length)}catch(e){}
  poSync();
  poNote("已撤销润色，恢复原文",2500);
}
function poEnsureGlowNodes(){
  if(!f)return;
  if(!f.querySelector(".po-halo")){
    var h=document.createElement("span");h.className="po-halo";h.setAttribute("aria-hidden","true");
    f.insertBefore(h,f.firstChild);
  }
  if(!f.querySelector(".po-ring")){
    var r=document.createElement("span");r.className="po-ring";r.setAttribute("aria-hidden","true");
    f.insertBefore(r,f.firstChild);
  }
}
function poMount(){
  var left=poWantLeave();
  poDetachActiveJob();
  poWantCarry(left);
  poAbort();
  poKeyed=0;
  poClearUndo();
  if(poAttObs){try{poAttObs.disconnect()}catch(e){}poAttObs=null}
  poLastAutoKey="";poAfter="";poComposing=false;poLastLen=t?String(t.value||"").length:0;poCompStartLen=poLastLen;
  poLastAttSig=poAttSig();poLastAttCount=poAttCount();
  poBtn=null;poUndo=null;
  poHandoffWatch();
  if(!poCanUse())return;
  poEnsureGlowNodes();
  var attBox=$("atts");
  if(attBox&&typeof MutationObserver==="function"){
    poAttObs=new MutationObserver(function(){poSync()});
    poAttObs.observe(attBox,{childList:true,subtree:true,attributes:true,attributeFilter:["hidden"]});
  }
  var noteEl=$("saymsg");
  if(noteEl&&!noteEl._poClickWired){
    noteEl._poClickWired=1;
    noteEl.addEventListener("click",function(){if(poHolding())poCancelQueuedSend()});
  }
  var oldU=f.querySelector("#poUndo"),oldB=f.querySelector("#poBtn");
  if(oldU)oldU.remove();
  if(oldB)oldB.remove();
  poUndo=document.createElement("button");
  poUndo.type="button";
  poUndo.id="poUndo";
  poUndo.className="po-undo";
  poUndo.hidden=true;
  poUndo.title="撤销润色，恢复原文（或按 ⌘Z）";
  poUndo.setAttribute("aria-label","撤销润色");
  poUndo.innerHTML=PO_UN+"<span>撤销</span>";
  poUndo.addEventListener("click",poDoUndo);

  poBtn=document.createElement("button");
  poBtn.type="button";
  poBtn.id="poBtn";
  poBtn.className="po-btn";
  poBtn.addEventListener("click",poRun);

  var anchor=$("ctxr")||f.querySelector("button[type=submit]");
  if(anchor&&anchor.parentNode===f){
    f.insertBefore(poUndo,anchor);
    f.insertBefore(poBtn,anchor);
  }else{
    f.appendChild(poUndo);
    f.appendChild(poBtn);
  }
  if(!t._poWired){
    t._poWired=1;
    t.addEventListener("compositionstart",function(e){poComposing=true;poCompStartLen=String(t.value||"").length;clearTimeout(poDebT);poDebT=0;poDebRaw=null;poQueueTouched(e);poWantStart();if(poBusy||poSendQueued)poAbort();if(poWant&&poWant.job)poWantTell();poSync()});
    t.addEventListener("compositionend",function(e){
      poComposing=false;
      var cur=String(t.value||""),delta=cur.length-poCompStartLen;
      poLastLen=cur.length;
      poCompEndVal=cur;poCompEndAt=Date.now();
      poScheduleAuto(poAutoDelay(delta,""));
      poWantComposed(e&&e.data);
    });
    t.addEventListener("input",function(e){
      var cur=String(t.value||"");
      if(poSuppressInput){poLastLen=cur.length;return}
      var delta=cur.length-poLastLen;
      poLastLen=cur.length;
      if(delta===0&&cur===poCompEndVal&&Date.now()-poCompEndAt<80){poSync();return}
      if(poPrev!==null&&!cur.trim())poClearUndo();
      if(poAfter&&cur!==poAfter)poAfter="";
      if(poSendQueued&&poActiveJob&&cur===poActiveJob.curVal){poSync();return}  // 输入法补报一次，字没变：排着的照发
      if(!poComposing)poQueueTouched(e);
      if(poBusy||poSendQueued)poAbort();
      poSync();
      poScheduleAuto(poAutoDelay(delta,e&&e.inputType));
      poWantInput(e);
    });
    t.addEventListener("keydown",function(e){
      poWantKey(e);
      if(e.isComposing||e.keyCode===229)return;
      if((e.metaKey||e.ctrlKey)&&!e.shiftKey&&!e.altKey&&String(e.key||"").toLowerCase()==="z"&&poPrev!==null&&t.value===poAfter){
        e.preventDefault();e.stopImmediatePropagation();poDoUndo();
      }
    },true);
  }
  if(!f._poWired){
    f._poWired=1;
    f.addEventListener("submit",function(e){
      if(f.dataset.poSendNow==="1"){
        delete f.dataset.poSendNow;
        poSentAt=Date.now();poAbort();poClearUndo();poLastAutoKey="";poAfter="";poLastLen=0;poLastAttSig=poAttSig();poLastAttCount=poAttCount();poSync();
        return;
      }
      if(typeof esBusy!=="undefined"&&esBusy)return;
      if(!poCanUse())return;
      var cur=String(t.value||"");
      if(!cur.trim()&&!poAttCount()&&!(typeof pdPick==="function"&&pdPick().length)){if(Date.now()-poSentAt>PO_RESEND_MS)poWantSet("empty");return}  // 字还没到就按了：到了再发
      poWantClear();
      if(poBusy){
        e.preventDefault();e.stopImmediatePropagation();
        if(!poSendQueued&&poActiveJob){
          poArmJobQueue(poActiveJob);
          poSync();
        }
        return;
      }
      if(poDebT&&poAuto&&!poComposing){
        var raw=(typeof poDebRaw==="string"&&poDebRaw)?poDebRaw:cur;
        clearTimeout(poDebT);poDebT=0;poDebRaw=null;
        if(!poAutoSkipReason(raw,poAttCount()>0)&&poRequest(true,raw!==cur?raw:undefined,true)){
          e.preventDefault();e.stopImmediatePropagation();
          return;
        }
      }
      poSentAt=Date.now();poAbort();poClearUndo();poLastAutoKey="";poAfter="";poLastLen=0;poLastAttSig=poAttSig();poLastAttCount=poAttCount();poSync();
    },true);
  }
  if(!window._poEscWrap){
    window._poEscWrap=1;
    var prevEsc=window.tnEsc;
    window.tnEsc=function(e){
      if(!poHolding())poWantClear();
      if(poHolding()){
        if(e&&e.preventDefault)e.preventDefault();
        if(e&&e.stopImmediatePropagation)e.stopImmediatePropagation();
        poCancelQueuedSend();
        return true;
      }
      return prevEsc?prevEsc(e):false;
    };
  }
  if(!window._poWinEsc&&typeof window.addEventListener==="function"){
    window._poWinEsc=1;
    window.addEventListener("keydown",function(e){
      if(e.key!=="Escape"||e.isComposing||e.keyCode===229)return;
      if(poHolding()){
        e.preventDefault();e.stopImmediatePropagation();
        poCancelQueuedSend();
      }
    },true);
  }
  poSync();
}
hooks.push(poSync);
mounts.push(poMount);
window.tnPromptOpt={run:poRun,undo:poDoUndo,sync:poSync,toggleAuto:poToggleAuto,skipReason:poAutoSkipReason,autoDelay:poAutoDelay,collectAttachments:poCollectAttachments,detachedCount:function(){return poDetached.length}};
})();
"""
)
