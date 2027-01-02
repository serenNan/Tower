"""机器状态面板的「程序」页：按类筛、按内存或 CPU 排；正指着列表或等确认时不换位置，免得点错程序。

JS 拼在 mirror_nav.PERF_JS 里，用它的 node/mem/paint 和 mirror_perf_act_ui 的 perfRow/steady。
"""

CSS = """
.tn-perf-chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 10px}
.tn-perf-chip{border:1px solid var(--line);border-radius:16px;background:none;color:var(--mute);font:13px/1.4 var(--sans);padding:5px 12px;cursor:pointer;white-space:nowrap}
.tn-perf-chip b{color:var(--fg);font-weight:600;font-variant-numeric:tabular-nums}.tn-perf-chip:hover{border-color:var(--mute)}
.tn-perf-chip[aria-pressed=true],.tn-perf-chip[aria-pressed=true] b{background:var(--fg);border-color:var(--fg);color:var(--bg)}
.tn-perf-chip:focus-visible{outline-offset:2px!important}
.tn-perf-bar2{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 0 4px}
.tn-perf-panel .tn-perf-bar2 small,.tn-perf-panel .tn-perf-apps-note{margin:0;font-size:12px}
.tn-perf-panel .tn-perf-apps-note{margin:0 0 8px;color:var(--mute)}
.tn-perf-apps-left{display:block;padding:11px 0;border-top:1px solid var(--line)}
@media (max-width:899px){.tn-perf-chip{padding:8px 12px}}
"""

JS = """
var GROUPS=[['all','全部'],['apps','应用'],['sessions','会话'],['system','系统'],['tower','Tower']];
var appGroup='all',appSort='memory',appHit='';
function resetApps(group){appGroup=group;appSort='memory';kept.apps=null;appHit='';tops.apps=0}
function openGroup(group){resetApps(group);goTab('apps','group:'+group)}
function openProgram(name){
  var group=GROUPS.find(function(g){return g[1]===name});if(group)return openGroup(group[0]);
  resetApps('all');appHit=name;goTab('apps','hit');
}
function appRows(box){
  var all=data.plan.programs.filter(function(r){return appGroup==='all'||r.group===appGroup}),rows=all.filter(function(r){return appSort==='memory'||r.cpu>=1});
  rows.sort(function(a,b){return b[appSort]-a[appSort]});return steady('apps',rows,all,held(box,'.tn-perf-apps'));
}
function appLeft(){
  if(appSort==='cpu')return '100% 等于占满 1 个核；没列出的都不高';
  var t=data.plan.totals,sum=0,left;if(!t)return '';
  Object.keys(t).forEach(function(k){if(appGroup==='all'||k===appGroup)sum+=t[k]});
  left=data.plan.programs.reduce(function(n,r){return appGroup==='all'||r.group===appGroup?n-r.memory:n},sum);
  return left>=52428800?'其余小的加起来 '+mem(left):'';
}
function perfApps(box){
  if(!data.plan.programs)return [node('p','正在取程序清单…')];
  var t=data.plan.totals,chips=node('div'),bar=node('div'),sort=node('div'),list=node('div'),out=[chips],hover=matchMedia('(hover:hover)').matches;
  chips.className='tn-perf-chips';chips.setAttribute('role','group');chips.setAttribute('aria-label','只看哪一类');
  GROUPS.forEach(function(g){
    var n=t&&(g[0]==='all'?t.apps+t.sessions+t.system+t.tower:t[g[0]]),b=navBtn(g[1],function(){resetApps(g[0]);paint()},'group:'+g[0],'tn-perf-chip');
    if(t)b.append(' ',node('b',mem(n)));b.setAttribute('aria-pressed',String(g[0]===appGroup));chips.append(b,' ');
  });
  var rows=appRows(box),note={sessions:'会话得一直开着，不建议关。Claude '+data.claude.count+' 个，Codex '+data.codex.count+' 个（空闲 '+data.codex.idle+'）。',system:data.plan.note}[appGroup];
  if(note){var tip=node('p',note);tip.className='tn-perf-apps-note';out.push(tip)}
  if(appHit&&!rows.some(function(r){return r.name===appHit})){var miss=node('p','「'+appHit+'」现在没单独列出：已退出，或占用降下来了');miss.className='tn-perf-apps-note';miss.tabIndex=-1;miss.dataset.key='hit';out.push(miss)}
  bar.className='tn-perf-bar2';sort.className='tn-perf-range';sort.setAttribute('role','group');sort.setAttribute('aria-label','怎么排');
  [['memory','按内存'],['cpu','按 CPU']].forEach(function(s){
    var b=navBtn(s[1],function(){appSort=s[0];kept.apps=null;appHit='';box.scrollTop=0;paint()},'sort:'+s[0]);b.setAttribute('aria-pressed',String(s[0]===appSort));sort.appendChild(b);
  });
  bar.append(node('small','共 '+rows.filter(function(r){return !r.gone}).length+' 个 · '+(hover?'鼠标停在列表上时不换位置':'等你确认时不换位置')),sort);
  list.className='tn-perf-apps'+(rows.some(function(r){return (r.buttons||[]).length})?' tn-perf-lined':'');  // 有按钮时，没按钮的行也让出位置，数字才对得齐
  rows.forEach(function(r){
    var name=appGroup==='all'&&r.group!=='apps'&&GROUPS.find(function(g){return g[0]===r.group})[1],
      row=perfRow('apps',name&&r.note?Object.assign({},r,{note:name+' · '+r.note}):name?Object.assign({},r,{note:name}):r,r.gone?'':appSort==='cpu'?Math.round(r.cpu)+'%':mem(r.memory));
    if(r.name===appHit){row.classList.add('tn-perf-row-hit');row.tabIndex=-1;row.dataset.key='hit'}
    list.appendChild(row);
  });
  if(!rows.length)list.appendChild(node('p',appSort==='cpu'?'现在没有占 CPU 的':'这一类没有占得多的'));
  out.push(bar,list);
  var left=appLeft();if(left){var end=node('small',left);end.className='tn-perf-apps-left';out.push(end)}
  return out;
}
"""
