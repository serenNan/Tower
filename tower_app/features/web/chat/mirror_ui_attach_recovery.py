"""Mac 系统选择器恢复：只替换附件；发送须重新明确触发。"""

RECOVERY_JS = """
var dropAccessJobs={},dropAccessSeq=0,dropAccessPickerLock=null,dropAccessOrdinary=null,dropAccessCanLock=typeof document.addEventListener==="function";
function dropAccessBridge(){var m=window.webkit&&window.webkit.messageHandlers;return m&&m.towerFileAccess}
function dropAccessBatch(count){if(!f||!dropAccessCanLock||!dropAccessBridge()||count<1||count>128)return null;
var crypto=window.crypto,id;if(crypto&&crypto.randomUUID)id=crypto.randomUUID();
else if(crypto&&crypto.getRandomValues){var b=new Uint8Array(16);crypto.getRandomValues(b);id=Array.from(b,x=>x.toString(16).padStart(2,"0")).join("")}
return id?{id:id,count:count,used:false,pane:P,form:f}:null}
function accessFence(it){var epochs=it.map(a=>a.accessEpoch||0);return function(){it.forEach(function(a,i){
if(a.accessPending||(a.accessEpoch||0)!==epochs[i]){var e=new Error("附件授权已变化，请确认附件后再次发送");e.recoveryNeedsSend=true;e.att=a;throw e}})}}
function finishDropAccess(job,file,why){if(!job||dropAccessJobs[job.id]!==job)return false;
delete dropAccessJobs[job.id];if(job.timer)clearTimeout(job.timer);if(job.input)job.input.remove();
if(dropAccessPickerLock===job.id)dropAccessPickerLock=null;
var a=job.a;a.accessPending=false;a.accessEpoch=(a.accessEpoch||0)+1;a.accessNote=why||"";
if(file){a.path="";a.uploading=null;a.uploadScope=null;a.entry=null;a.dropAccess=null;
if(a.url)URL.revokeObjectURL(a.url);a.f=file;a.url=atts.indexOf(a)>=0&&/^image\\//i.test(file.type)?URL.createObjectURL(file):"";
a.accessRecovered=true;readAtt(a)}cards();return true}
function cancelDropAccess(a,why){Object.keys(dropAccessJobs).forEach(function(id){var job=dropAccessJobs[id];if(job.a!==a)return;
finishDropAccess(job,null,why||"已取消授权，请重新选择文件");var bridge=dropAccessBridge();
if(bridge)try{bridge.postMessage({op:"cancel",id:id})}catch(e){}});a.dropAccess=null;a.accessEpoch=(a.accessEpoch||0)+1}
function resetDropAccess(){Object.keys(dropAccessJobs).forEach(id=>cancelDropAccess(dropAccessJobs[id].a))}
function requestDropAccess(a){var d=a.dropAccess,b=d&&d.batch,bridge=dropAccessBridge();
if(!b||b.used||b.pane!==P||b.form!==f||!bridge||dropAccessPickerLock||dropAccessOrdinary)return false;
b.used=true;a.accessEpoch=(a.accessEpoch||0)+1;a.accessPending=true;a.accessNote="请在系统窗口确认文件，之后再次发送";
var job={id:b.id,a:a,batch:b,opened:false};dropAccessJobs[job.id]=job;
dropAccessPickerLock=job.id;
job.timer=setTimeout(function(){if(dropAccessJobs[job.id]===job&&!job.opened)cancelDropAccess(a,"系统窗口未打开，请重新选择文件")},5000);
try{bridge.postMessage({op:"recover",id:b.id,index:d.index,name:a.f.name,count:b.count})}
catch(e){finishDropAccess(job,null,"系统选择不可用，请重新选择文件")}return true}
window.towerDropAccessOpen=function(id){var job=dropAccessJobs[id];
if(!job||job.opened||job.batch.pane!==P||job.batch.form!==f||dropAccessPickerLock!==id||dropAccessOrdinary)return false;
job.opened=true;if(job.timer)clearTimeout(job.timer);var i=document.createElement("input");i.type="file";i.hidden=true;job.input=i;
i.onchange=function(){if(dropAccessJobs[id]!==job)return;finishDropAccess(job,i.files&&i.files[0],i.files&&i.files.length?"已选文件，请再次发送":"已取消授权，请重新选择文件")};
i.addEventListener("cancel",function(){finishDropAccess(job,null,"已取消授权，请重新选择文件")});
document.body.appendChild(i);try{i.click();return true}catch(e){finishDropAccess(job,null,"系统选择不可用，请重新选择文件");return false}};
window.towerDropAccessCancel=function(id){return finishDropAccess(dropAccessJobs[id],null,"未获得文件授权，请重新选择文件")};
function chooseDropAccess(a){if(dropAccessPickerLock||dropAccessOrdinary)return;cancelDropAccess(a);var id="manual-"+(++dropAccessSeq),job={id:id,a:a,batch:{pane:P,form:f},opened:false};
a.accessEpoch=(a.accessEpoch||0)+1;a.accessPending=true;dropAccessJobs[id]=job;dropAccessPickerLock=id;window.towerDropAccessOpen(id);cards()}
function dropAccessPickerClick(e){var i=e.target;if(!i||i.type!=="file")return;
var owner=dropAccessPickerLock&&dropAccessJobs[dropAccessPickerLock];if(owner&&owner.input===i)return;
if(dropAccessPickerLock){e.preventDefault();e.stopImmediatePropagation();return}
var lease={input:i,domDone:false,nativeDone:false};dropAccessOrdinary=lease;
function done(){if(dropAccessOrdinary!==lease)return;lease.domDone=true;if(!dropAccessBridge()||lease.nativeDone)dropAccessOrdinary=null}
i.addEventListener("change",done,{once:true});i.addEventListener("cancel",done,{once:true})}
window.towerDropAccessPickerDone=function(){if(dropAccessOrdinary){dropAccessOrdinary.nativeDone=true;if(dropAccessOrdinary.domDone)dropAccessOrdinary=null}};
if(dropAccessCanLock)document.addEventListener("click",dropAccessPickerClick,true);
if(window.addEventListener)window.addEventListener("beforeunload",resetDropAccess);
"""
