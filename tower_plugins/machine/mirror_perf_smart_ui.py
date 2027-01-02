"""机器状态面板：总览、程序、Windows、记录、工具五页，标签就是标题栏；每次打开先看总览。

归类和建议由 mirror_perf_plan 定，这里只照着画。总览和工具在这里，程序页在 mirror_perf_apps_ui，Windows 页在 mirror_perf_windows_ui，
四类占用和记录页在 mirror_perf_memory_ui，一行程序怎么确认、怎么报结果在 mirror_perf_act_ui。
JS 拼在 mirror_nav.PERF_JS 里，用它的 node/mem/paint/poll。
"""
from tower_plugins.machine import mirror_perf_act_ui as act_ui
from tower_plugins.machine import mirror_perf_apps_ui as apps_ui
from tower_plugins.machine import mirror_perf_memory_ui as memory_ui
from tower_plugins.machine import mirror_perf_windows_ui as windows_ui

TABS = (('home', '总览'), ('apps', '程序'), ('win', 'Windows'), ('hist', '记录'), ('tools', '工具'))
PANEL = ('<section class="tn-perf-panel" id="tn-perf-panel" role="dialog" aria-label="机器状态"><div class="tn-perf-head"><div class="tn-perf-tabs" role="tablist" aria-label="机器状态">'
         + ''.join(f'<button type="button" class="tn-perf-tab" role="tab" id="tn-perf-tab-{key}" data-tab="{key}" aria-controls="tn-perf-page" aria-selected="{"false" if i else "true"}" tabindex="{-1 if i else 0}">{name}'
                   + ('' if i else '<i hidden></i>') + '</button>' for i, (key, name) in enumerate(TABS))
         + '</div><button type="button" class="tn-perf-close" aria-label="关闭">×</button></div>'
         '<div class="tn-perf-data" id="tn-perf-page" role="tabpanel" aria-labelledby="tn-perf-tab-home">等待采集</div>'
         '<p class="tn-perf-msg" hidden></p><span class="tn-perf-live" role="status"></span></section>')

