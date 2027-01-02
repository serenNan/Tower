"""发送pending卡片与增量feed关联；不自建poll，不自动重发。"""
SEND_CSS = """.pend .in{flex-basis:100%;overflow-wrap:anywhere}.pend .pst{order:3;flex-basis:100%;min-width:0}.send-actions{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}.send-actions button{min-height:32px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--fg);padding:3px 8px}.send-warning{font-size:12px;color:var(--wait);white-space:normal}.pend .pst{text-align:left;overflow-wrap:anywhere}
.sc-qhead{display:flex;align-items:center;justify-content:flex-end;gap:6px;width:100%;margin:14px 0 4px;font-size:12px;color:var(--mute)}
.sc-qhead svg{width:13px;height:13px;flex:none;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.sc-qhead-dot{color:var(--faint)}
.sc-qhead-go{min-height:30px;padding:0 11px;border:1px solid color-mix(in srgb,var(--acc) 45%,var(--line));border-radius:999px;background:color-mix(in srgb,var(--acc) 10%,var(--card));color:var(--acc);font-size:12px;font-weight:550;cursor:pointer;transition:background .15s,border-color .15s}
.sc-qhead-go:hover:not(:disabled){background:color-mix(in srgb,var(--acc) 18%,var(--card));border-color:var(--acc)}
.sc-qhead-go:disabled{opacity:.55;cursor:default}
html:not(#_s):not(#_t):not(#_u) body .chat>.b.me.pend.queued{display:flex!important;flex-flow:column nowrap!important;align-items:flex-end!important;align-self:flex-end!important;width:auto!important;max-width:min(86%,560px)!important;margin:6px 0 0 auto!important;padding:0!important;border:0!important;border-radius:0!important;background:none!important;box-shadow:none!important;opacity:1!important}
html:not(#_s):not(#_t):not(#_u) body .chat>.b.me.pend.queued>.in{flex:none!important;width:auto!important;max-width:100%!important;padding:7px 13px!important;border:1px dashed color-mix(in srgb,var(--acc) 55%,var(--line))!important;border-radius:12px!important;background:color-mix(in srgb,var(--card) 88%,var(--bg))!important;color:var(--mute);font-size:13.5px;line-height:1.5;transition:border-color .15s}
html:not(#_s):not(#_t):not(#_u) body .chat>.b.me.pend.queued:hover>.in{border-color:color-mix(in srgb,var(--acc) 78%,var(--line))!important}
html:not(#_s):not(#_t):not(#_u) body .chat>.b.me.pend.queued>.pst{flex:none!important;text-align:right;margin-top:3px;font-size:12px;color:var(--faint)}
html:not(#_s):not(#_t):not(#_u) body .chat>.b.me.pend.queued.in-qgroup>.pst{display:none!important}
.send-now{margin-left:8px;min-height:28px;border:1px solid var(--line);border-radius:999px;background:none;color:var(--fg);padding:2px 10px;font-size:12px;cursor:pointer}.send-now:disabled{opacity:.55}
@media (pointer:coarse),(max-width:600px){.sc-qhead-go,.send-now{min-height:40px;padding:0 13px;font-size:13px}html:not(#_s):not(#_t):not(#_u) body .chat>.b.me.pend.queued{max-width:90%!important}}"""
SEND_JS = r"""
var SC_EMPTY_KEY='e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855';
function scIdentity(){return c&&c.dataset.sendIdentity||''}
function scTopic(){return typeof window!=='undefined'&&window.frameElement&&window.frameElement.stTopic}
function scDraftKey(p){var topic=scTopic();return 'mirror-draft:'+p+':'+scIdentity()+(topic?':topic:'+topic.key:'')}
function scSamePending(x,text,names){
var a=String(x&&x.text||'').replace(/\s+/g,' ').trim(),b=String(text||'').replace(/\s+/g,' ').trim();
if(a||b)return a===b;
return (x&&x.attachments||[]).join('\0')===(names||[]).join('\0')}
function scDismiss(cur){
if(!scDrop(cur))return false;
if(cur&&cur.id&&cur.pane&&cur.identity&&typeof fetch==='function'&&f&&f.dataset&&f.dataset.tok){
try{fetch('/s/'+encodeURIComponent(cur.pane)+'/send-dismiss',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Board-Token':f.dataset.tok,'X-Send-Identity':cur.identity},body:JSON.stringify({id:cur.id})}).catch(function(){})}catch(e){}}
return true}
function scReserve(v,it){
var key=scIdentity();if(!key||!c.dataset.sendSid){scWarn('会话身份未就绪，输入保留，暂不投递');return null}
var rows=scRead(key);if(scFault)return null;
if(rows.filter(scInScope).length>=SC_LIMIT){note.textContent='本会话已有20条待确认草稿；请复制或手动清理，当前输入已保留';return null}
if(scTopic()&&rows.filter(function(record){return record.topicKey}).length>=100){note.textContent='此助手的专题提问已积累100条待确认消息，请先在原记录中核对清理。普通对话仍可用。';return null}
var id='send-'+(typeof crypto!=='undefined'&&crypto.randomUUID?crypto.randomUUID():Date.now().toString(36)+'-'+Math.random().toString(36).slice(2))+'-'+(++scCounter).toString(36);
var old=mine(),names=it.map(function(a){return a.f&&a.f.name||a.name||'附件'}),r={id:id,pane:c.dataset.sendPane,sid:c.dataset.sendSid,identity:key,runtime:c.dataset.sendRuntime,text:v,at:Date.now(),before:old,cursor:old.length?old[old.length-1]:null,revision:c.dataset.historyRev||'',state:'requesting',attachments:names};
var topic=scTopic();if(topic){r.topicKey=topic.key;if(topic.reference&&v.startsWith(topic.reference+'\n'))r.prefixLength=topic.reference.length+1}
rows=rows.map(function(x){return x.state!=='rejected'&&scSamePending(x,v,names)?Object.assign({},x,{ambiguous:true}):x});
r.ambiguous=rows.some(function(x){return x.state!=='rejected'&&scSamePending(x,v,names)});
return scPut(key,rows.concat([r]),true)?r:null}
function scStateText(r){
if(scExpired(r))return '过期未确认，原文保留；恢复后可能重复';
if(r.identity!==scIdentity())return '原会话身份已变化，未确认；仅可复制/清理原文';
if(r.ambiguous)return '同文请求有歧义，未确认；请查看会话，勿直接重发';
if(r.diagnostic==='queued'){var w=Math.floor((Date.now()-r.at)/60000);return '排队中，等当前这步跑完才读'+(w>=1?' · 已等 '+w+' 分钟':'')}
if(r.diagnostic==='matching_draft')return '未确认：同内容可能仍在终端输入框；恢复后可能重复';
if(r.state==='rejected')return '请求被拒，未发送，原文保留；请核对后手动恢复';
if(r.state==='unknown'||Date.now()-r.at>=60000)return '结果未确认，可能已送达或仍在终端输入框；勿直接重发';
return r.state==='requesting'?'请求中，原文已保护':'已投递终端·待确认（非终端提交回执）'}
function scAttUrls(list){return (list||[]).map(function(a){  // take() 发送时已 revoke，恢复时必须重建图片 blob url，否则缩略图是空图
if(a.f&&String(a.f.type||'').indexOf('image/')===0)a.url=URL.createObjectURL(a.f);else a.url='';return a})}
function scInScope(record){var topic=scTopic();return topic?topic.key===record.topicKey&&topic.identity===record.identity:!record.topicKey}
function scQuestion(record){return record.prefixLength?record.text.slice(record.prefixLength):record.text}
function scUnsent(b,v,it){  // 明确没发出去：原草稿位没被新输入占用就把原文/附件还回输入框，不留待确认卡；被占用了才留卡让人手动恢复，绝不覆盖
if(!b||!b._sc)return false;var r=b._sc,here=r.pane===P;
if(r.identity!==scIdentity()||!scInScope(r))return false;
v=scQuestion(r);
if(here&&(!scCanRestore(t.value,v)||atts.length)){r.state='rejected';if(scUpdate(r,{state:'rejected'}))scCard(r);return 'kept'}
if(!scDrop(r))return false;
if(!(here&&t.value))try{sessionStorage.setItem(scDraftKey(r.pane),v)}catch(e){}
b.remove();scSyncQueueHead();
if(here){t.value=v;atts=scAttUrls((it||[]).slice());if(typeof cards==='function')cards();grow()}return 'restored'}
function scRestore(r){
if(r.identity!==scIdentity()||r.pane!==P||!scInScope(r)){note.textContent='身份已变化，请复制原文到正确会话；未恢复或重发';return}
var question=scQuestion(r);
if(!scCanRestore(t.value,question)||atts.length){note.textContent='输入框已有新草稿或附件，未覆盖；请先保存或复制';return}
try{sessionStorage.setItem(scDraftKey(P),question)}catch(e){scWarn('草稿保存失败；已保留原文卡片，请复制。')}
if(!t.value)t.value=question;var box=Array.from(c.querySelectorAll('.pend')).find(function(x){return x.dataset.sendId===r.id});
if(box&&box._scFiles&&box._scFiles.length){atts=scAttUrls(box._scFiles.slice());cards()}grow();note.textContent='已恢复，尚未发送；原请求可能已进入会话，再次发送可能重复'+(r.attachments.length&&!(box&&box._scFiles&&box._scFiles.length)?'；请重新选择附件':'')
if(scDrop(r)&&box&&box.remove){box.remove();scSyncQueueHead()}}  // 原文/附件已回输入框，待确认卡不再占位，也不留重复副本
function scNow(b){var p0=P;if(b)b.disabled=true;fetch("/s/"+encodeURIComponent(p0)+"/key",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":f.dataset.tok},body:JSON.stringify({key:"send_now"})})
.then(function(r){return r.text().then(function(x){note.textContent=r.ok?'已让会话马上读排队中的消息':x})}).catch(function(){note.textContent='没发出去，网络不通'}).then(function(){if(b)b.disabled=false})}
var SC_CLK='<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>';
function scSyncQueueHead(){
if(!c||typeof c.insertBefore!=='function')return;
var allQ=Array.from(c.querySelectorAll('.pend.queued'));
var realQ=allQ.filter(function(b){return b._sc&&b._sc.diagnostic==='queued'});
allQ.forEach(function(b){b.classList.remove('in-qgroup')});
if(typeof qwPaint==='function')qwPaint(Array.from(c.querySelectorAll('.pend')));
var head=c._qhead&&c._qhead.parentNode===c?c._qhead:(c.querySelector?c.querySelector('.sc-qhead'):null);
if(head&&!head._tx){if(head.remove)head.remove();head=null}
if(!realQ.length){if(head&&head.remove)head.remove();c._qhead=null;return}
realQ.forEach(function(b){b.classList.add('in-qgroup')});
var oldest=realQ.reduce(function(m,b){return Math.min(m,b._sc.at||Date.now())},Date.now());
var waitMin=Math.floor((Date.now()-oldest)/60000);
var canNow=realQ.some(function(b){return b._sc.send_now||b._sc.runtime==='claude'});
var label=realQ.length+' 条排队中'+(waitMin>=1?' · 已等 '+waitMin+' 分钟':'');
if(!head){head=document.createElement('div');head.className='sc-qhead';
var ic=document.createElement('span');ic.innerHTML=SC_CLK;
var tx=document.createElement('span');tx.className='sc-qhead-tx';
head.appendChild(ic);head.appendChild(tx);head._tx=tx;c._qhead=head}
if(head._tx)head._tx.textContent=label;
if(canNow){
if(!head._go){var dot=document.createElement('span');dot.className='sc-qhead-dot';dot.textContent='·';
var go=document.createElement('button');go.type='button';go.className='sc-qhead-go';go.textContent='立即发送';go.title='让会话马上读排队中的消息';go.onclick=function(){scNow(go)};
head.appendChild(dot);head.appendChild(go);head._dot=dot;head._go=go}
}else{
if(head._dot&&head._dot.parentNode===head)head._dot.remove();
if(head._go&&head._go.parentNode===head)head._go.remove();
head._dot=head._go=null}
if(head.nextSibling!==realQ[0])c.insertBefore(head,realQ[0])}
function scSetStatus(s,label,mode,ctrl,warnText){
var txOk=typeof document.createTextNode==='function'&&typeof s.insertBefore==='function';
if(txOk){if(!s._tx||s._tx.parentNode!==s){var first=s.firstChild;if(first&&first.nodeType===3){s._tx=first;s._tx.nodeValue=label}else{s._tx=document.createTextNode(label);s.insertBefore(s._tx,first||null)}}else if(s._tx.nodeValue!==label)s._tx.nodeValue=label}
else if(s._label!==label||s._mode!==mode){s.textContent=label;s._label=label}
if(s._mode!==mode){[s._qgo,s._uacts,s._acts].forEach(function(n){if(n&&n!==ctrl&&n.parentNode===s)n.remove()});s._mode=mode}
if(ctrl&&(!s.children||Array.prototype.indexOf.call(s.children,ctrl)<0))s.appendChild(ctrl);
if(warnText){if(!s._warn){s._warn=document.createElement('div');s._warn.className='send-warning'}
if(s._warn.textContent!==warnText)s._warn.textContent=warnText;
if(!s.children||Array.prototype.indexOf.call(s.children,s._warn)<0)s.appendChild(s._warn)}
else if(s._warn&&s._warn.parentNode===s)s._warn.remove()}
function scCard(r){
if(!scInScope(r))return;
var b=Array.from(c.querySelectorAll('.pend')).find(function(x){return x.dataset.sendId===r.id});
if(!b){b=document.createElement('div');b.className='b me pend';b.dataset.sendId=r.id;b.dataset.raw=norm(r.text);
var body=document.createElement('div');body.className='in';srcFill(body,r.text);b.appendChild(body);var st=document.createElement('div');st.className='pst';b.appendChild(st);c.appendChild(b)}
b._sc=r;if(r.state==='rejected'||(r.state==='unknown'&&r.diagnostic!=='queued'))b.classList.add('err');else b.classList.remove('err');var s=b.querySelector('.pst'),label=scStateText(r);
var queued=r.diagnostic==='queued'&&!r.ambiguous&&!scExpired(r)&&r.identity===scIdentity();if(queued){b.classList.add('queued');var go=null;if(r.send_now||r.runtime==='claude'/* 兼容升级前本地旧缓存 */){go=s._qgo;if(!go){go=document.createElement('button');go.type='button';go.className='send-now';go.textContent='立即发送';go.title='让会话马上读排队中的消息';go.onclick=function(){scNow(go)};s._qgo=go}}scSetStatus(s,label,'queued',go,'');return b}
var waiting=(r.state==='requesting'||r.state==='delivered')&&!r.ambiguous&&!scExpired(r)&&r.identity===scIdentity()&&r.diagnostic!=='matching_draft'&&Date.now()-r.at<60000;
if(waiting){b.classList.add('queued');scSetStatus(s,label,'waiting',null,r.attachments.length?'附件：'+r.attachments.join('、')+'；刷新后需重新选择':'');return b}b.classList.remove('queued');  // 正常投递等待中只留一行小字，不弹恢复/复制/清除按钮
if(r.state==='unknown'){b.classList.remove('queued');var ua=s._uacts;if(!ua){ua=document.createElement('div');ua.className='send-actions';s._uacts=ua;
var cb=document.createElement('button');cb.type='button';cb.textContent='清除此副本';cb.onclick=function(){var cur=b._sc||r;if(scDismiss(cur))b.remove();else scWarn('清理未保存，原文仍保留')};ua.appendChild(cb)}
scSetStatus(s,label,'unknown',ua,'');return b}  // 结果未确认不给一键恢复/复制，免得诱导重发；但保留「清除此副本」免得卡片永久卡底
var actions=s._acts;
if(!actions){actions=document.createElement('div');actions.className='send-actions';s._acts=actions;
[['恢复草稿',function(){scRestore(b._sc||r)}],['复制原文',function(){var cur=b._sc||r;tnCopy(cur.text).then(function(){note.textContent='原文已复制；原请求可能已投递，勿直接重发'},function(){note.textContent='复制失败，请选择卡片中的原文手动复制'})}],['清除此副本',function(){var cur=b._sc||r;if(scDismiss(cur))b.remove();else scWarn('清理未保存，原文仍保留')}]].forEach(function(x){var button=document.createElement('button');button.type='button';button.textContent=x[0];button.onclick=x[1];actions.appendChild(button)})}
scSetStatus(s,label,'normal',actions,r.attachments.length?'附件：'+r.attachments.join('、')+'；刷新后需重新选择':'');return b}
function scRows(){return Array.from(c.querySelectorAll('.me[data-id]:not(.pend)'))}
function scTryMatch(r,receipt){
if(r.state==='rejected'||r.ambiguous||receipt.ambiguous||receipt.state!=='correlated'||r.identity!==scIdentity()||r.revision!==(c.dataset.historyRev||''))return false;
var rows=scRows(),before=receipt.before;if(!Array.isArray(before))return false;
var at=receipt.cursor?rows.findIndex(function(x){return x.dataset.id===receipt.cursor}):-1;if(receipt.cursor&&at<0)return false;
var matches=rows.filter(function(x,i){return i>at&&before.indexOf(x.dataset.id)<0&&x.dataset.sendKey===receipt.key});
var pending=scRead(r.identity).filter(function(x){return x.state!=='rejected'&&scSamePending(x,r.text,r.attachments)});
var empty=receipt.key===SC_EMPTY_KEY&&!String(r.text||'').trim();
var matched=empty?(matches.length>=1&&matches.some(function(x){return x.dataset.id===receipt.match})):(matches.length===1&&matches[0].dataset.id===receipt.match);
if(!matched||pending.length!==1)return false;
var b=Array.from(c.querySelectorAll('.pend')).find(function(x){return x.dataset.sendId===r.id});if(!scDrop(r))return false;
if(receipt.id===r.id&&receipt.identity===r.identity&&/^[A-Za-z0-9_-]{12,80}$/.test(r.id)){
var target=matches.find(function(x){return x.dataset.id===receipt.match});
if(!target.dataset.correlatedSendId)target.dataset.correlatedSendId=r.id}
if(b){esMove(b,matches[0]);b.remove()}return true}
function scProofText(text){return String(text||'').replace(/<\/?pasted_content\b[^>]*>/g,'').replace(/(?:\n|^)[ \t]*\[附 \d+ 个文件\][\s\S]*$/,'').replace(/\[Image #\d+\]|\[Image: source:[^\]]*\]/g,'').replace(/\s+/g,' ').trim()}
function scRecover(r){
// 重启后只凭完整用户原文、转写时间与发送前游标恢复；缺证据就保留卡片。
if(r.pane!==P||r.sid!==c.dataset.sendSid||r.identity!==scIdentity()||scExpired(r)||!Number.isFinite(r.at)||!r.cursor||!Array.isArray(r.before)||r.before.indexOf(r.cursor)<0)return false;
var rows=scRows(),at=rows.findIndex(function(x){return x.dataset.id===r.cursor}),text=scProofText(r.text);if(at<0||!text||scRead(r.identity).filter(function(x){return x.state!=='rejected'&&scProofText(x.text)===text}).length!==1)return false;
var hits=rows.filter(function(x,i){var stamp=Date.parse(x.dataset.sendAt);return i>at&&r.before.indexOf(x.dataset.id)<0&&Number.isFinite(stamp)&&stamp>=r.at-5000&&stamp<=Date.now()+5000&&x.dataset.sendKey&&scProofText(x.dataset.sendText)===text});
if(hits.length!==1)return false;
return scTryMatch(r,{state:'correlated',key:hits[0].dataset.sendKey,before:r.before,cursor:r.cursor,match:hits[0].dataset.id})}
function scFeed(d){
if(!f||!t||!c)return;var current=scIdentity(),ident=d.send_identity;
var records=scAll(P);records.forEach(function(r){if(typeof qwHold==='function'&&qwHold(r))return;var receipt=(d.send_receipts||[]).find(function(x){return x.id===r.id&&x.identity===r.identity});
// 看板重启后服务端回执没了：本地还标着「排队中」的再也等不到「读到了」，直接收掉（进了队列的消息会话会读到）
if(!receipt&&Array.isArray(d.send_receipts)&&ident&&ident.key===current&&r.identity===current&&r.diagnostic==='queued'&&scDrop(r)){var stale=Array.from(c.querySelectorAll('.pend')).find(function(x){return x.dataset.sendId===r.id});if(stale)stale.remove();return}
if(!receipt&&Array.isArray(d.send_receipts)&&ident&&ident.key===current&&scRecover(r))return;
if(receipt&&ident&&ident.key===current&&r.identity===current){scUpdate(r,{state:scReceiptState(r.state,receipt.state),ambiguous:r.ambiguous||receipt.ambiguous,diagnostic:receipt.diagnostic,send_now:!!receipt.send_now,take:!!receipt.take,cursor:receipt.cursor,before:receipt.before});
r=Object.assign({},r,{state:scReceiptState(r.state,receipt.state),ambiguous:r.ambiguous||receipt.ambiguous,diagnostic:receipt.diagnostic,send_now:!!receipt.send_now,take:!!receipt.take});if(scTryMatch(r,receipt))return;
if(receipt.diagnostic==='read'&&!receipt.ambiguous&&scDrop(r)){var gone=Array.from(c.querySelectorAll('.pend')).find(function(x){return x.dataset.sendId===r.id});if(gone)gone.remove();return}}scCard(r)});  // read：会话已从队列读走，真消息已在对话里，卡片不用留。本页只看文件名会把几张截图当成同一条，以看板的判断为准
// 排队的消息始终排在对话末尾，紧贴输入框上方
var qs=Array.from(c.querySelectorAll('.pend.queued'));if(qs.some(function(b){var n=b.nextElementSibling;return n&&!(n.classList&&n.classList.contains('queued'))}))qs.forEach(function(b){c.appendChild(b)});
scSyncQueueHead();
if(c.dataset.activityFeed==='cached'&&d.tok&&d.tok!=='part'&&ident&&current&&ident.key===current&&
ident.pane===P&&P===c.dataset.sendPane&&ident.sid===c.dataset.sendSid&&!d.identity_pending&&
Array.isArray(d.order)&&d.order.length&&!c.closest('#main.busy')){
var rows=c.querySelectorAll(':scope > .b[data-id]:not(.pend)');
if(rows.length&&rows[rows.length-1].dataset.id===d.order[d.order.length-1])c.dataset.activityFeed='1'}
if(scFault)note.textContent=scFault}
function scAfter(record,state){if(scUpdate(record,{state:state})&&record.pane===P)scFeed({})}
hooks.push(scFeed);

"""
