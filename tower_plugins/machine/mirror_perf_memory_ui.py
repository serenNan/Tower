"""机器状态面板里跟整机内存有关的两块：总览页的四类占用（点了去程序页），和「记录」页的曲线、谁涨得最多。

JS 拼在 mirror_nav.PERF_JS 里，用它的 node/mem/paint；曲线数据只在看「记录」页时取，画好的图留着复用，15 秒一次的刷新不重画。
"""

CSS = """
.tn-perf{--pm-0:#257de0;--pm-1:#f47230;--pm-2:#00b894;--pm-3:#f2a600}
@media (prefers-color-scheme:dark){.tn-perf{--pm-0:#338ced;--pm-1:#e76624;--pm-2:#00a888;--pm-3:#d28e05}}
.tn-perf-bar{display:flex;gap:2px;height:12px;margin:10px 0 8px}
.tn-perf-bar i{min-width:3px;border-radius:2px}.tn-perf-bar i:first-child{border-radius:4px 2px 2px 4px}.tn-perf-bar i:last-child{border-radius:2px 4px 4px 2px}
.tn-perf-tiles{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}
.tn-perf-tile{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 6px;align-items:center;padding:8px 11px;border:1px solid var(--line);border-radius:10px;background:none;color:var(--mute);font:12px/1.5 var(--sans);text-align:left;cursor:pointer}
.tn-perf-tile:hover{border-color:var(--mute)}.tn-perf-tile span{grid-column:1/-1;display:flex;align-items:center;gap:6px}
.tn-perf-tile i{flex:none;width:8px;height:8px;border-radius:2px}.tn-perf-tile b{color:var(--fg);font-size:16px;font-weight:650;font-variant-numeric:tabular-nums}
.tn-perf-go{color:var(--faint);font-size:17px;line-height:1}
.tn-perf-nums{display:flex;gap:34px;margin:8px 0 0}.tn-perf-nums b{display:block;color:var(--fg);font-size:20px;font-weight:650;line-height:1.4;font-variant-numeric:tabular-nums}
.tn-perf-panel .tn-perf-nums small{margin:0;font-size:12px}
.tn-perf-grow{display:grid;grid-template-columns:minmax(0,1fr) auto auto;gap:12px;align-items:center;width:100%;padding:11px 0;border:0;border-top:1px solid var(--line);background:none;color:var(--fg);font:600 14px/1.4 var(--sans);text-align:left;cursor:pointer}
h3+.tn-perf-grow{border-top-color:transparent}.tn-perf-grow b{font-weight:600;font-variant-numeric:tabular-nums}.tn-perf-grow:hover{background:var(--sunk)}
.tn-perf-panel .tn-perf-over{margin:8px 0 0;font-size:13px}
.tn-perf-hist-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.tn-perf-range{display:inline-flex;border:1px solid var(--line);border-radius:8px;overflow:hidden}
.tn-perf-range button{border:0;background:none;color:var(--mute);font:12px/1.4 var(--sans);padding:5px 12px;cursor:pointer}
.tn-perf-range button+button{border-left:1px solid var(--line)}
.tn-perf-range button[aria-pressed=true]{background:var(--sunk);color:var(--fg);font-weight:600}
.tn-perf-chart svg:focus-visible{outline:2px solid var(--run);outline-offset:-2px}
.tn-perf-chart{position:relative;margin:8px 0 4px;min-height:200px}.tn-perf-chart.wait{opacity:.45}
.tn-perf-chart svg{display:block;width:100%;height:200px;touch-action:pan-y;border-radius:6px}
.tn-perf-chart text{fill:var(--faint);font:11px var(--sans)}
.tn-perf-chart .grid{stroke:var(--line);stroke-width:1}.tn-perf-chart .line{fill:none;stroke:var(--fg);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.tn-perf-chart .wash{fill:var(--fg);opacity:.08}.tn-perf-chart .tight{fill:var(--old);opacity:.2}
.tn-perf-chart .hair{stroke:var(--mute);stroke-width:1}.tn-perf-chart .dot{fill:var(--fg);stroke:var(--bg);stroke-width:2}
.tn-perf-tip{position:absolute;bottom:26px;padding:4px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--mute);font-size:12px;white-space:nowrap;pointer-events:none}
.tn-perf-tip b{color:var(--fg)}
.tn-perf-panel .tn-perf-hist-sum{margin:8px 0 0;font-size:12px}
.tn-perf-key{display:inline-block;width:9px;height:9px;margin:0 5px 0 0;border-radius:2px;background:color-mix(in srgb,var(--old) 28%,transparent)}
@media (max-width:899px){.tn-perf-range button{padding:9px 12px}.tn-perf-tiles{grid-template-columns:repeat(2,minmax(0,1fr))}.tn-perf-tile{padding:10px 12px}}
"""