CSS = act_ui.CSS + memory_ui.CSS + apps_ui.CSS + windows_ui.CSS + """
.tn-perf-bg{display:none;position:fixed;inset:0;z-index:2147482998;background:rgba(0,0,0,.45)}
.tn-perf[open]>.tn-perf-bg{display:block}
.tn-perf[open]>.tn-perf-panel,body.tn-perf-below .tn-perf[open]>.tn-perf-panel,body.tn-perf-rail .tn-perf[open]>.tn-perf-panel{position:fixed;left:50%;top:50%;right:auto;bottom:auto;transform:translate(-50%,-50%);z-index:2147482999;display:flex;flex-direction:column;width:min(620px,94vw);height:min(700px,86vh);max-height:none;overflow:hidden;padding:0;border-radius:16px;background:var(--bg);color:var(--mute);border:1px solid var(--line);box-shadow:0 12px 40px rgba(0,0,0,.35)}
.tn-perf-head{flex:none;display:flex;align-items:stretch;justify-content:space-between;height:52px;padding:0 12px 0 8px;border-bottom:1px solid var(--line)}
.tn-perf-tabs{display:flex}
.tn-perf-tab{display:flex;align-items:center;gap:6px;margin-bottom:-1px;padding:2px 14px 0;border:0;border-bottom:2px solid transparent;background:none;color:var(--mute);font:500 15px/1 var(--sans);cursor:pointer}
.tn-perf-tab:hover{color:var(--fg)}.tn-perf-tab[aria-selected=true]{border-color:var(--fg);color:var(--fg);font-weight:650}
.tn-perf-tab i{min-width:18px;padding:0 5px;box-sizing:border-box;border-radius:9px;background:color-mix(in srgb,var(--wait) 18%,transparent);color:color-mix(in srgb,var(--wait) 50%,var(--fg));font:650 11px/1.65 var(--sans);text-align:center}
.tn-perf-tab i[hidden],.tn-perf-tab[hidden],.tn-perf-msg[hidden]{display:none}
.tn-perf-close{align-self:center;border:0;background:none;color:var(--mute);font-size:26px;line-height:1;cursor:pointer;padding:4px 10px 8px}
.tn-perf-close:hover{color:var(--fg)}
.tn-perf-data{flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;padding:16px 22px 18px}
.tn-perf-panel .tn-perf-status{display:flex;align-items:center;gap:8px;margin:0 0 16px;font:650 15px/1.5 var(--sans);color:var(--fg)}
.tn-perf-sec{margin:0 0 20px}
.tn-perf-sec h3{margin:0;font:650 13px/1.5 var(--sans);color:var(--fg)}
.tn-perf-sec h3 small{display:inline;margin:0 0 0 8px;font-weight:400;font-size:12px}
.tn-perf-fix{padding:12px 14px 4px;border:1px solid color-mix(in srgb,var(--wait) 55%,var(--line));border-radius:12px;background:color-mix(in srgb,var(--wait) 8%,transparent)}
.tn-perf-fix .tn-perf-row-armed{margin:0 -14px;padding-left:14px;padding-right:14px}
.tn-perf-fix .tn-perf-btn:not(.tn-perf-btn-armed):not([data-key=cancel]){border-color:var(--fg);background:var(--fg);color:var(--bg)}
.tn-perf-modes{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:9px}
.tn-perf-mode{padding:8px 11px;border:1px solid var(--line);border-radius:10px;background:none;color:var(--fg);font:600 14px/1.5 var(--sans);text-align:left;cursor:pointer}
.tn-perf-mode:hover{border-color:var(--mute)}.tn-perf-mode:disabled{cursor:default;opacity:.6}.tn-perf-panel .tn-perf-mode small{margin:0;font-weight:400;font-size:12px;line-height:1.4}
.tn-perf-mode[aria-pressed=true]{border-color:var(--fg);background:var(--fg);color:var(--bg)}.tn-perf-panel .tn-perf-mode[aria-pressed=true] small{color:inherit;opacity:.75}
.tn-perf-mode:focus-visible{outline-offset:2px!important}
.tn-perf-mode{display:grid;align-content:start;text-wrap:balance}
.tn-perf-modes+.tn-perf-row{margin-top:10px}
.tn-perf-tests{margin-bottom:0}.tn-perf-offload{margin:10px 0 0}.tn-perf-offload .tn-perf-modes{margin-top:2px}.tn-perf-win{margin-top:-8px}.tn-perf-winbar{height:8px;margin:6px 0 0}.tn-perf-panel .tn-perf-winkey{display:flex;flex-wrap:wrap;gap:0 16px;margin:6px 0 0;font-size:13px;line-height:1.5}.tn-perf-winkey span{display:inline-flex;align-items:center;gap:6px}.tn-perf-winkey i{width:8px;height:8px;border-radius:2px}
.tn-perf-win .tn-perf-voice{background:var(--pm-0)}.tn-perf-win .tn-perf-ours{background:var(--pm-3)}.tn-perf-win .tn-perf-rest{background:color-mix(in srgb,var(--mute) 60%,transparent)}.tn-perf-winbar .tn-perf-free{background:color-mix(in srgb,var(--mute) 18%,transparent)}.tn-perf-offload small{overflow-wrap:anywhere}.tn-perf-row b.tn-perf-on{color:color-mix(in srgb,var(--run) 72%,var(--fg))}
.tn-perf-panel .tn-perf-foot{margin:0;padding:12px 0 0;border-top:1px solid var(--line);font-size:12px;line-height:1.7}
.tn-perf-ios{margin:0 0 12px;padding:12px 14px 4px;border:1px solid var(--line);border-radius:12px;background:color-mix(in srgb,var(--fg) 2.5%,var(--bg))}
.tn-perf-ios-hd{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:0 0 10px}
.tn-perf-ios-hd.tn-perf-row-armed{margin:-12px -14px 0;padding:12px 14px 10px;border-radius:12px 12px 0 0}
.tn-perf-ios-hd>div{min-width:0}.tn-perf-ios-hd b{display:block;color:var(--fg);font-size:14px;font-weight:650}
.tn-perf-ios-hd small{display:block;margin-top:2px;font-size:12px;color:var(--mute)}
.tn-perf-ios-acts{display:flex;flex:none;align-items:center;gap:6px}
.tn-perf-btn-pri{border-color:var(--fg)!important;background:var(--fg)!important;color:var(--bg)!important;font-weight:600}
.tn-perf-btn-pri:hover:not(:disabled){opacity:.88}
.tn-perf-ios-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:9px 0;border-top:1px solid color-mix(in srgb,var(--line) 75%,transparent)}
.tn-perf-ios-row.tn-perf-row-armed{margin:0 -14px;padding:9px 14px}
.tn-perf-ios-main{flex:1;min-width:0}
.tn-perf-ios-ttl{display:flex;align-items:center;gap:7px;color:var(--fg);font-size:13.5px;font-weight:600}
.tn-perf-ios-ttl span{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tn-perf-ios-dot{flex:none;width:8px;height:8px;border-radius:50%;background:var(--idle)}
.tn-perf-ios-dot.ok{background:var(--run)}.tn-perf-ios-dot.soon{background:var(--wait)}.tn-perf-ios-dot.failed,.tn-perf-ios-dot.expired{background:var(--old)}.tn-perf-ios-dot.running{background:var(--done)}
.tn-perf-ios-sub{margin:2px 0 0 15px;font-size:12px;color:var(--mute);line-height:1.45;overflow-wrap:anywhere}
.tn-perf-ios-err{margin:2px 0 0 15px;font-size:12px;color:var(--old);line-height:1.45;overflow-wrap:anywhere}
@media (max-width:899px){
.tn-perf[open]>.tn-perf-panel,body.tn-perf-below .tn-perf[open]>.tn-perf-panel,body.tn-perf-rail .tn-perf[open]>.tn-perf-panel{left:0;right:0;top:auto;bottom:0;transform:none;width:100%;height:min(700px,86dvh);border-radius:16px 16px 0 0;border-width:1px 0 0}
.tn-perf-head{padding:0 8px 0 4px}.tn-perf-tab{padding:2px 10px 0}.tn-perf-close{min-width:44px;min-height:44px}
.tn-perf-data{padding:14px 16px calc(18px + env(safe-area-inset-bottom))}.tn-perf-mode{padding:9px 9px}.tn-perf-panel .tn-perf-mode small{font-size:11px}
.tn-perf-ios .tn-perf-btn{min-height:40px;padding:4px 12px;font-size:13px}
}
"""

