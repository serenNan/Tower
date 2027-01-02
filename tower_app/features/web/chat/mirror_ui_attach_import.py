"""mirror_ui_attach_import.py — 微信拖入文件的「原生读取 + 上传」分支。
IMPORT_JS 并进 mirror_sessions_ui.JS 的闭包（与 ATT_JS / RECOVERY_JS 共用 $ / P / f / atts / cards / ready）。
只在 window.towerDropImportSupported 为真时才向原生发 importDrop；否则立刻走原有 requestDropAccess 回退。
导入自己的单次 job 与 RECOVERY_JS 的 batch.used 完全分开，失败后仍能触发原回退。"""

# 与原生 MacDropImportBridge.transferLimit（300 秒）对齐：前端只做兜底，不把捕获 TTL 30 秒当传输限时。
IMPORT_DEADLINE_MS = 310000

IMPORT_JS = """
var dropImportJobs={},dropImportSeq=0,DROP_IMPORT_DEADLINE=__DEADLINE__;
function dropImportBridge(){var m=window.webkit&&window.webkit.messageHandlers;return m&&m.towerFileAccess}
function dropImportSupported(){return window.towerDropImportSupported===true&&!!dropImportBridge()}
// CSRF token 只认当前页表单上的 64 hex；TOK 是 feed 游标（16 hex），不是 CSRF，缺值直接回退。
function dropImportToken(){return (f&&f.dataset.tok)||""}
function dropImportNewID(){var c=window.crypto;
if(c&&c.randomUUID)return c.randomUUID();
if(c&&c.getRandomValues){var b=new Uint8Array(16);c.getRandomValues(b);return Array.from(b,function(x){return x.toString(16).padStart(2,"0")}).join("")}
return "import-"+(++dropImportSeq)+"-"+(Date.now().toString(16))}
function dropImportPost(msg){var bridge=dropImportBridge();if(!bridge)return false;
try{bridge.postMessage(msg);return true}catch(e){return false}}
// 成功：把不真实可读的 blob 预览换成文件图标（revoke + 清 url），并清掉读取错误状态。
function dropImportSucceed(a,path,size){a.path=path;a.bad=0;a.readError=null;a.reading=false;a.accessPending=false;
a.accessNote="";a.accessRecovered=false;if(size)a.importSize=size;
if(a.url)URL.revokeObjectURL(a.url);a.url=""}
// 作废一个 job：只清它自己的登记与等待者。a 已经换过文件（rev 变了）时不动 a 的状态，
// 免得把已被新 job 接管的新文件弹回系统授权。
function dropImportDiscard(job,reason){if(!job)return;
if(dropImportJobs[job.id]===job)delete dropImportJobs[job.id];
if(job.timer)clearTimeout(job.timer);
if(job.a.rev===job.rev)job.a.importPending=false;
if(job.fail)job.fail(new Error(reason||"导入已作废"))}
// 收口一个 job：成功写 path；失败/取消/超时立刻回原有系统授权流程（batch.used 未被导入消耗）。
function finishDropImport(id,ok,path,size,noFallback){var job=dropImportJobs[id];if(!job)return false;
if(job.a.rev!==job.rev){dropImportDiscard(job,"文件已更换，导入作废");return false}
delete dropImportJobs[id];if(job.timer)clearTimeout(job.timer);
var a=job.a;a.importPending=false;
if(ok&&path){dropImportSucceed(a,path,size);if(job.done)job.done(path);cards();return true}
if(noFallback){dropImportDiscard(job,"导入已作废");cards();return false}
var fell=requestDropAccess(a);if(!fell)a.accessNote="文件需要授权后才能发送，请重新拖入";
if(job.fail)job.fail(new Error(a.accessNote||"文件需要授权后才能发送，请重新拖动一次"));
cards();return true}
// 拖入读取失败时先试原生导入；返回 true 表示已接手（成功或回退都由回包/超时收口）。
function requestDropImport(a){var d=a.dropAccess,b=d&&d.batch;
if(!dropImportSupported()||!b||a.importPending||a.path)return false;
if(b.pane!==P||b.form!==f||d.index>=b.count)return false;
var tok=dropImportToken();if(!tok)return false;
var id=dropImportNewID(),job={id:id,a:a,rev:a.rev,pane:P,token:tok};
// 一个 job 只有一个 Promise：所有等待者（发送、卡片）复用，不会被后来的等待覆盖。
job.promise=new Promise(function(ok,no){job.done=ok;job.fail=no});
// 登记必须在任何 cards/postMessage/计时之前：回包、取消与超时都靠这张表找回 job，
// 漏登记会让 job 永久悬挂（importPending 与 promise 都不会收口）。
dropImportJobs[id]=job;
a.importPending=true;a.accessNote="正在读取文件…";cards();
// 与原生传输 deadline 对齐的前端兜底：超时先让原生取消，再回退，绝不把原生留在后台。
job.timer=setTimeout(function(){if(dropImportJobs[id]!==job)return;
dropImportPost({op:"importCancel",id:id});finishDropImport(id,false)},DROP_IMPORT_DEADLINE);
// 接原有上传机制：拖完立刻发送时 up() 直接复用同一个 job，不再发第二次消息。
a.uploading=job.promise;a.uploadScope={pane:P,token:tok};function clear(){if(a.uploading===job.promise){a.uploading=null;a.uploadScope=null}}
job.promise.then(clear,clear);
if(!dropImportPost({op:"importDrop",id:id,pane:P,name:a.f.name,index:d.index,count:b.count,tok:tok}))finishDropImport(id,false);
return true}
// 拖完立刻发送：复用同一个 job；万一 a.uploading 已被清掉而导入仍在跑，仍等同一个 Promise，不另发消息。
function dropImportWait(a){var ks=Object.keys(dropImportJobs);for(var i=0;i<ks.length;i++){var j=dropImportJobs[ks[i]];if(j&&j.a===a)return j.promise}return null}
function cancelDropImportJob(id){var job=dropImportJobs[id];if(!job)return;
dropImportPost({op:"importCancel",id:id});dropImportDiscard(job,"已取消导入")}
function cancelDropImport(a){Object.keys(dropImportJobs).forEach(function(id){if(dropImportJobs[id].a===a)cancelDropImportJob(id)})}
function resetDropImport(){Object.keys(dropImportJobs).forEach(cancelDropImportJob)}
window.towerDropImportResult=function(m){if(!m||typeof m!=="object")return false;
if(m.pane!==P)return false;
var job=dropImportJobs[m.id];if(!job)return false;
// 迟到回包（a 已换文件 / 已取消）只作废旧 job，绝不拿它去触发当前 a 的回退。
if(job.a.rev!==job.rev)return finishDropImport(m.id,false,null,0,true);
if(m.ok&&typeof m.path==="string"&&m.path)
return finishDropImport(m.id,true,m.path,typeof m.size==="number"?m.size:0);
return finishDropImport(m.id,false)};
""".replace("__DEADLINE__", str(IMPORT_DEADLINE_MS))
