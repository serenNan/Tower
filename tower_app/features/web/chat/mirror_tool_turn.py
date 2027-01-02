"""按对话轮次收起工具记录，保留原消息节点和分页顺序。"""

CSS = r"""
.chat>.b.tool-hidden,.chat>.b.tool-closed>:not(.tool-summary){display:none!important}
.chat>.b.tool-closed,.chat>.b.tool-hidden+.b:not(.tool-hidden){margin-top:0}
.chat .tool-summary{display:flex;align-items:center;gap:7px;min-height:32px;padding:3px 2px;
border:0;background:none;color:var(--mute);font:400 var(--fz-s)/1.5 var(--sans);cursor:pointer;text-align:left}
.chat .tool-summary::before{content:'▸'}
@media(pointer:coarse){.chat .tool-summary{position:relative;z-index:1;min-height:40px;margin-block:-4px}}
.chat .tool-summary[aria-expanded=true]::before{content:'▾'}
.chat .tool-summary.has-error{color:var(--old);max-width:100%;flex-wrap:wrap;gap:3px 7px;overflow-wrap:anywhere}
.chat .tool-summary strong{font-size:1.08em;font-weight:550;color:var(--old)}
.chat .tool-summary small{font-size:inherit;color:var(--mute)}
.chat .tool-summary:hover{color:var(--acc)}
#act .av{display:none}
"""

JS = r"""
function toolTurns(rows){
  var groups=[], current=[];
  for(var row of rows){
    var classes=row.classList;
    if(classes.contains('me')||classes.contains('done')){current=[];continue}
    if(!classes.contains('tg')&&!classes.contains('bg'))continue;
    if(row.querySelector('.phase')?.textContent==='待确认'||row.querySelector('.m.wait'))continue;
    if(!current.length)groups.push(current);
    current.push(row)
  }
  return groups
}
// 同一条命令后来做成了就不算；last：最后一步就是没成的那步，后面再没做成别的
function toolFailure(outcomes){
  var pending=new Map(),last=outcomes[outcomes.length-1];
  for(var [operation,reason] of outcomes){
    if(operation)pending.delete(operation);
    if(reason)pending.set(operation||Symbol(),reason)
  }
  return {count:pending.size,last:!!(last&&last[1]),
    reason:pending.size?Array.from(pending.values()).pop()+(pending.size>1?' 等 '+pending.size+' 项失败':''):''}
}
// 收工：有完成行；没有完成行的（Codex 等）看答过话、会话也停下了。用户接着说了话的不算，可能是做到一半插的
function toolTurnOver(row){
  var page=row.parentNode,said=false;
  while((row=row.nextElementSibling)){
    var classes=row.classList;
    if(classes.contains('done'))return true;
    if(classes.contains('me'))return false;
    if(classes.contains('ai')&&!classes.contains('img'))said=true
  }
  return said&&!!page?.toolIdle
}
hooks.push(function(d){
  if(!c||!d.status)return;
  var idle=d.status!=='在跑'&&d.status!=='等确认';
  if(!!c.toolIdle!==idle){c.toolIdle=idle;foldToolTurns(c)}
});
function paintToolTurn(rows,expanded,key){
  var host=expanded?rows[0]:rows[rows.length-1],button=null,failed=0,running=false,outcomes=[];
  for(var row of rows){
    var existing=row.querySelector('.tool-summary');
    if(existing){if(row===host)button=existing;else existing.remove()}
    row.classList.toggle('tool-hidden',!expanded&&row!==host);
    row.classList.toggle('tool-closed',!expanded&&row===host);
    var group=row.querySelector('.grp');
    if(group?.dataset.outcomes)outcomes.push(...JSON.parse(group.dataset.outcomes));
    else if(row.classList.contains('err'))outcomes.push(['','后台命令失败']);
    else if(row.querySelector('.grp.err'))failed++;
    if(row.querySelector('.phase')?.textContent==='进行中')running=true
  }
  if(!button){
    if(host.classList.contains('bg')&&host.lastChild?.nodeType===3){
      var text=document.createElement('span');text.append(host.lastChild);host.append(text)
    }
    button=document.createElement('button');button.type='button';button.className='tool-summary';host.prepend(button)
  }
  // 收工时停在没成的那步才标红；还在做，或后面又做成了别的，只在灰字里带一句
  var failure=toolFailure(outcomes),reason=failure.last&&toolTurnOver(rows[rows.length-1])?failure.reason:'';
  var count=rows.length+' 组操作'+(failed?' · '+failed+' 组失败':'')+(running?' · 进行中':'');
  var label='执行过程 · '+count+(failure.count?' · '+failure.count+' 步没成':'');
  if(reason){
    if(button.textContent!==reason+' '+count){
      var brief=document.createElement('strong'),meta=document.createElement('small');
      brief.textContent=reason;meta.textContent=count;button.replaceChildren(brief,' ',meta)
    }
  }else if(button.textContent!==label)button.textContent=label;
  button.classList.toggle('has-error',!!reason||failed>0);
  button.setAttribute('aria-expanded',String(expanded));
  button.onclick=function(){
    var top=button.getBoundingClientRect().top;
    tset(key,!expanded);
    if(!expanded&&failure.count){
      for(var item of rows){
        var detail=item.querySelector('.grp.err');
        if(detail)detail.classList.add('open')
      }
    }
    var next=paintToolTurn(rows,!expanded,key);
    next.focus({preventScroll:true});
    c.scrollTop+=next.getBoundingClientRect().top-top;sync()
  };
  return button
}
function fillToolHistory(root){
  if(root.toolFillPending||root.toolFillCount>=5)return;
  root.toolFillPending=true;
  requestAnimationFrame(function(){
    root.toolFillPending=false;
    if(root!==c||loading||!moreOld||!root.clientHeight||root.scrollHeight>root.clientHeight)return;
    root.toolFillCount=(root.toolFillCount||0)+1;
    older()
  })
}
function foldToolTurns(root){
  var state=tget(),collapsed=false;
  for(var rows of toolTurns(root.children)){
    var key='turn:'+rows[0].dataset.id;
    // 往上补出更早的步骤，这一轮的头一步就换了：展开状态跟过去，正看着的内容不能合上
    var before=rows.find((row,at)=>at&&state[tkey('turn:'+row.dataset.id)]);
    if(before){tset('turn:'+before.dataset.id,false);tset(key,true);state=tget()}
    var expanded=!!state[tkey(key)];
    paintToolTurn(rows,expanded,key);
    if(!expanded)collapsed=true
  }
  if(collapsed&&root.isConnected)fillToolHistory(root)
}
"""