JS = act_ui.JS + memory_ui.JS + apps_ui.JS + windows_ui.JS + """
var tab='home',tops={},switched=false,focusKey='',wantFocus='';
function goTab(name,focus){
  var g=strip();if(tab!==name){tops[tab]=g.querySelector('.tn-perf-data').scrollTop;winStuck=null}
  if(armedKey)disarm();if(name!=='apps')appHit='';tab=name;switched=true;wantFocus=focus||'';paint();
}
function openPanel(){winStuck=null;tab='home';tops={};switched=true;spot=null;kept={};resetApps('all')}
function mountTabs(g){
  var box=g.querySelector('.tn-perf-tabs'),page=g.querySelector('.tn-perf-data');if(!box||!page)return;
  page.onpointermove=function(e){spot=e.pointerType==='mouse'?[e.clientX,e.clientY]:null};page.onpointerleave=function(){spot=null};
  page.onkeydown=function(e){if(e.repeat&&e.key==='Enter')e.preventDefault()};  // 按住回车不放，不能自己走完确认
  box.onclick=function(e){var b=e.target.closest('.tn-perf-tab');if(b)goTab(b.dataset.tab)};
  box.onkeydown=function(e){
    var all=Array.from(box.children).filter(function(x){return !x.hidden}),i=all.indexOf(e.target),to={ArrowLeft:i-1,ArrowRight:i+1,Home:0,End:all.length-1}[e.key];if(i<0||to===undefined)return;
    e.preventDefault();e.stopPropagation();var b=all[(to+all.length)%all.length];goTab(b.dataset.tab);b.focus();
  };
}
function paintTabs(g){
  var n=data.plan.fix.length,hasOffload=!!(data&&data.offload);
  g.querySelectorAll('.tn-perf-tab').forEach(function(b){
    if(b.dataset.tab==='win')b.hidden=!hasOffload;
    var on=b.dataset.tab===tab,dot=b.querySelector('i');b.setAttribute('aria-selected',String(on));b.tabIndex=on?0:-1;
    if(dot){dot.hidden=!n;dot.textContent=n||'';if(n)b.setAttribute('aria-label','总览，'+n+' 项建议处理');else b.removeAttribute('aria-label')}
  });
  g.querySelector('.tn-perf-data').setAttribute('aria-labelledby','tn-perf-tab-'+tab);
}
function perfModes(box){
  var budget=data.test_budget,sec=node('section'),h=node('h3','测试档位'),modes=node('div');sec.className='tn-perf-sec tn-perf-tests';modes.className='tn-perf-modes';
  h.append(' ',node('small','同时跑几路测试 · '+(budget?'现在用了 '+budget.used+' / '+budget.limit+(budget.reserved?' · 启动占位 '+budget.reserved:''):'正在读…')));
  [[2,'流畅','电脑最顺，测试排队'],[4,'均衡','两边都照顾'],[8,'放开','测试最快，可能会卡']].forEach(function(m){
    var on=!!budget&&budget.limit===m[0],b=mkBtn(m[1]+' '+m[0],function(){if(!on)runAction('切到'+m[1],{id:'test_mode',name:'测试档位'},{action:'test_mode',limit:m[0]})},'mode:'+m[0],'tn-perf-mode');
    if(!budget)b.disabled=true;b.append(' ',node('small',m[2]));b.setAttribute('aria-pressed',String(on));modes.append(b,' ');
  });
  sec.append(h,modes);
  var runs=data.alerts.filter(function(a){return a.kind==='pytest_high_n'&&a.pid}).map(function(a){
    return {id:'test:'+a.pid,name:a.text.split(' 占 ')[0],memory:a.memory,note:'会话在跑的测试，开的路数多',buttons:[{label:'停止',action:{action:'pytest_high_n',pid:a.pid,started:a.started}}]};
  });
  steady('tests',runs,runs,held(box,'.tn-perf-tests')).forEach(function(r){sec.appendChild(perfRow('test',r))});
  return sec;
}
function offloadNow(){  // 面板关了很久再开，上次的开关不当现状；内存照样给看，写明是多久以前的
  var o=data&&data.offload,age=o&&o.at?Date.now()/1000-o.at:0;if(!o)return {state:'loading'};
  return age>60?{state:'loading',memory:o.memory,memory_age:(o.memory_age||0)+age}:o;
}
function offloadWaiting(o){return !!o&&(o.state==='loading'||!!o.memory_reading&&o.state!=='offline')}
function perfOffload(){
  var o=offloadNow(),on=o.state==='on'||o.state==='stuck'&&o.enabled,text={
    on:o.test?'正在跑 '+o.test+(o.cpu===null||o.cpu===undefined?'':' · 处理器 '+o.cpu+'%'):'测试可以派过去，最多用 '+o.percent+'% 处理器',
    off:'测试都在 Mac 上跑',closed:'Windows 上的分担程序没开，点打开会一起启动',stuck:'上一个测试还没退干净，先不接新的',
    mismatch:'Windows 上的分担程序版本对不上，要先更新它',
    offline:'连不上 Windows，看看那台电脑开着没、有没有联网',loading:'正在看 Windows 那边…'}[o.state],
    word={on:'开着',off:'关着',closed:'关着',stuck:'等一下',offline:'连不上',mismatch:'用不了',loading:''}[o.state],
    sec=node('section'),row=perfRow('offload',{id:'offload',name:'Windows 分担',note:text,buttons:
      on?[{label:'关闭',action:{action:'offload_off'},wait:'正在关闭，最多要十几秒…'}]:
      o.state==='off'||o.state==='closed'?[{label:'打开',action:{action:'offload_on'},wait:'正在打开，最多要一分钟…'}]:[]},word);
  if(on&&armedKey==='offload_off:')row.querySelector('small').textContent=o.test?'关掉会停掉正在跑的 '+o.test:'有测试正在跑的话，会一起停掉';
  sec.className='tn-perf-sec tn-perf-offload';if(o.state==='on')row.querySelector('b').className='tn-perf-on';sec.appendChild(row);
  if((o.state==='on'||o.state==='off')&&o.percent)sec.append(perfLimits(o.percent));return sec;
}
function perfWinMemory(own){  // own = 就在 Windows 那一页，不用再给去那页的按钮
  var o=offloadNow(),m=o.memory,sec=node('section'),p=node('h3','Windows 内存'),say=node('small'),bar=node('div');
  sec.className='tn-perf-sec tn-perf-win';p.className='tn-perf-winmem';p.append(' ',say);sec.appendChild(p);
  if(!own&&o.state!=='offline'&&(m||offloadWaiting(o))){var top=node('div');top.className='tn-perf-wingo';sec.replaceChildren(top);top.append(p,navBtn('看谁在占',function(){goTab('win')},'towin','tn-perf-btn'))}
  if(!m&&!offloadWaiting(o)||o.state==='offline'){say.textContent=o.state==='offline'?'连不上那台电脑':'这次没读到，过会儿再试';return [sec]}
  var old=o.memory_age,min=Math.max(1,Math.round(old/60)),key=node('p'),parts=[];
  bar.className='tn-perf-bar tn-perf-winbar';bar.setAttribute('aria-hidden','true');key.className='tn-perf-winkey';
  // 没读到之前先占住两行的位置，数出来时下面的按钮不挪
  say.textContent=m?'用了 '+mem(m.used)+' / '+mem(m.total)+(old?' · '+(min<60?min+' 分钟前':Math.round(min/60)+' 小时前'):''):'正在读…';
  parts.push(['voice','语音助手',m&&m.voice]);if(!m||m.tests!==null)parts.push(['ours','测试',m&&m.tests]);
  parts.push(['rest',m&&m.tests===null?'其他和测试':'其他',m&&m.used-m.voice-(m.tests||0)]);
  parts.forEach(function(x){var one=node('span'),dot=node('i');dot.className='tn-perf-'+x[0];one.append(dot,x[1]+' '+(!m?'…':x[2]?mem(x[2]):'没占'));key.append(one,' ')});
  parts.concat([['free','',m?m.total-m.used:1]]).forEach(function(x){if(x[2]>0){var i=node('i');i.className='tn-perf-'+x[0];i.style.flex=x[2]/(m?m.total:1)+' 1 0';bar.appendChild(i)}});
  sec.append(bar,key);return [sec];
}
function perfLimits(now){
  var box=node('div');box.className='tn-perf-modes';box.setAttribute('role','group');box.setAttribute('aria-label','最多用 Windows 多少处理器');
  [[20,'省着用'],[50,'一半'],[80,'尽量用']].forEach(function(m){
    var on=now===m[0],b=mkBtn(m[0]+'%',function(){if(!on)runAction('改成 '+m[0]+'%',{id:'offload',name:'Windows 分担'},{action:'offload_limit',limit:m[0]},'正在改成最多用 '+m[0]+'%…')},'limit:'+m[0],'tn-perf-mode');
    b.append(' ',node('small',m[1]));b.setAttribute('aria-pressed',String(on));box.append(b,' ');
  });
  return box;
}
function perfHome(box){
  var fix=steady('fix',data.plan.fix,data.plan.fix,held(box,'.tn-perf-fix')),status=node('p'),dot=node('span'),out=[status,perfWhole()];
  if(data&&data.offload)out.push(...perfWinMemory());
  status.className='tn-perf-status';dot.className='tn-perf-dot tn-perf-pressure-dot';dot.setAttribute('aria-hidden','true');status.append(dot,isStale()?STALE:data.headline);
  if(fix.length)out.push(perfList('fix','建议处理','',fix));
  out.push(perfModes(box));if(data&&data.offload)out.push(perfOffload());return out;
}
function perfIosCard(cert){
  var box=node('section'),hd=node('div'),hleft=node('div'),hacts=node('div'),allRunning=!!cert.running,busy=!!(act&&act.busy);
  var allPay={action:'ios_reinstall'},allKey=actionKey(allPay),allArmed=armedKey===allKey;
  var allHit=act&&act.id==='ios_cert';if(allHit)act.shown=true;
  box.className='tn-perf-ios';hd.className='tn-perf-ios-hd'+(allArmed?' tn-perf-row-armed':'');hacts.className='tn-perf-ios-acts';
  var sm=node('small',allHit?act.text:(cert.label+(cert.status==='expired'?' · 到期后手机上打不开':'')));
  if(allHit)sm.className=act.ok?'tn-perf-told':'tn-perf-told-err';
  else if(cert.status==='soon'||cert.status==='expired'||cert.status==='failed')sm.classList.add('tn-perf-cert-warn');
  hleft.append(node('b','手机 App 证书'),sm);
  if(allArmed){
    var cf=mkBtn('确认全部续签',function(){runAction('全部续签',{id:'ios_cert',name:'手机 App 证书'},allPay,'正在启动全部设备续签…')},'ios_cert:all','tn-perf-btn tn-perf-btn-armed');
    var cn=mkBtn('取消',function(){cancelArmed('ios_cert:all')},'cancel','tn-perf-btn');
    hacts.append(cf,cn);
  }else{
    var allBtn=mkBtn(allRunning?'续签中…':'全部续签',function(){runAction('全部续签',{id:'ios_cert',name:'手机 App 证书'},allPay,'正在启动全部设备续签…')},'ios_cert:all','tn-perf-btn tn-perf-btn-pri');
    allBtn.disabled=allRunning||busy;
    hacts.append(allBtn);
  }
  hd.append(hleft,hacts);box.append(hd);
  (cert.devices||[]).forEach(function(d){
    var pay={action:'ios_reinstall',device:d.udid},dKey=actionKey(pay),dArmed=armedKey===dKey;
    var dHit=act&&act.id==='ios_cert_'+d.udid;if(dHit)act.shown=true;
    var row=node('div'),main=node('div'),ttl=node('div'),dot=node('i'),sub=node('p'),dacts=node('div');
    row.className='tn-perf-ios-row'+(dArmed?' tn-perf-row-armed':'');main.className='tn-perf-ios-main';ttl.className='tn-perf-ios-ttl';dacts.className='tn-perf-ios-acts';
    dot.className='tn-perf-ios-dot '+(d.status||'unknown');dot.setAttribute('aria-hidden','true');
    ttl.append(dot,node('span',d.name||d.udid));
    sub.className=dHit?(act.ok?'tn-perf-ios-sub tn-perf-told':'tn-perf-ios-sub tn-perf-told-err'):'tn-perf-ios-sub';
    var expTail=d.expires_text&&d.status!=='running'&&d.status!=='unknown'?' · '+d.expires_text+' 到期':'';
    sub.textContent=dHit?act.text:((d.label||'无记录')+expTail);
    if(!dHit&&(d.status==='soon'||d.status==='expired'))sub.classList.add('tn-perf-cert-warn');
    main.append(ttl,sub);
    if(!dHit&&d.error){var er=node('p',d.error);er.className='tn-perf-ios-err';main.append(er)}
    if(dArmed){
      var dcf=mkBtn('确认续签',function(){runAction('续签 '+d.name,{id:'ios_cert_'+d.udid,name:d.name},pay,'正在给 '+d.name+' 续签…')},'ios_cert:'+d.udid,'tn-perf-btn tn-perf-btn-armed');
      var dcn=mkBtn('取消',function(){cancelArmed('ios_cert:'+d.udid)},'cancel','tn-perf-btn');
      dacts.append(dcf,dcn);
    }else{
      var b=mkBtn(d.running?'续签中…':'续签',function(){runAction('续签 '+d.name,{id:'ios_cert_'+d.udid,name:d.name},pay,'正在给 '+d.name+' 续签…')},'ios_cert:'+d.udid,'tn-perf-btn');
      b.disabled=allRunning||busy;
      dacts.append(b);
    }
    row.append(main,dacts);box.append(row);
  });
  return box;
}
function perfTools(){
  var cert=data.ios_cert,clean=data.last_clean,age=clean?Date.now()/1000-clean.at:-1,foot=node('p'),out=[],
    did=clean&&age>=0&&age<=86400?(clean.ok?'自动清过一次（'+new Date(clean.at*1000).toLocaleTimeString()+'，原占 '+mem(clean.freed_bytes)+'）':'上次自动清理失败：'+clean.error):'';
  if(cert&&cert.devices&&cert.devices.length)out.push(perfIosCard(cert));
  else if(cert&&cert.label){var r0=perfRow('tool',{id:'ios_cert',name:'手机 App 证书',note:cert.label+(cert.status==='expired'?'，手机上已经打不开':'，到期后手机上打不开'),buttons:[{label:'续签',action:{action:'ios_reinstall'}}]});if(cert.status==='soon'||cert.status==='expired')r0.querySelector('small').classList.add('tn-perf-cert-warn');out.push(r0)}
  out.push(perfRow('tool',{id:'chrome_open',name:'日常 Chrome',note:'点图标没窗口时，从这里新开一个',buttons:[{label:'打开',action:{action:'chrome_open'}}]}),
    perfRow('tool',{id:'chronod',name:'小组件服务',memory:data.chronod.memory,note:did||'占用涨高时清一下，会自动重开',buttons:[{label:'清理',action:{action:'chronod'}}]}));
  foot.className='tn-perf-foot';foot.textContent='1 分钟负载 '+data.load.one.toFixed(1)+'（'+data.load.cores+' 核）· 内存压力 '+data.pressure.label+' · '+(data.updated_at?new Date(data.updated_at*1000).toLocaleTimeString()+' 更新':'还没采集');
  out.push(foot);return out;
}
var PAGES={home:perfHome,apps:perfApps,win:perfWindows,hist:perfHistory,tools:perfTools},STALE='采集停了，下面是旧数据';
function renderPage(g){
  var box=g.querySelector('.tn-perf-data'),active=document.activeElement,top=box.scrollTop,msg=g.querySelector('.tn-perf-msg'),stale=isStale();
  if(wantFocus)focusKey=wantFocus;else if(box.contains(active))focusKey=active.dataset.key||'';else if(active&&active!==document.body)focusKey='';
  wantFocus='';
  if(act){act.shown=false;act.moved=act.again&&!data.plan.fix.concat(data.plan.programs||[]).some(function(r){return r.id===act.id})}  // 只有重启会换编号，才按名字找；别的没了就是没了
  if(tab==='win'&&!(data&&data.offload))tab='home';
  var out=PAGES[tab](box);
  if(armedKey&&!out.some(function(e){return e.matches('.tn-perf-row-armed')||e.querySelector('.tn-perf-row-armed')})){disarm();announce('它已经不在了，已取消');out=PAGES[tab](box)}  // 等确认的那一个已经没了
  var lost=act&&!act.shown?(act.text.indexOf(act.name)<0?act.name+'：':'')+act.text:'';  // 结果对应的那一行不在这一页，改在底部说
  msg.hidden=!(lost||stale&&tab!=='home');msg.textContent=lost||STALE;msg.classList.toggle('tn-perf-msg-err',!!lost&&!act.ok);
  paintTabs(g);box.replaceChildren.apply(box,out);box.scrollTop=switched?tops[tab]||0:top;
  var back=g.open&&focusKey&&Array.from(box.querySelectorAll('[data-key]')).find(function(e){return e.dataset.key===focusKey});
  if(back)back.focus({preventScroll:true});
  if(switched&&appHit){var hit=box.querySelector('.tn-perf-row-hit');if(hit)hit.scrollIntoView({block:'center'})}
  switched=false;
}
"""