JS = """
var histRange='24h',hist={},histNode=null,histDrawn='',histBusy={},histPick=0;
function perfWhole(){
  var t=data.plan.totals,sec=node('section'),h=node('h3','整机内存'),bar=node('div'),tiles=node('div'),over=node('p','其中 ');
  sec.className='tn-perf-sec';if(!t){sec.append(h,node('p','刚启动，正在统计，一两分钟后出来'));return sec}
  var parts=[['系统',t.system,'system'],['会话',t.sessions,'sessions'],['应用',t.apps,'apps'],['Tower',t.tower,'tower']],sum=parts.reduce(function(n,p){return n+p[1]},0);
  bar.className='tn-perf-bar';bar.setAttribute('aria-hidden','true');tiles.className='tn-perf-tiles';over.className='tn-perf-over';
  h.append(' ',node('small',Math.round(data.memory.total/1073741824)+'G 的内存，装了约 '+Math.round(sum/1073741824)+'G 的程序'));
  parts.forEach(function(p,i){
    var seg=node('i'),tile=navBtn('',function(){openGroup(p[2])},'tile:'+p[2],'tn-perf-tile'),top=node('span'),key=node('i'),go=node('span','›');
    seg.style.flex=p[1]+' 1 0';seg.style.background=key.style.background='var(--pm-'+i+')';bar.appendChild(seg);
    go.className='tn-perf-go';go.style.gridColumn='auto';go.setAttribute('aria-hidden','true');
    top.append(key,p[0]);tile.append(top,' ',node('b',mem(p[1])),' ',go);tile.title='看'+p[0]+'里都有谁';tiles.append(tile,' ');
  });
  over.append(mem(data.memory.compressed)+' 被压缩，'+mem(data.swap.used)+' 挪到了硬盘');
  sec.append(h,bar,tiles,over);return sec;
}
function gb(m){return mem(m*1048576)}
function clock(ts,long){
  var d=new Date(ts*1000),hm=String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0');
  return long||d.toDateString()!==new Date().toDateString()?(d.getMonth()+1)+'月'+d.getDate()+'日 '+hm:hm;
}
function histLoad(){
  var g=strip(),now=Date.now(),old=hist[histRange],want=histRange;
  if(!g||!g.open||document.hidden||histBusy[want]||(old&&now-old.tried<60000))return;
  histBusy[want]=true;
  fetch('/perf/history.json?range='+want,{credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(10000)}).then(function(r){if(!r.ok)throw Error(r.status);return r.json()})
  .then(function(d){hist[want]={tried:now,at:now,d:d}}).catch(function(){hist[want]={tried:now,failed:true,at:old&&old.at,d:old&&old.d}}).finally(function(){histBusy[want]=false;paint()});
}
function svg(tag,attrs,text){var e=document.createElementNS('http://www.w3.org/2000/svg',tag);Object.keys(attrs).forEach(function(k){e.setAttribute(k,attrs[k])});if(text!==undefined)e.textContent=text;return e}
function histNow(got,ts){return !got.failed&&got.d.end-ts<300?'现在':clock(ts)}
function histChart(got,width){
  var d=got.d;
  var H=200,T=8,B=180,wrap=node('div'),s=svg('svg',{viewBox:'0 0 '+width+' '+H,role:'img',tabindex:'0'});wrap.className='tn-perf-chart';
  var top=Math.max(4,Math.ceil(d.peak[1]/1024/4)*4),x=function(ts){return (ts-d.start)/(d.end-d.start)*width},y=function(m){return B-(m/1024/top)*(B-T)};
  s.setAttribute('aria-label','挪到硬盘的内存：最高 '+gb(d.peak[1])+'，'+histNow(got,d.now[0])+' '+gb(d.now[1])+'。左右方向键看每个时刻');s.dataset.key='hist:chart';
  var runs=[],run=null,prev=null;
  d.points.forEach(function(p){if(!prev||p[0]-prev[0]>d.gap)runs.push(run=[]);run.push(p);prev=p});
  [0,top/2,top].forEach(function(v){s.append(svg('line',{class:'grid',x1:0,x2:width,y1:y(v*1024),y2:y(v*1024)}));});
  runs.forEach(function(r){
    var tight=null,flush=function(){if(tight)s.append(svg('rect',{class:'tight',x:x(tight[0])-2,width:Math.max(4,x(tight[1])-x(tight[0])+4),y:T,height:B-T}));tight=null};
    r.forEach(function(p){if(p[2]>=2)tight=tight?[tight[0],p[0]]:[p[0],p[0]];else flush()});flush();
    var path=r.map(function(p,i){return (i?'L':'M')+x(p[0]).toFixed(1)+' '+y(p[1]).toFixed(1)}).join('');
    if(r.length>1)s.append(svg('path',{class:'wash',d:path+'L'+x(r[r.length-1][0]).toFixed(1)+' '+B+'L'+x(r[0][0]).toFixed(1)+' '+B+'Z'}));
    s.append(svg('path',{class:'line',d:r.length>1?path:path+'h.1'}));
  });
  [top/2,top].forEach(function(v){s.append(svg('text',{x:2,y:y(v*1024)+12},v+'G'))});
  [[d.start,'start',0],[(d.start+d.end)/2,'middle',width/2],[d.end,'end',width]].forEach(function(t){s.append(svg('text',{x:t[2],y:H-4,'text-anchor':t[1]},t[1]==='end'&&!got.failed?'现在':clock(t[0])))});
  var hair=svg('line',{class:'hair',y1:T,y2:B,visibility:'hidden'}),dot=svg('circle',{class:'dot',r:4,visibility:'hidden'}),tip=node('div'),at=-1;
  s.append(hair,dot);tip.className='tn-perf-tip';tip.hidden=true;wrap.append(s,tip);
  function show(i){
    at=i;var p=d.points[i],on=p?'visible':'hidden';hair.setAttribute('visibility',on);dot.setAttribute('visibility',on);tip.hidden=!p;if(!p)return;
    var px=x(p[0]);hair.setAttribute('x1',px);hair.setAttribute('x2',px);dot.setAttribute('cx',px);dot.setAttribute('cy',y(p[1]));
    tip.replaceChildren(node('b',gb(p[1])),' '+clock(p[0])+(p[2]>=4?' · 内存吃紧':p[2]>=2?' · 内存吃紧过':''));
    var room=wrap.clientWidth||width,left=px/width*room;tip.style.left=Math.max(0,Math.min(room-tip.offsetWidth,left-tip.offsetWidth/2))+'px';
  }
  function nearest(ts){var best=0;d.points.forEach(function(p,i){if(Math.abs(p[0]-ts)<Math.abs(d.points[best][0]-ts))best=i});show(best)}
  function near(e){var b=s.getBoundingClientRect();nearest(d.start+(e.clientX-b.left)/b.width*(d.end-d.start))}
  s.addEventListener('pointermove',near);s.addEventListener('pointerdown',near);s.addEventListener('pointerleave',function(){show(-1)});s.addEventListener('blur',function(){histPick=at<0?0:d.points[at][0];show(-1)});s.addEventListener('focus',function(){if(at<0&&histPick)nearest(histPick)});
  s.addEventListener('keydown',function(e){var step={ArrowLeft:-1,ArrowRight:1}[e.key];if(!step)return;e.preventDefault();show(Math.max(0,Math.min(d.points.length-1,at<0?d.points.length-1:at+step)))});
  wrap.dataset.holes=runs.length>1?'1':'';return wrap;
}
function perfHistory(box){
  var width=Math.max(280,box.clientWidth-parseFloat(getComputedStyle(box).paddingLeft)*2);histLoad();
  var got=hist[histRange],d=got&&got.d,sec=node('section'),head=node('div'),h=node('h3','挪到硬盘的内存'),pick=node('div');
  sec.className='tn-perf-sec';head.className='tn-perf-hist-head';pick.className='tn-perf-range';pick.setAttribute('role','group');pick.setAttribute('aria-label','看多久');
  h.append(' ',node('small','越高越卡'));
  [['1h','1 小时'],['24h','24 小时'],['7d','7 天']].forEach(function(r){
    var b=navBtn(r[1],function(){histRange=r[0];paint()},'range:'+r[0]);b.setAttribute('aria-pressed',String(r[0]===histRange));pick.appendChild(b);
  });
  head.append(h,pick);sec.appendChild(head);
  if(got&&(!d||!d.points.length)){sec.appendChild(node('p',d?'还没有记录，过几分钟再看':'记录没取到，稍后自动重试'));return [sec]}
  if(d){var id=[histRange,got.at,width,got.failed].join('|');if(histDrawn!==id){histNode=histChart(got,width);histDrawn=id}}
  if(!histNode){var hold=node('div','正在取记录…');hold.className='tn-perf-chart';sec.appendChild(hold);return [sec]}
  histNode.classList.toggle('wait',!d);histNode.inert=!d;sec.appendChild(histNode);
  if(!d)return [sec];
  var nums=node('div'),tips=[];nums.className='tn-perf-nums';
  [['最高（'+clock(d.peak[0])+'）',d.peak[1]],[histNow(got,d.now[0]),d.now[1]]].forEach(function(n){var one=node('div');one.append(node('small',n[0]),' ',node('b',gb(n[1])));nums.append(one,' ')});
  sec.append(nums);
  if(got.failed)tips.push('新记录没取到');if(histNode.dataset.holes)tips.push('空白处没有记录');
  var tight=d.points.some(function(p){return p[2]>=2});
  if(tips.length||tight){var sum=node('p');sum.className='tn-perf-hist-sum';if(tight){var key=node('i');key.className='tn-perf-key';sum.append(key,'内存吃紧'+(tips.length?' · ':''))}sum.append(tips.join(' · '));sec.append(sum)}
  if(!d.grew_since)return [sec];
  var grew=node('section'),title=node('h3','涨得最多');grew.className='tn-perf-sec tn-perf-grew';
  title.append(' ',node('small','从 '+clock(d.grew_since)+' 到'+histNow(got,d.grew_until)+(d.grew.length?' · 点一下看那个程序':'')));grew.appendChild(title);
  if(!d.grew.length)grew.appendChild(node('p','没有谁明显变大'));
  d.grew.forEach(function(g){
    var b=navBtn('',function(){openProgram(g[0])},'grew:'+g[0],'tn-perf-grow'),go=node('span','›');go.className='tn-perf-go';go.setAttribute('aria-hidden','true');
    b.append(node('span',g[0]),' ',node('b','+'+gb(g[1])),' ',go);grew.appendChild(b);
  });
  return [sec,grew];
}
"""
