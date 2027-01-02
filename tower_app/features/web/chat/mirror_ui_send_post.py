"""单次投递；结果未知不自动重试，迟到响应只更新原身份保护副本。"""
POST_JS = r"""
var scFlights=[],scSentAt=null;
function scHasFlight(p){return scFlights.some(function(x){return !x.done&&x.p===p})}
function scJustSent(p){return !!(scSentAt&&scSentAt.p===p&&Date.now()-scSentAt.at<5000)}
function scClearSent(p){if(scSentAt&&(!p||scSentAt.p===p))scSentAt=null}
function scDropFlight(fl){fl.done=true;scFlights=scFlights.filter(function(x){return x!==fl})}
function scCancelInflight(p){
var list=scFlights.filter(function(x){return !x.done&&x.p===p});
if(!list.length)return null;
var waited=[],how=false;
list.forEach(function(fl){
if(!fl.submitted){fl.cancelled=true;var r=scUnsent(fl.b,fl.v,fl.it);if(r==='restored'||!how)how=r;scDropFlight(fl)}
else waited.push(fl.sent)});
if(waited.length)return {kind:'wait',sent:Promise.all(waited).then(function(rs){return rs.some(Boolean)})};
return {kind:'cancelled',how:how}}
function post(b,v,it){
if(esBusy){note.textContent='正在确认打断，原文仍在保护卡';return}
esTrack(b,v,it);var record=b._sc,p0=record.pane,tok=f.dataset.tok,desktop=f.dataset.codex==='1',submitted=false;
var flight={p:p0,b:b,v:v,it:it,record:record,submitted:false,cancelled:false,done:false,ok:false,sent:null};
scFlights.push(flight);
var verify=typeof accessFence==='function'?accessFence(it):function(){};
b._scFiles=it;if(b._es&&!b._es.id){b._es.old=record.before;b._es.raw=b.dataset.raw}
b._sent=up(it,b.querySelector('.pst'),p0,tok,verify).then(function(ps){
if(flight.cancelled)return {_cancelled:true};
verify();var body={text:v};if(ps.length){if(desktop)body.files=ps;else body.text=v+'\n\n[附 '+ps.length+' 个文件]\n'+ps.join('\n')}
submitted=flight.submitted=true;return fetch('/s/'+encodeURIComponent(p0)+'/send',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Board-Token':tok,'X-Send-Id':record.id,'X-Send-Identity':record.identity},body:JSON.stringify(body)})
}).then(function(response){if(response&&response._cancelled){scDropFlight(flight);return false}return response.text().then(function(text){
var srv=response.headers.get('X-Send-State')||'',state=srv?scServerState(srv):response.status===202?'delivered':response.status>=400&&response.status<500?'rejected':'unknown';  // 服务端明确报了状态就以它为准（409 也可能带 unknown/requesting）；只有头为空才按 HTTP 推断
record.state=state;scAfter(record,state);  // scUpdate 只改存储副本，候选判活读的是 b._sc，这里同步回原记录
var out=scOutcome(b,v,it,state,text);  // 明确未发送时原文还回原 pane 的草稿位，人不在这一页也要还
if(state==='unknown')cxUnknown(p0,true)||0;
if(response.status===202)scSentAt={p:p0,at:Date.now()};
flight.ok=response.status===202;scDropFlight(flight);
if(p0===P&&out)note.textContent=out;
setTimeout(poll,500);setTimeout(poll,1500);setTimeout(poll,4000);return response.status===202})
}).catch(function(error){flight.ok=false;scDropFlight(flight);if(flight.cancelled)return false;var st=submitted?'unknown':'rejected';record.state=st;scAfter(record,st);if(st==='unknown')cxUnknown(p0,true);
var out=scOutcome(b,v,it,submitted?'unknown':'rejected',error.message||'上传失败');
if(p0===P&&out)note.textContent=out;
return false});
flight.sent=b._sent;
if(b._es)b._es.sent=b._sent}
function scServerState(srv){return srv==='delivered'||srv==='correlated'?'delivered':srv==='rejected'?'rejected':'unknown'}  // unknown/requesting/未知值一律不许当确定结果
function scOutcome(b,v,it,state,msg){  // 明确没发出去才谈恢复；结果未知一律不恢复、不重发
if(state==='unknown')return '结果未知，可能已送达；原文保留，请查看会话，勿直接重发';
if(state!=='rejected')return '';  // 已投递：卡片自己写着「待确认」，不把服务端文案当结论
var how=scUnsent(b,v,it),files=it.length?'和附件':'';
if(how==='restored')return msg+'；未发送，原文'+files+'已放回输入框';
if(how==='kept')return '未发送：'+msg+'；输入框已有新草稿，原文'+files+'留在待确认卡，可手动恢复';
return msg+'；未发送，原文保留'}
"""
