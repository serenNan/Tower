"""排队气泡旁的「编辑」「删除」：请后端从 AI 手里取回这一条，编辑就放回输入框，删除给一次撤销。
按钮由 scSyncQueueHead 统一挂上和收掉；同一会话一次只取一条，断网用同一编号重试一次，不会取两次。"""
from tower_app.features.web.core.mirror_icons import svg

CSS = """
html:not(#_s):not(#_t):not(#_u) body .chat>.b.me.pend.queued.has-qw{display:grid!important;grid-template-columns:auto minmax(0,auto);justify-content:end;align-items:center!important;column-gap:6px;max-width:min(100%,640px)!important}
html:not(#_s):not(#_t):not(#_u) body .chat>.b.me.pend.queued.has-qw>:not(.qw-ops){grid-column:2;justify-self:end;min-width:0}
.has-qw>.qw-ops{grid-column:1;grid-row:1/span 4}
.qw-ops{display:flex;flex:none;gap:2px}
.qw-ops button{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;padding:0;border:0;border-radius:var(--r-sm);background:none;color:var(--mute);cursor:pointer;transition:background .15s,color .15s}
.qw-ops button:hover:not(:disabled){background:var(--sunk);color:var(--fg)}
.qw-ops button.qw-del:hover:not(:disabled){color:var(--old)}
.qw-ops button:disabled{opacity:.4;cursor:default}
.qw-ops svg{width:15px;height:15px;stroke:currentColor;fill:none;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.qw-undo{margin-left:6px;min-height:28px;padding:0 8px;border:0;border-radius:var(--r-sm);background:none;color:var(--acc);font:inherit;font-weight:600;cursor:pointer}
.qw-undo:hover{background:var(--sunk)}
@media(hover:hover) and (pointer:fine) and (min-width:601px){.qw-ops{opacity:.45;transition:opacity .15s}.has-qw:hover .qw-ops,.qw-ops:focus-within{opacity:1}}
@media(pointer:coarse),(max-width:600px){.qw-ops{gap:0}.qw-ops button{width:40px;height:40px}.qw-undo{min-height:40px}}
"""

