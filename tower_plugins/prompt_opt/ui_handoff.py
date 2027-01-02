"""ui_handoff.py — 已点发送、还在润色时页面整个被换掉（点通知、刷新、关窗）：把这条交给服务端润色并投递；没发成的放回原会话草稿。"""

HANDOFF_JS = r"""
var PO_HAND_KEY="tn-po-handoff",PO_HAND_MARK="{{tower-polished}}",PO_HAND_WAIT=10000,poHandT=0;
function poHandRead(){try{var a=JSON.parse(sessionStorage.getItem(PO_HAND_KEY)||"[]");return Array.isArray(a)?a:[]}catch(e){return []}}
function poHandWrite(list){try{list.length?sessionStorage.setItem(PO_HAND_KEY,JSON.stringify(list)):sessionStorage.removeItem(PO_HAND_KEY)}catch(e){}}
function poHandDrop(id){poHandWrite(poHandRead().filter(function(x){return x.id!==id}))}
function poHandPost(url,tok,body){
  return fetch(url,{method:"POST",credentials:"same-origin",keepalive:true,headers:{"Content-Type":"application/json","X-Board-Token":tok},body:JSON.stringify(body)});
}
function poUploadEarly(job){  // 附件先传好：页面没了以后文件就拿不到了，只有传完的才能一起交出去
  var list=poAttList();
  if(!list.length||typeof up!=="function"||list.some(function(a){return a.bad||a.importPending||a.accessPending}))return;
  try{up(list.slice(),{textContent:""},job.pane,job.tok).catch(function(){})}catch(e){}
}
function poHandKeep(job,more){
  var paths=(job.files||[]).map(function(a){return a.path||""}),ready=paths.every(Boolean);
  var tail=paths.length&&ready?"\n\n[附 "+paths.length+" 个文件]\n"+paths.join("\n"):"";
  poHandWrite(poHandRead().concat([Object.assign({id:job.sendId,pane:job.pane,identity:job.identity,pdKey:job.pdKey,pd:job.pd,raw:job.raw+tail,at:Date.now()},more)]));
  return {paths:paths,ready:ready,tail:tail};
}
function poHandOff(job){
  var ready=(job.files||[]).every(function(a){return a.path});
  job.cancelled=true;
  if(job.ctrl){try{job.ctrl.abort()}catch(e){}}
  poDropDetached(job);
  var got=poHandKeep(job,ready?{}:{back:1,why:"附件还没传完就离开了页面，刚才那条没有发出；文字会放回原会话的输入框，请重新选附件"});
  if(!ready)return;
  var tpl=job.pd&&job.pd.length&&typeof pdCompose==="function"?pdCompose(job.pd,PO_HAND_MARK):PO_HAND_MARK;
  if(job.topicRef)tpl=job.topicRef+"\n"+tpl;
  if(!job.desktop)tpl+=got.tail;
  try{
    poHandPost("/prompt-opt/handoff",job.tok,{id:job.sendId,pane:job.pane,identity:job.identity,draft:job.raw,template:tpl,files:job.desktop?got.paths:[],plain:!!job.plain}).catch(function(){});
  }catch(e){}
}
function poHandLeave(){
  poWantLeave();
  if(poActiveJob&&poActiveJob.queued&&poPaneFilesSig(poActiveJob)!==poActiveJob.attSig){try{sessionStorage.setItem("tn-po-left","1")}catch(e){}}
  if(poDetachActiveJob())poSetGlow("idle");
  poDetached.slice().forEach(function(job){
    if(job.cancelled)return;
    if(job.submitted)poHandKeep(job);  // 已经在投递：不再交一次，只留个底，下一页按编号查结果
    else poHandOff(job);
  });
}
function poHandBack(rec){  // 没发成的原文只在原会话、输入框空着时放回；放回之前一直留底
  if(P!==rec.pane||!t||poBusy||String(t.value||"").trim()||poAttCount())return false;
  var same=!rec.identity||typeof scIdentity!=="function"||scIdentity()===rec.identity;
  poHandDrop(rec.id);
  if(same)poRestoreDetached({pane:rec.pane,identity:rec.identity,pdKey:rec.pdKey,pd:rec.pd,raw:"",files:[]});
  var text=!same&&rec.pd&&rec.pd.length&&typeof pdCompose==="function"?pdCompose(rec.pd,rec.raw):rec.raw;  // 会话换了，待发条目挂不回去：并进文字里，不丢
  t.value=text;
  if(typeof dk==="function"){try{sessionStorage.setItem(dk(),text)}catch(e){}}
  poFireInput();
  poNote(rec.why?"附件没传完，刚才那条没有发出；文字已放回，请重新选附件":same?"刚才那条没发出去，原文已放回":"这里已经换了会话，那条没发出去；原文放在输入框，核对后再发",8000);
  return true;
}
function poHandTell(rec){
  if(rec.told===P)return;
  poHandWrite(poHandRead().map(function(x){return x.id===rec.id?Object.assign({},x,{told:P}):x}));
  poNote(P===rec.pane?"有一条没发出去，输入框空出来后会把原文放回":(rec.why||"刚才那条没发出去，回到原会话就会放回原文"),8000);
}
function poHandSettle(id,st){
  var rec=poHandRead().filter(function(x){return x.id===id})[0];
  if(!rec||rec.back)return;
  if(st==="delivered"){poHandDrop(id);poMarkDetachedAwDelivered(rec);if(P===rec.pane&&typeof poll==="function")poll()}
  else if(st==="unknown"){poHandDrop(id);if(typeof cxUnknown==="function")cxUnknown(rec.pane,true)}
  else if(st==="rejected")poHandWrite(poHandRead().map(function(x){return x.id===id?Object.assign({},x,{back:1}):x}));
}
function poHandoffWatch(){
  clearTimeout(poHandT);
  if(!f||!f.dataset||!f.dataset.tok)return;
  try{if(sessionStorage.getItem("tn-po-left")){sessionStorage.removeItem("tn-po-left");poNote("附件改过，刚才那条没有自动发送；文字还在原会话的输入框，请重新选附件",8000)}}catch(e){}
  var tok=f.dataset.tok,ask=poHandRead().filter(function(x){return !x.back});
  function next(){
    poHandRead().forEach(function(x){if(x.back&&!poHandBack(x))poHandTell(x)});
    if(poHandRead().some(function(x){return !x.back||x.pane===P})){clearTimeout(poHandT);poHandT=setTimeout(poHandoffWatch,1000)}
  }
  if(!ask.length)return next();
  Promise.all(ask.map(function(rec){
    return poHandPost("/prompt-opt/handoff-state",tok,{id:rec.id,giveup:Date.now()-rec.at>PO_HAND_WAIT}).then(function(r){return r.ok?r.json():null}).then(function(d){poHandSettle(rec.id,d&&d.state)}).catch(function(){});
  })).then(next);
}
if(typeof window.addEventListener==="function"){
  window.addEventListener("pagehide",poHandLeave);
  window.addEventListener("pageshow",function(e){if(e.persisted)poHandoffWatch()});
}
"""
