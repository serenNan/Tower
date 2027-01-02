"""机器状态面板的一行程序和它的按钮：点一次变成「取消 / 确认」，进行中和结果都写在这一行里。

JS 拼在 mirror_nav.PERF_JS 里，用它的 node/mem/paint/poll。
"""

CSS = """
.tn-perf-btn{padding:4px 12px;min-height:30px;border:1px solid var(--line);border-radius:7px;background:transparent;color:var(--fg);font:12px/1.4 var(--sans);cursor:pointer;white-space:nowrap}
.tn-perf-btn:hover{border-color:var(--mute)}.tn-perf-btn:disabled{opacity:.5;cursor:default}
.tn-perf-panel button:focus-visible{outline:2px solid var(--run);outline-offset:-2px}
.tn-perf-btn-armed{border-color:var(--old);color:var(--old);font-weight:650}
.tn-perf-row{display:grid;grid-template-columns:minmax(0,1fr) auto auto;align-items:center;gap:12px;padding:9px 0;border-top:1px solid var(--line)}
h3+.tn-perf-row,.tn-perf-data>.tn-perf-row:first-child{border-top-color:transparent}
.tn-perf-row-name{color:var(--fg);font-weight:600;font-size:14px;overflow-wrap:anywhere}
.tn-perf-panel .tn-perf-row small{margin:1px 0 0;font-size:12px}
.tn-perf-row b{color:var(--fg);font-size:14px;font-weight:600;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.tn-perf-row b:last-child{grid-column:2/-1}
.tn-perf-row-acts{display:flex;justify-content:flex-end;gap:6px}
.tn-perf-row-armed,.tn-perf-row-hit{margin:0 -22px;padding-left:22px;padding-right:22px}
.tn-perf-row-armed{background:color-mix(in srgb,var(--old) 8%,transparent)}
.tn-perf-row-hit{background:var(--sunk);outline:0}
.tn-perf-row-gone{opacity:.6}
.tn-perf-panel .tn-perf-row .tn-perf-told,.tn-perf-msg{color:color-mix(in srgb,var(--run) 72%,var(--fg));font-weight:600}
.tn-perf-panel .tn-perf-row .tn-perf-told-err,.tn-perf-msg-err{color:var(--old);font-weight:600}
.tn-perf-panel .tn-perf-msg{flex:none;margin:0;padding:10px 22px;border-top:1px solid var(--line);background:var(--sunk);font-size:13px}
.tn-perf-live{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
@media (min-width:900px){
.tn-perf-lined .tn-perf-row{grid-template-columns:minmax(0,1fr) auto minmax(106px,auto)}.tn-perf-lined .tn-perf-row b:last-child{grid-column:2}
}
@media (max-width:899px){
.tn-perf-row{gap:10px}.tn-perf-row .tn-perf-btn{min-height:40px;padding:4px 12px;font-size:13px}
.tn-perf-row-armed,.tn-perf-row-hit{margin:0 -16px;padding-left:16px;padding-right:16px}
.tn-perf-panel .tn-perf-msg{padding:10px 16px calc(10px + env(safe-area-inset-bottom))}
}
"""