JS = r"""
var QW_PEN='__PEN__',QW_DEL='__DEL__',qwBusy=null,qwNext=0,QW_KEEP=540000;
function qwPaint(boxes){boxes.forEach(function(b){
var r=b._sc,on=!!(r&&r.take&&r.diagnostic==='queued'&&!r.ambiguous&&b.classList.contains('queued'));
if(!on){if(b._qw){b._qw.remove();b._qw=null;b.classList.remove('has-qw')}return}
if(!b._qw){var o=document.createElement('div');o.className='qw-ops';
o.appendChild(qwBtn('qw-pen',QW_PEN,'编辑这条',function(){qwTake(b,false)}));
o.appendChild(qwBtn('qw-del',QW_DEL,'删除这条',function(){qwTake(b,true)}));
b._qw=o;b.insertBefore(o,b.firstChild);b.classList.add('has-qw')}
Array.prototype.forEach.call(b._qw.children,function(x){x.disabled=qwBusy===r.pane})})}
function qwBtn(cls,icon,label,run){var x=document.createElement('button');x.type='button';x.className=cls;x.innerHTML=icon;x.title=label;x.setAttribute('aria-label',label);x.onclick=run;return x}
function qwAsk(r,tok,again){
return fetch('/s/'+encodeURIComponent(r.pane)+'/queue-take',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Board-Token':tok,'X-Send-Identity':r.identity},body:JSON.stringify({id:r.id})})
.then(function(res){return res.text().then(function(x){return {ok:res.ok,x:x}})})
.catch(function(){if(again)throw new Error('offline');return new Promise(function(ok){setTimeout(ok,900)}).then(function(){return qwAsk(r,tok,true)})})}
// 结果没拿到（断网、刷新了页面）：原文先留在气泡上不许收，连上后用同一编号再要一次，后台会给回第一次的结果。
function qwHold(r){
if(!r.taking)return false;
var b=scCard(r);if(!b||r.pane!==P||r.identity!==scIdentity())return true;
if(qwBusy||Date.now()<qwNext)return true;
if(Date.now()-r.takingAt>QW_KEEP){scUpdate(r,{taking:'',state:'unknown',diagnostic:'unknown'});return true}
qwTake(b,r.taking==='del');return true}
function qwFiles(b,paths){  // 本页还留着原附件就用原来的（有缩略图）；刷新过就只剩路径，照样能发，不用重新上传
var kept=b._scFiles||[];
if(kept.length===paths.length&&kept.every(function(a,i){return a.path===paths[i]}))return scAttUrls(kept.slice());
return paths.map(function(p){return {f:{name:p.split('/').pop().replace(/^\d{6}-/,''),type:'',size:0},path:p,url:'',accessNote:'已上传'}})}
function qwPut(text,files){
var draft=t.value;t.value=text+(draft.trim()?(text?'\n':'')+draft:'');
if(files.length){atts=files.concat(atts);cards()}
if(typeof inFire==='function')inFire();t.setSelectionRange(text.length,text.length);grow();if(window.tnInputFocus)window.tnInputFocus();
return draft.trim()?'已取回，放在你正在写的草稿前面':'已取回到输入框，改完再发'}
function qwPark(r,text,files){  // 等结果时切走了会话：放进原会话的草稿，回去就能看到
var key='mirror-draft:'+r.pane+':'+r.identity,old='';
if(files.length)text+='\n\n[附 '+files.length+' 个文件]\n'+files.map(function(a){return a.path}).join('\n');
try{old=sessionStorage.getItem(key)||'';sessionStorage.setItem(key,text+(old.trim()?'\n'+old:''))}catch(e){scWarn('草稿保存失败，原文：'+text)}}
function qwTake(b,del){
var r=b._sc;if(!r||qwBusy)return;
var again=!!r.taking,mark={taking:del?'del':'edit',takingAt:r.taking&&r.takingAt||Date.now()};
if(!scUpdate(r,mark))return;r=b._sc=Object.assign({},r,mark);
qwBusy=r.pane;scSyncQueueHead();note.textContent=del?'正在删除…':'正在取回…';
return qwAsk(r,f.dataset.tok).then(function(a){
var here=P===r.pane&&scIdentity()===r.identity;
if(!a.ok){  // 后台明确没取回：卡片恢复原样，是排队还是已读走由下一次刷新说了算；断网后再问才说没有的，说不准，留着原文给人看
var off=again?{taking:'',state:'unknown',diagnostic:'unknown'}:{taking:''};
scUpdate(r,off);b._sc=Object.assign({},r,off);if(here)note.textContent=a.x||'没有取回，请重试';return}
var d=JSON.parse(a.x),text=d.text,files=qwFiles(b,d.files||[]);
if(r.prefixLength)text=text.slice(r.prefixLength);
var lost=(d.lost||[]).join('\n'),said='';
scDrop(r);b.remove();  // 先收记录再放回输入框，同一轮里做完：后面哪怕出错也不会再放第二遍
if(!here){if(!del)qwPark(r,text,files);if(lost)qwPark(r,lost,[]);return}
if(!del)said=qwPut(text,files);
if(lost){qwPut(lost,[]);said='有一条终端里排的消息没能补排，已放进输入框'}
note.textContent=said||'已删除，不会发出。';
if(d.note)note.textContent+='；'+d.note;
if(del){var u=document.createElement('button');u.type='button';u.className='qw-undo';u.textContent='撤销';
u.onclick=function(){if(P!==r.pane||scIdentity()!==r.identity)return;u.remove();note.textContent='';sendText(text,files)};note.appendChild(u)}
},function(){qwNext=Date.now()+5000;if(P===r.pane)note.textContent='网络不通，原文留在气泡上，连上后自动接着取'}).finally(function(){qwBusy=null;scSyncQueueHead();poll()})}
""".replace("__PEN__", svg("pencil")).replace("__DEL__", svg("trash-2"))
