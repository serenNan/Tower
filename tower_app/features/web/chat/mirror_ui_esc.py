"""输入框 Esc 撤销：立即恢复草稿，等待发送落定再打断，确认期间保留编辑、阻止发送。
气泡身份随乐观气泡交给 transcript 气泡；sessionStorage 仅保存消息 ID 和撤回结果。"""

ESC_JS = """
// ---- Esc 撤回刚发的话 ----
var esLast=null,esLastIt=null,esRetry=null,esBtn=null,esSent=[],esBusy=false,esLabels={},esJobs={},esc0=window.tnEsc;
function esLoad(p){if(esLabels[p])return esLabels[p];var m={};try{m=JSON.parse(sessionStorage.getItem("mirror-undo:"+p)||"{}")}catch(e){}return esLabels[p]=m&&typeof m==="object"?m:{}}
function esRemember(s){if(!(s.state||s.error)||!s.id)return;var m=esLoad(s.p);m[s.id]=s.state||s.error;try{sessionStorage.setItem("mirror-undo:"+s.p,JSON.stringify(m))}catch(e){}}
// 候选只在「本页真的投递了一条」时登记：桌面端（codex 壳）和空文本不登记，免得拿别人的消息去取回。
function esTrack(b,v,it){var desk=!!(f&&f.dataset.codex==="1"),s={p:P,t:v,it:(it||[]).slice(),b:b,id:b&&b.dataset.sendId||null,ident:b&&b._sc&&b._sc.identity,ai:esAiIds(),tok:f&&f.dataset.tok,at:Date.now()};
esLast=null;
if(!desk&&v){esSent=esSent.filter(function(x){return x.p!==P}).concat([s]).slice(-8);esLastIt=s}
if(it.length)return;if(desk)return;esLast=b._es||(b._es={p:P,t:v,b:b,id:null,tok:f.dataset.tok,state:null});esLast.at=Date.now()}
function esMove(from,to){var s=from._es;if(!s||!to)return;if(to._es&&to._es!==s)return;to._es=s;s.b=to;s.id=to.dataset.id||null;esRemember(s);esPaint()}
function esBind(s){if(!s||s.p!==P)return;var bs=Array.prototype.filter.call(c.querySelectorAll(".me:not(.pend)"),function(b){
return s.id?b.dataset.id===s.id:!!b.dataset.id&&s.old&&s.old.indexOf(b.dataset.id)<0&&b.dataset.raw===s.raw});
if(bs.length!==1||bs[0]._es&&bs[0]._es!==s)return;s.b=bs[0];s.id=s.b.dataset.id;s.b._es=s;esRemember(s)}
function esPaint(){esBind(esLast);esBind(esJobs[P]);if(esJobs[P]&&esJobs[P].done&&esJobs[P].id)delete esJobs[P];
var m=esLoad(P);Array.prototype.forEach.call(c.querySelectorAll(".me"),function(b){
if(esLast&&esLast.p===P&&esLast.id&&esLast.id===b.dataset.id){b._es=esLast;esLast.b=b}
var s=b._es,state=m[b.dataset.id]||(s&&(s.state||s.error));if(!state)return;var st=b.querySelector(".pst");
if(!st){st=document.createElement("div");st.className="pst";b.appendChild(st)}st.textContent=state;
if(s&&s.error&&!s.state){var retry=document.createElement("button");retry.type="button";retry.className="retry";retry.textContent="重试撤回";retry.onclick=function(){esUndo(s)};st.appendChild(retry)}})}
function esUndo(s){s=s||esLast;if(!s||esJobs[s.p]&&!esJobs[s.p].done)return;var p0=s.p;esJobs[p0]=s;s.done=false;esBusy=true;note.textContent="正在打断…";
if(!t.value){t.value=s.t;t.setSelectionRange(t.value.length,t.value.length);inFire()}grow();
Promise.resolve(s.sent).then(function(ok){if(!ok){if(p0===P)note.textContent="原消息未确认，可能已投递；草稿保留，勿直接重发";return null}
return fetch("/s/"+encodeURIComponent(p0)+"/undo",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":s.tok},body:JSON.stringify({text:s.t})})
}).then(function(r){return r&&r.text().then(function(x){if(!r.ok)throw new Error(x);return JSON.parse(x)})}).then(function(d){if(!d)return;
s.error=null;s.state=d.restored?"已撤回":"已撤回（对话记录保留）";esRemember(s);if(p0!==P)return;if(esLast===s)esLast=null;
esPaint();note.textContent=d.restored?"已撤回，原话已放回输入框":"已打断，原话已放回输入框；对话记录保留";poll();setTimeout(poll,1500)
}).catch(function(e){s.error="撤回失败："+(e instanceof TypeError?"网络不通":e.message);esRemember(s);if(p0!==P)return;note.textContent=s.error;esPaint()
}).then(function(){s.done=true;if(s.id||!(s.state||s.error))delete esJobs[p0];if(p0===P){esBusy=false;grow()}})}
// 取回候选：每次发送都登记（含发送 id 和发送当时的助手气泡快照）。按键那一刻就按它快照，
// 不能等 stop 回来再看——那时 scClearSent 已经清掉「刚发过」的标记，也分不清有没有新输出。
function esAiIds(){var out=[];Array.prototype.forEach.call(c.querySelectorAll(".b.ai"),function(b){if(b.dataset.id)out.push(b.dataset.id)});return out}
// 只有「当前这条还在飞（requesting）或已成功投递（delivered）」才够格取回；
// 未知/失败/取消/旧条目一律不给候选，免得把上一条或没送到的話取回来。
function esLive(s){if(!s||s.p!==P||!s.t)return false;var r=s.b&&s.b._sc;
if(!r)return true;if(r.cancelled===true)return false;
return r.state==="requesting"||r.state==="delivered"}
function esSnap(){var s=esLastIt;return esLive(s)?s:null}
function esNewest(s){var list=esSent.filter(function(x){return x.p===s.p});var last=list[list.length-1];return !last||!s.id||!last.id||last.id===s.id}
function esReplied(s){  // 本轮助手输出：发送之后新出现的 ai 气泡，出现就不算「还没开始回」
if(!s||!Array.isArray(s.ai))return false;var hit=false;
Array.prototype.forEach.call(c.querySelectorAll(".b.ai"),function(b){if(hit)return;if(!b.dataset.id||s.ai.indexOf(b.dataset.id)<0)hit=true});return hit}
function esEntry(on){var b=esBtn;
if(!on){if(b&&b.parentNode)b.parentNode.removeChild(b);esBtn=null;return}
if(!b){b=document.createElement("button");b.type="button";b.className="send-now";b.textContent="取回原话";
b.onclick=function(){var r=esRetry;if(r)esRestoreLocal(r)};esBtn=b;(t&&t.parentNode||document.body).appendChild(b)}}
function esDrop(s){if(!s)return;esSent=esSent.filter(function(x){return x!==s});if(esLastIt===s)esLastIt=null;
if(esRetry===s){esRetry=null;esEntry(false)}}
function esDropFor(p){esSent=esSent.filter(function(x){return x.p!==p});if(esLastIt&&esLastIt.p===p)esLastIt=null;
if(esRetry&&esRetry.p===p){esRetry=null;esEntry(false)}}
function esDead(s){return !esLive(s)}
function esKeep(s,msg){if(s&&s.p===P){esRetry=s;esEntry(true);note.textContent=msg}return false}
// 手动取回：纯本地，不再打后端（终端那边已经停过，没必要也禁止再发键）。
// 输入框有空位才放原文；已有新草稿/附件就只提示，绝不覆盖、也不把旧附件混进新稿。
function esDraftOccupied(tv,an){return !!(tv||an)}
function esCurrent(s){return s.p===P&&esSent.indexOf(s)>=0&&(!s.ident||typeof scIdentity!=="function"||s.ident===scIdentity())}
function esPending(s){return scRead(s.ident).find(function(row){return row.id===s.id&&row.pane===s.p&&row.state==="delivered"&&!row.ambiguous})}
function esForget(s){if(!s.id||!s.tok||!s.ident||typeof scRead!=="function"||!esPending(s))return Promise.resolve(null);
var head={"Content-Type":"application/json","X-Board-Token":s.tok,"X-Send-Identity":s.ident};
return fetch("/s/"+encodeURIComponent(s.p)+"/send-dismiss",{method:"POST",credentials:"same-origin",headers:head,body:JSON.stringify({id:s.id})})
.then(function(res){return res.ok}).catch(function(){return false})}
function esRestoreLocal(s){s=s||esRetry;if(!s||s.p!==P||!s.t)return false;
var had=!!(s.it&&s.it.length);
if(t&&(t.value||(had&&atts&&atts.length))){note.textContent="输入框已有新草稿（或附件），没覆盖也没混入旧附件；清空后再点「取回原话」，原文还在这个按钮上";return false}
if(t){t.value=s.t;t.setSelectionRange(t.value.length,t.value.length);inFire();grow()}
if(had&&typeof scAttUrls==="function"&&atts&&!atts.length){atts=scAttUrls(s.it.slice());if(typeof cards==="function")cards()}
esDrop(s);note.textContent="已停止，原话"+(had?"和附件":"")+"已放回输入框";grow();return true}
// 自动取回：先请后端核对终端输入框里是不是这条原文（是就清残留），拿到 200 后再核对一次
// 「还是同一条、没切会话、这轮还没出回复」，都对上才把原文放回网页输入框；任何一步对不上都留手动入口。
function esReclaim(s){if(!s||s.p!==P||!s.t)return Promise.resolve(false);var p0=s.p;
if(esDead(s)){esDrop(s);return Promise.resolve(false)}
if(!esNewest(s)||esReplied(s)){esDrop(s);note.textContent=esReplied(s)?"已停止；这轮已在回复，原文留在对话里":"已停止；之后又发过新消息，这条不取回";return Promise.resolve(false)}
return fetch("/s/"+encodeURIComponent(p0)+"/undo",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":s.tok},body:JSON.stringify({text:s.t,claimed:true})})
.then(function(res){return res.text().then(function(x){if(!res.ok)throw new Error(x)})}).then(function(){
if(!esCurrent(s))return false;  // 切走会话或已取消：不往新页塞旧话
if(!esNewest(s)||esReplied(s))return esKeep(s,"已停止；"+(esReplied(s)?"这轮已在回复":"之后又发过新消息")+"，原文没自动放回，点「取回原话」可本地取回");
if(esDraftOccupied(t&&t.value,atts&&atts.length))return esKeep(s,"已停止；输入框已有新草稿，原文没覆盖，点「取回原话」可再放回");
return esForget(s).then(function(ok){if(!esCurrent(s)||!esNewest(s)||esDead(s))return false;
if(esReplied(s)||esDraftOccupied(t&&t.value,atts&&atts.length))return esKeep(s,"会话已有回复或新草稿，原文未自动放回");
var row=ok&&esPending(s);if(!esRestoreLocal(s))return false;
if(row&&scDrop(row)){var box=Array.from(c.querySelectorAll(".pend")).find(function(node){return node.dataset.sendId===s.id});if(box){box.remove();if(typeof scSyncQueueHead==="function")scSyncQueueHead()}}
else if(ok===false)note.textContent="原话已放回输入框；旧记录未清除，重发前请核对会话";return true})})
.catch(function(e){return esKeep(s,"已停止；原话没自动取回（"+((e&&e.message)||"网络不通")+"），点「取回原话」可取回，别再发一遍")})}
// Esc 不再撤回：单 Esc 一律由 rewind 层打断（用户定的交互）。撤回只走气泡上的按钮。
window.tnEsc=function(e){if(e.isComposing||e.keyCode===229)return true;if(esc0&&esc0(e))return true;if(!f||!t||document.activeElement!==t)return false;
e.preventDefault();e.stopImmediatePropagation();
if(f.dataset.codex==="1"){if(!t.value&&f.dataset.canStop==="1"&&typeof stopCurrent==="function")stopCurrent()}
return true};
hooks.push(esPaint);
mounts.push(function(){if(!f||!t)return;esLast=null;esBusy=!!esJobs[P]&&!esJobs[P].done;esEntry(!!(esRetry&&esRetry.p===P));if(f.dataset.codex==="1")return;esPaint();grow();
f.addEventListener("submit",function(e){if(!esBusy)return;e.preventDefault();e.stopImmediatePropagation();note.textContent="正在确认打断，请稍后发送；输入内容已保留"},true)});"""
