"""按服务端源序插入消息；断线窗口无交集时追补所有after页。"""

ORDER_JS = r"""
function orderedInsert(msgs){var anchor=null,fresh=0;
for(var i=msgs.length-1;i>=0;i--){var m=msgs[i],x=c.querySelector('[data-id="'+m.id+'"]');
if(x){upd(x,m);anchor=c.querySelector('[data-id="'+m.id+'"]');continue}
if(swap(m)){anchor=c.querySelector('[data-id="'+m.id+'"]');continue}
var box=document.createElement('div');box.innerHTML=m.html;var node=box.firstElementChild;
if(node){c.insertBefore(node,anchor);anchor=node;fresh++}}
return fresh}
function viewAnchor(){if(!c.getBoundingClientRect)return null;var top=c.getBoundingClientRect().top;
var node=Array.from(c.querySelectorAll('.b[data-id]')).find(function(x){return x.getBoundingClientRect().bottom>top});
return node?{node:node,top:node.getBoundingClientRect().top}:null}
function keepAnchor(anchor){if(!anchor||!anchor.node.isConnected)return;
var moved=anchor.node.getBoundingClientRect().top-anchor.top;if(Math.abs(moved)>=1)c.scrollTop+=moved}  // 没挪动就不写：写一次 iPhone 的惯性滑动就停
var catching=false,latestPending=null;
function needsCatch(msgs){var rows=Array.from(c.querySelectorAll('.b[data-id]:not(.pend)'));
return rows.length&&msgs.length&&!msgs.some(function(m){return rows.some(function(x){return x.dataset.id===m.id})})}
function historyError(msgs,text,retry){var old=c.querySelector('.history-gap');if(old)old.remove();
var button=document.createElement('button');button.className='history-gap more';button.textContent=text+' · 重试';
button.onclick=function(){button.remove();if(retry)retry();else catchUp(msgs)};c.appendChild(button)}
async function catchUp(msgs){latestPending=msgs;if(catching)return;catching=true;var pane=P,feed=FEED,generation=HGEN;
try{var rows=Array.from(c.querySelectorAll('.b[data-id]:not(.pend)')),after=rows.length?rows[rows.length-1].dataset.id:null;
if(!after){add(msgs,true);return}
for(;;){var response=await fetch(feed+'?after='+encodeURIComponent(after),{credentials:'same-origin'});
if(!response.ok)throw Error(response.status===409?'历史来源已变化，请刷新':'历史补读失败');
var data=await response.json();if(pane!==P||feed!==FEED||generation!==HGEN)return;
if(!Array.isArray(data.msgs))throw Error('历史响应不完整');
if(data.msgs.length){var next=data.msgs[data.msgs.length-1].id;if(next===after&&data.more_after)throw Error('历史游标未推进');add(data.msgs,true);after=next}
else if(data.more_after)throw Error('历史游标未推进');
if(!data.more_after)break}
var pending=latestPending;latestPending=null;if(pending)add(pending,true);
}catch(error){if(pane===P&&feed===FEED&&generation===HGEN)historyError(latestPending||msgs,error.message||'历史补读失败')}
finally{if(pane===P&&feed===FEED&&generation===HGEN)catching=false}}
mounts.push(function(){catching=false;latestPending=null});
"""