JS = """
var act=null,armedKey='',armedAt=0,armedTimer=null,spot=null,kept={},NO_CONFIRM={test_mode:1,chrome_open:1,offload_on:1,offload_limit:1};
function csrf(){return (document.body&&document.body.dataset.csrf)||(document.getElementById('remind-runtime')&&document.getElementById('remind-runtime').dataset.csrf)||''}
function actionKey(p){return (p.action||'')+':'+(p.pid||p.bundle||p.app||p.limit||p.device||'')+(p.force?'!':'')+(p.started?'@'+p.started:'')}
function disarm(){armedKey='';clearTimeout(armedTimer);armedTimer=null}
function cancelArmed(focus){disarm();wantFocus=focus||'';announce('已取消');paint()}
function announce(text){var live=document.querySelector('.tn-perf-live');if(live)live.textContent=text}
function trimName(text,name){return text.indexOf(name+' ')===0?text.slice(name.length+1):text}
function told(target,ok,text,busy){
  text=trimName(text,target.name);act={id:target.id,name:target.name,again:target.again,ok:ok,busy:!!busy,text:ok?text:'失败：'+text};
  announce(act.text.indexOf(act.name)<0?act.name+'：'+act.text:act.text);
}
function runAction(verb,target,payload,wait){
  var key=actionKey(payload),now=Date.now();if(act&&act.busy)return;
  if(!NO_CONFIRM[payload.action]){
    if(armedKey!==key){
      disarm();act=null;armedKey=key;armedAt=now;announce('再点一次确认'+verb+' '+target.name+'，按 Esc 取消');
      armedTimer=setTimeout(function(){disarm();announce('没确认，已取消');paint()},10000);paint();return;
    }
    if(now-armedAt<400)return;  // 双击的第二下不算确认
  }
  target={id:target.id,name:target.name,again:verb==='重启'};disarm();told(target,true,wait||'正在'+verb+'，最多要二十秒…',true);paint();
  fetch('/perf/action',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Board-Token':csrf()},body:JSON.stringify(payload)})
  .then(function(r){return r.json().catch(function(){return {ok:false,error:'HTTP '+r.status}}).then(function(d){
    var ok=!!(r.ok&&d.ok);told(target,ok,ok?d.message||'已完成':String(d.error||r.status));
    if(payload.action==='win_close')winStuck=d.force?{name:payload.app,at:Date.now()}:null;
    if(ok&&payload.action==='test_mode'){act=null;if(data&&data.test_budget)data.test_budget.limit=payload.limit}
    if(ok&&payload.action==='offload_limit'&&data&&data.offload)data.offload.percent=payload.limit;
  })}).catch(function(e){told(target,false,e.message||'网络异常')}).finally(function(){paint();setTimeout(poll,1500)});
}
function navBtn(label,fn,key,cls){
  var b=node('button',label);b.type='button';b.dataset.key=key;if(cls)b.className=cls;
  b.onclick=function(e){e.stopPropagation();fn()};return b;  // 重画会把按钮换掉，冒泡上去会被当成点了面板外面
}
function mkBtn(label,fn,key,cls){var b=navBtn(label,fn,key,cls||'tn-perf-btn');b.disabled=!!(act&&act.busy);return b}
function since(ts){if(!ts)return '';var h=(Date.now()/1000-ts)/3600;return h<1?'刚打开':h<24?'已开 '+Math.floor(h)+' 小时':'已开 '+Math.floor(h/24)+' 天'}
// 正指着列表、键盘停在里面、等确认或处理中：每一行留在原位，免得点错；走掉的写明，新来的排最后
function held(box,sel){
  var list=box.querySelector(sel);if(!list)return false;
  return !!(armedKey||act&&act.busy||list.querySelector(':focus-visible')||spot&&list.contains(document.elementFromPoint(spot[0],spot[1])));
}
function steady(key,rows,all,hold){
  var old=kept[key];
  if(old&&hold){
    var fresh=rows.filter(function(r){return !old.some(function(o){return o.id===r.id})});
    rows=old.map(function(o){
      var same=all.find(function(r){return r.id===o.id}),i=fresh.findIndex(function(r){return r.name===o.name&&r.group===o.group});
      return same||(i>=0?fresh.splice(i,1)[0]:{id:o.id,name:o.name,group:o.group,note:'已退出，或占用降下来了',gone:true});  // 重启后换了编号，还放在原来的位置
    }).concat(fresh);
  }
  return kept[key]=rows;
}
function perfRow(scope,item,value){
  var row=node('div'),main=node('div'),name=node('span',item.name),acts=node('div'),list=item.buttons||[],mine=act&&(act.id===item.id||act.moved&&!act.shown&&act.name===item.name&&item.group!=='sessions'),
    armed=list.find(function(b){return b.action&&actionKey(b.action)===armedKey}),
    text=mine?act.text:armed&&armed.warn?armed.warn:[since(item.started),item.note].filter(Boolean).join(' · '),sub=node('small',text);
  row.className='tn-perf-row'+(armed?' tn-perf-row-armed':'')+(item.gone?' tn-perf-row-gone':'');name.className='tn-perf-row-name';acts.className='tn-perf-row-acts';
  if(mine){act.shown=true;sub.className=act.ok?'tn-perf-told':'tn-perf-told-err'}
  main.appendChild(name);if(text)main.append(' ',sub);
  if(armed){
    var key=scope+':'+armedKey;
    acts.append(mkBtn('取消',function(){if(Date.now()-armedAt>=400)cancelArmed(key)},'cancel'),
      mkBtn('确认'+armed.label,function(){runAction(armed.label,item,armed.action,armed.wait)},key,'tn-perf-btn tn-perf-btn-armed'));
  }else list.forEach(function(b){
    acts.appendChild(mkBtn(b.label,function(){runAction(b.label,item,b.action,b.wait)},scope+':'+actionKey(b.action)));
  });
  row.append(main,' ',node('b',value!==undefined?value:item.memory?mem(item.memory):''));if(list.length)row.append(' ',acts);return row;
}
function perfList(scope,title,hint,items){
  var sec=node('section'),h=node('h3',title);sec.className='tn-perf-sec tn-perf-'+scope;
  if(hint)h.append(' ',node('small',hint));sec.appendChild(h);
  items.forEach(function(item){sec.appendChild(perfRow(scope,item))});return sec;
}
"""
