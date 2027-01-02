"""ui_send.py — 润色完自动发送的跨会话后台投递辅助（拼入 prompt_opt/ui.py 闭包，切走会话后锁定原 pane/附件/待发卡片独立跑完并投递）。"""

SEND_HELPER_JS = r"""
var poDetached=[];
function poArmJobQueue(job){
  if(!job)return;
  job.queued=true;
  job.pane=job.pane||(typeof P==="string"?P:"");
  job.tok=(f&&f.dataset&&f.dataset.tok)||job.tok||"";
  job.desktop=!!(f&&f.dataset&&f.dataset.codex==="1");
  job.identity=typeof scIdentity==="function"?scIdentity():(job.identity||"");
  job.draftKey=typeof dk==="function"?dk():(job.draftKey||"");
  job.pdKey=typeof pdKey==="function"?pdKey():(job.pdKey||"");
  job.pd=typeof pdPick==="function"?pdPick().slice():[];
  var topic=typeof scTopic==="function"?scTopic():null;
  job.topicRef=(topic&&topic.identity===job.identity&&topic.reference)?topic.reference:"";
  poUploadEarly(job);
  if(!job.sendId)job.sendId="po-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2,8);
  poSendQueued=true;poSendPane=job.pane;poTrace("queued",job.raw.length);
  poWaitNoteMsg=poWaitHint();
  poSetSendWait(true);
  poNote(poWaitNoteMsg,15000);
}
function poFilesSig(list){
  if(!Array.isArray(list)||!list.length)return "";
  var parts=[];
  for(var i=0;i<list.length;i++){
    var a=list[i],af=a&&a.f;
    parts.push((af&&af.name||"")+":"+(af&&af.size||0)+":"+(af&&af.type||"")+":"+(a&&a.rev||0));
  }
  return parts.join("|");
}
function poClearDetachedPd(job){
  if(!job||!job.pd||!job.pd.length||!job.pdKey)return;
  var ids=job.pd.map(function(x){return x.id});
  if(typeof pdMem!=="undefined"&&pdMem&&Array.isArray(pdMem[job.pdKey])){
    pdMem[job.pdKey]=pdMem[job.pdKey].filter(function(x){return ids.indexOf(x.id)<0});
    try{
      pdMem[job.pdKey].length
        ?localStorage.setItem(job.pdKey,JSON.stringify(pdMem[job.pdKey]))
        :localStorage.removeItem(job.pdKey);
    }catch(e){}
  }
}
function poMarkDetachedAwDelivered(job){
  if(!job||!job.pd||!job.pd.length)return;
  if(typeof awStates!=="undefined"&&awStates){
    job.pd.forEach(function(x){
      if(x.kind==="aw")awStates[JSON.stringify([job.pane,x.bid,x.n])]={pending:false,message:x.head+x.reply};
    });
  }
  if(typeof P==="string"&&P===job.pane&&typeof awRefresh==="function")awRefresh();
}
function poRestoreDetached(job){
  if(!job)return;
  var onSame=(typeof P==="string"&&P===job.pane);
  var sameId=!job.identity||typeof scIdentity!=="function"||scIdentity()===job.identity;
  if(job.pd&&job.pd.length&&job.pdKey&&typeof pdMem!=="undefined"&&pdMem&&(!onSame||sameId)){
    var curPd=Array.isArray(pdMem[job.pdKey])?pdMem[job.pdKey].slice():null;
    if(!curPd){try{curPd=JSON.parse(localStorage.getItem(job.pdKey)||"[]")}catch(e){}if(!Array.isArray(curPd))curPd=[]}  // 这一页还没读过那个会话的待发条目：先读出来，别把别的盖掉
    var have={};
    curPd.forEach(function(x){if(x&&x.id)have[x.id]=1});
    var changed=false;
    job.pd.forEach(function(x){
      if(x&&x.id&&!have[x.id]){curPd.push(x);have[x.id]=1;changed=true}
    });
    if(changed){
      pdMem[job.pdKey]=curPd;
      try{localStorage.setItem(job.pdKey,JSON.stringify(curPd))}catch(e){}
      if(onSame){
        if(typeof pdRender==="function")pdRender();
        if(typeof awRefresh==="function")awRefresh();
      }
    }
  }
  if(onSame){
    if(!sameId)return;
    var hasCurText=!!(t&&String(t.value||"").trim());
    var hasCurAtts=!!(typeof atts!=="undefined"&&Array.isArray(atts)&&atts.length);
    if(!hasCurText&&!hasCurAtts){
      if(job.draftKey&&job.raw){try{sessionStorage.setItem(job.draftKey,job.raw)}catch(e){}}
      if(job.files&&job.files.length&&typeof atts!=="undefined"&&Array.isArray(atts)){
        atts=job.files.slice();
        if(typeof cards==="function")cards();
      }
      if(t&&job.raw){t.value=job.raw;poFireInput()}
      if(note)poNote("后台自动发送失败，原文已放回原会话草稿",4500);
    }else if(note){
      poNote("后台自动发送失败，当前输入框已有新草稿，未覆盖",4500);
    }
    return;
  }
  var hadSavedDraft=false;
  if(job.draftKey){try{hadSavedDraft=!!sessionStorage.getItem(job.draftKey)}catch(e){}}
  var hadParked=!!(typeof parkedAttachments!=="undefined"&&parkedAttachments&&job.pane&&parkedAttachments.has(job.pane));
  if(!hadSavedDraft&&!hadParked){
    if(job.draftKey&&job.raw){try{sessionStorage.setItem(job.draftKey,job.raw)}catch(e){}}
    if(job.files&&job.files.length&&typeof parkedAttachments!=="undefined"&&parkedAttachments&&job.pane){
      parkedAttachments.set(job.pane,{key:job.draftKey,files:job.files});
      if(typeof document!=="undefined")document.hasParkedAttachments=parkedAttachments.size>0;
    }
  }
}
function poPaneFilesSig(job){
  if(typeof P==="string"&&P===job.pane)return poAttSig();
  var pk=typeof parkedAttachments!=="undefined"&&parkedAttachments&&parkedAttachments.get(job.pane);
  return pk&&(!pk.key||!job.draftKey||pk.key===job.draftKey)?poFilesSig(pk.files):"";
}
function poDetachActiveJob(){
  var job=poActiveJob;
  if(!job||!job.queued||job.cancelled||!job.pane)return false;
  if(poPaneFilesSig(job)!==job.attSig){  // 排队后又加减过附件：和留在页面里时一样不自动发，免得漏了图
    poAbort();
    poNote("附件改过，刚才那条没有自动发送，文字还在原会话的输入框",6000);
    return false;
  }
  job.detached=true;
  if(job.draftKey){
    try{if(sessionStorage.getItem(job.draftKey)===job.curVal)sessionStorage.removeItem(job.draftKey)}catch(e){}
  }
  if(typeof P==="string"&&P===job.pane){
    if(job.attSig&&typeof atts!=="undefined"&&Array.isArray(atts)&&atts.length&&poFilesSig(atts)===job.attSig){
      job.files=atts.slice();
      atts=[];
      if(typeof cards==="function")cards();
    }
    if(t&&t.value===job.curVal){t.value="";poFireInput()}
  }else if(job.attSig&&typeof parkedAttachments!=="undefined"&&parkedAttachments&&parkedAttachments.has(job.pane)){
    var pk=parkedAttachments.get(job.pane);
    var keyOk=!pk.key||!job.draftKey||pk.key===job.draftKey;
    if(pk&&keyOk&&Array.isArray(pk.files)&&pk.files.length&&poFilesSig(pk.files)===job.attSig){
      job.files=pk.files.slice();
      parkedAttachments.delete(job.pane);
      if(typeof document!=="undefined")document.hasParkedAttachments=parkedAttachments.size>0;
    }
  }
  poClearDetachedPd(job);
  poDetached.push(job);poTrace("left_queued",job.raw.length);
  poActiveJob=null;poCtrl=null;poBusy=false;poBusyAuto=false;poSendQueued=false;poSendPane="";
  poSetSendWait(false);
  return true;
}
function poDropDetached(job){
  var idx=poDetached.indexOf(job);
  if(idx>=0)poDetached.splice(idx,1);
}
function poDeliverDetached(job,finalText){
  if(!job||job.cancelled){poDropDetached(job);return}
  var v=String(finalText||job.raw||"").trim();
  if(job.pd&&job.pd.length&&typeof pdCompose==="function")v=pdCompose(job.pd,v);
  if(job.topicRef&&v&&v.indexOf(job.topicRef+"\n")!==0)v=job.topicRef+"\n"+v;
  var files=Array.isArray(job.files)?job.files:[];
  if(!v&&!files.length){poDropDetached(job);return}
  var dummy={textContent:""},submitted=false;
  var uploadJob=(files.length&&typeof up==="function")?up(files,dummy,job.pane,job.tok):Promise.resolve([]);
  uploadJob.then(function(ps){
    var body={text:v};
    if(ps&&ps.length){
      if(job.desktop)body.files=ps;
      else body.text=v+"\n\n[附 "+ps.length+" 个文件]\n"+ps.join("\n");
    }
    var hdrs={"Content-Type":"application/json","X-Board-Token":job.tok,"X-Send-Id":job.sendId};
    if(job.identity)hdrs["X-Send-Identity"]=job.identity;
    if(job.cancelled)return null;
    submitted=job.submitted=true;
    var raw=JSON.stringify(body);
    return fetch("/s/"+encodeURIComponent(job.pane)+"/send",{
      method:"POST",
      credentials:"same-origin",
      headers:hdrs,
      keepalive:raw.length<20000,
      body:raw
    });
  }).then(function(resp){
    if(!resp&&job.cancelled)return;
    poDropDetached(job);poHandDrop(job.sendId);
    var srv=resp&&resp.headers&&typeof resp.headers.get==="function"?(resp.headers.get("X-Send-State")||""):"";
    var state=srv?(typeof scServerState==="function"?scServerState(srv):(srv==="delivered"||srv==="correlated"?"delivered":srv==="rejected"?"rejected":"unknown"))
      :(resp&&resp.status===202?"delivered":(resp&&resp.status>=400&&resp.status<500?"rejected":"unknown"));
    if(state==="delivered"){
      if(typeof scSentAt!=="undefined")scSentAt={p:job.pane,at:Date.now()};
      poMarkDetachedAwDelivered(job);
      files.forEach(function(a){if(a&&a.url){try{URL.revokeObjectURL(a.url)}catch(e){}}});
      if(typeof P==="string"&&P===job.pane&&typeof poll==="function"){
        setTimeout(poll,300);setTimeout(poll,1500);
      }
      return;
    }
    if(state==="unknown"&&typeof cxUnknown==="function")cxUnknown(job.pane,true);
    if(state==="rejected")poRestoreDetached(job);
  }).catch(function(){
    if(job.cancelled)return;
    poDropDetached(job);
    if(!submitted)poRestoreDetached(job);
    else if(typeof cxUnknown==="function")cxUnknown(job.pane,true);
  });
}
"""
