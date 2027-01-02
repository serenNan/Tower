"""ui_intent.py — 语音输入法说完就按发送：那一下可能被输入法吃掉、落在空框上，或排队后输入法又改了字。
记住「要发」，字出齐（停住一小会儿）就照正常发送走；等着的时候能取消，切走或离开页面就带着走。自己打字、粘贴、按键组字的不算。"""

INTENT_JS = r"""
var PO_WANT_MS=2500,PO_QUIET_MS=600,PO_RESEND_MS=1000;
var poWant=null,poWantT=0,poKeyed=0,poKeyAt=0,poSpoke=false,poSentAt=0,poToldAt=0,poTraced={};
function poTrace(ev,n){  // 只记步骤和字数，不记文字：下次再说「按了没发」能对上是哪一步；同一步 1 秒内只记一次
  try{
    var pane=typeof P==="string"?P:"",tok=f&&f.dataset&&f.dataset.tok,now=Date.now();
    if(!pane||!tok||now-(poTraced[ev]||0)<1000)return;
    poTraced[ev]=now;
    Promise.resolve(fetch("/prompt-opt/trace",{method:"POST",credentials:"same-origin",keepalive:true,headers:{"Content-Type":"application/json","X-Board-Token":tok},body:JSON.stringify({ev:ev,pane:pane,n:n||0})})).catch(function(){});
  }catch(e){}
}
function poWantSet(why){clearTimeout(poWantT);poWantT=0;poWant={why:why,pane:P,at:Date.now(),job:null};poTrace("want_"+why,t?t.value.length:0)}
function poWantClear(){
  clearTimeout(poWantT);poWantT=0;
  if(poWant&&poWant.job&&!poSendQueued)poSetSendWait(false);
  poWant=null;
}
function poWantLate(){  // 字来得太晚：不敢替他发，但要说一声
  var soon=Date.now()-poWant.at<8000;
  poWantClear();poTrace("expired",0);
  if(soon)poToldAt=Date.now();
  if(soon)poNote("字来得太晚，刚才那下没有自动发送，请再按一次发送",5000);
}
function poWantDrop(ev){  // 用户自己又动了字：不替他发
  if(!poWant)return;
  var tell=poWant.job||poWant.why==="change";
  poWantClear();poTrace(ev,0);
  if(tell)poToldAt=Date.now();
  if(tell)poNote("字又改了，刚才那条没有自动发送，改好再按一次发送",5000);
}
function poWantLive(){return !!poWant&&poWant.pane===P&&(!!poWant.job||poWant.held||Date.now()-poWant.at<PO_WANT_MS)}
function poHolding(){return poSendQueued||!!(poWant&&poWant.job)}  // 有一条按过发送、还没真发的：Esc、点提示、点星标都能取消
function poIsSpoken(s){  // 没按键就上屏的字是说出来的；拼音、五笔、注音组字时都按过键
  return !poKeyed&&!!String(s||"").trim();
}
function poWantJob(){  // 等的时候就把要发的这份备好：页面换到别的会话后，输入框和会话号都不是它的了
  var topic=typeof scTopic==="function"?scTopic():null,id=typeof scIdentity==="function"?scIdentity():"";
  return {seq:0,ctrl:typeof AbortController==="function"?new AbortController():null,pane:P,tok:f.dataset.tok,desktop:f.dataset.codex==="1",identity:id,
    draftKey:typeof dk==="function"?dk():"",pdKey:typeof pdKey==="function"?pdKey():"",pd:typeof pdPick==="function"?pdPick().slice():[],
    topicRef:topic&&topic.identity===id&&topic.reference?topic.reference:"",raw:t.value,curVal:t.value,attSig:poAttSig(),files:[],
    queued:true,detached:false,cancelled:false,sendId:"po-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2,8)};
}
function poWantTell(){
  poSetSendWait(true);
  poWaitNoteMsg=poIsTouch()?"字出齐就发送（点此取消）":"字出齐就发送（按 Esc 取消）";
  poNote(poWaitNoteMsg,60000);
}
function poWantHold(){poWant.held=true;poWant.job=poWantJob()}  // 说多久都等到这段字上屏；现在这份先备着，没等到就切走也发得出去
function poWantGot(){  // 到了一段字：可能还有下一段，停住了才发
  if(!String(t.value||"").trim())return;
  clearTimeout(poWantT);
  poWant.at=Date.now();poWant.job=poWantJob();
  poWantTell();
  poWantT=setTimeout(poWantFire,PO_QUIET_MS);
}
function poWantFire(){
  if(!poWant||poWant.pane!==P||!f||!t||poComposing)return;
  var why=poWant.why;
  poWantClear();
  if(!String(t.value||"").trim())return;
  poTrace("fire_"+why,t.value.length);
  f.requestSubmit();
}
function poWantLeave(){  // 还在等字停就走了：把备好的这份当成已排队的交出去 -> 给了没有
  var job=poWant&&poWant.job,half=poComposing&&poKeyed;  // 拼音正打到一半就走：不拿半截字发
  poWantClear();
  if(job&&half){poNote("刚才那条没有自动发送，文字还在原会话的输入框",6000);return null}
  if(!job||poActiveJob&&poActiveJob.queued)return null;
  if(poActiveJob)poAbort();
  try{var d=sessionStorage.getItem(job.draftKey);if(d&&d!==job.curVal)job.raw=job.curVal=d}catch(e){}  // 等的时候刚好润色完，框里已经换成新的
  job.plain=!poAuto||!!poAutoSkipReason(job.raw,!!job.attSig);
  poActiveJob=job;
  return job;
}
function poWantCarry(job){  // 切到别的会话：在后台润色好再投递，润色不了发原文
  if(!job||!job.detached)return;
  if(job.plain)return poDeliverDetached(job,job.raw);
  fetch("/prompt-opt/run",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":job.tok},signal:job.ctrl?job.ctrl.signal:undefined,body:JSON.stringify({pane:job.pane,draft:job.raw,auto:true})})
    .then(function(r){return r.ok?r.json():null}).catch(function(){return null})
    .then(function(d){if(!job.cancelled)poDeliverDetached(job,String(d&&d.ok&&d.prompt||"").trim()||job.raw)});
}
function poWantKey(e){
  var enter=e.key==="Enter"||e.code==="Enter"||e.code==="NumpadEnter";
  var slashOpen=typeof inOpen==="function"&&inOpen();
  var canDirect=!(typeof esBusy!=="undefined"&&esBusy)&&poCanUse()&&!slashOpen;
  if(e.isComposing||e.keyCode===229){
    if(e.key==="Escape"||e.code==="Escape"){if(!poCancelQueuedSend())poWantClear();return}  // 组字时按的取消也算数；不拦这个键，输入法照常收起
    if(!enter){if(!/^(Shift|Control|Alt|Meta|Fn|CapsLock)/.test(e.code||e.key||"")){poKeyed++;poKeyAt=Date.now()}return}  // 认不出是哪个键的软键盘也算按过
    if(e.shiftKey||e.altKey||e.ctrlKey||e.metaKey||e.repeat||poIsTouch())return;  // 触屏键盘的回车分不清是上屏还是发送，不猜
    if(poComposing||e.isComposing){if(!poKeyed){poWantSet("enter");poWantHold();poWantTell()}else poTrace("ime_enter_skip",t?t.value.length:0)}  // 按键组字时的回车只是上屏
    else if(canDirect&&poBusy&&poActiveJob){e.preventDefault();e.stopImmediatePropagation();if(!poSendQueued){poArmJobQueue(poActiveJob);poSync()}}  // 已在润色且不在组字中：输入法残留 229 不得吞掉发送回车
    else if(Date.now()-poCompEndAt<150){if(poSpoke){poWantSet("enter");poWantGot()}}  // Safari 内核先上屏、后给这下回车（仅语音放行，拼音选词不误发）
    else if(canDirect&&t&&String(t.value||"").trim()){e.preventDefault();e.stopImmediatePropagation();if(f&&f.requestSubmit)f.requestSubmit()}  // 早已不在组字中，残留 229 照常提交
  }else if(canDirect&&enter&&!e.shiftKey&&!e.altKey&&!e.ctrlKey&&!e.metaKey&&!e.repeat&&!poIsTouch()&&!poComposing&&poBusy&&poActiveJob){
    e.preventDefault();e.stopImmediatePropagation();if(!poSendQueued){poArmJobQueue(poActiveJob);poSync()}  // 润色进行中按主/小键盘回车直接排队，不依赖下游冒泡
  }else if(/^[ -~]$/.test(e.key||"")&&!e.metaKey&&!e.ctrlKey){
    poKeyAt=Date.now();poWantDrop("drop_typed");
  }
}
function poWantStart(){  // 又开始组字：先别发，等它上屏
  poKeyed=Date.now()-poKeyAt<120?1:0;  // 拼音的第一个字母键在组字开始之前就按下了
  clearTimeout(poWantT);poWantT=0;
}
function poWantComposed(data){
  poSpoke=poIsSpoken(data);poKeyed=0;
  if(!poWant)return;
  if(!poWantLive())poWantLate();
  else if(poSpoke||!data&&poWant.job&&t.value===poWant.job.curVal)poWantGot();  // 组字取消了、字没变：照发
  else poWantDrop("drop_typed");
}
function poQueueTouched(e){  // 已经排队待发，字又变了：先撤下；是输入法自己改的就用新字重新排上
  if(poSendQueued&&e&&e.isTrusted){poWantSet("change");poWantHold()}
}
function poWantInput(e){  // 字不经组字直接进框的输入法
  if(!poWant||poComposing)return;
  if(!poWantLive())return poWantLate();
  if(!e||!e.isTrusted)return poWantDrop("drop_typed");
  if(/Paste|Drop|Yank|^delete|^history|LineBreak|Paragraph/.test(String(e.inputType||"")))return poWantDrop("drop_edit");
  if(Date.now()-poKeyAt<120)return poWantDrop("drop_typed");
  poWantGot();
}
"""
