"""完整公开内容的按需分页；纯文本渲染，沿用pane只读GET路由。"""

CONTENT_CSS = """.full-actions{display:flex;gap:8px;margin-top:6px}.full-actions button,.full-view button{border:0;border-radius:8px;background:var(--sunk);color:var(--mute);padding:6px 10px;font:12px var(--sans)}
.full-view{margin:8px 0;border:1px solid var(--line);border-radius:10px;padding:10px;background:var(--code)}
.full-view pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:60vh;overflow:auto;font:12px/1.6 var(--mono);margin:8px 0}.full-status{font-size:12px;color:var(--mute)}"""

CONTENT_JS = r"""
var fullViews={},fullPane='';
async function fullLoad(kind,ref,state,paint){if(state.busy||state.eof||state.stale)return;
var pane=P,feed=FEED;state.busy=true;state.error='';paint();
try{var url=feed.replace(/\/m$/,'/content')+'?kind='+encodeURIComponent(kind)+'&ref='+encodeURIComponent(ref);
if(state.next)url+='&cursor='+encodeURIComponent(state.next);
var response=await fetch(url,{credentials:'same-origin'});
if(!response.ok)throw Error(response.status===409?'来源已变化，请关闭后重新打开':response.status===404?'来源未保存或此内容不可查看':'读取失败，请重试');
var data=await response.json();if(pane!==P||feed!==FEED)return;
if(typeof data.text!=='string')throw Error('响应里没有正文（text 缺失）');
if(typeof data.revision!=='string'||typeof data.eof!=='boolean')throw Error('响应缺少版本号或结束标记');
if(!data.eof&&(!data.next||data.next===state.next))throw Error('分页游标没有前进，已停止加载以免重复');
if(state.revision&&state.revision!==data.revision)throw Error('来源已变化，请关闭后重新打开');
state.text+=data.text;state.next=data.next;state.eof=data.eof;state.revision=data.revision;
}catch(error){if(pane===P&&feed===FEED){state.error=error.message||'读取失败，请重试';state.stale=state.error.indexOf('来源已变化')>=0}}
finally{state.busy=false;if(pane===P&&feed===FEED)paint()}}
function fullPaint(panel,state){panel.querySelector('pre').textContent=state.text;
panel.querySelector('.full-status').textContent=state.error||(state.busy?'正在读取…':state.eof?'已到记录结尾':'尚有内容');
var next=panel.querySelector('[data-full-next]');next.hidden=!!state.eof||!!state.stale;next.disabled=!!state.busy;next.textContent=state.error?'重试':'继续加载'}
function fullPanel(owner,kind,ref,state){var panel=document.createElement('div');panel.className='full-view';
var status=document.createElement('div');status.className='full-status';var pre=document.createElement('pre');
var next=document.createElement('button');next.type='button';next.dataset.fullNext='1';next.textContent='继续加载';
var close=document.createElement('button');close.type='button';close.textContent='关闭';
panel.append(status,pre,next,close);owner.appendChild(panel);
next.onclick=function(){fullLoad(kind,ref,state,function(){fullPaint(panel,state)})};
close.onclick=function(){delete fullViews[kind+':'+ref];panel.remove()};fullPaint(panel,state);return panel}
function fullOpen(owner,kind,ref){var key=kind+':'+ref,old=owner.querySelector('.full-view');if(old)old.remove();
var state=fullViews[key]||(fullViews[key]={text:'',next:null,eof:false});var panel=fullPanel(owner,kind,ref,state);
if(!state.text&&!state.error)fullLoad(kind,ref,state,function(){fullPaint(panel,state)})}
function fullDecorate(root){if(fullPane!==P){fullPane=P;fullViews={}}root.querySelectorAll('[data-content-ref],.t[data-k]').forEach(function(owner){
if(owner.querySelector('.full-actions'))return;var kinds=owner.dataset.contentRef?['text']:['input','output'].filter(function(k){return owner.dataset[k==='input'?'contentInput':'contentOutput']==='1'});
if(!kinds.length)return;var ref=owner.dataset.contentRef||owner.dataset.k,actions=document.createElement('div');actions.className='full-actions';
kinds.forEach(function(kind){var button=document.createElement('button');button.type='button';button.textContent=kind==='text'?'查看完整正文':kind==='input'?'查看完整输入':'查看完整输出';
button.onclick=function(){fullOpen(owner,kind,ref)};actions.appendChild(button);var state=fullViews[kind+':'+ref];if(state)fullPanel(owner,kind,ref,state)});owner.appendChild(actions)})}
mounts.push(function(){fullViews={};if(c)fullDecorate(c)});
"""
