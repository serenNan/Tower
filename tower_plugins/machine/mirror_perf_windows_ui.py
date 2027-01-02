"""机器状态面板的「Windows」页：那台电脑上谁在占内存，占得多的排前面，能关的带「关闭」。

清单由 mirror_perf_offload_apps 归好，随面板每次刷新一起来。JS 拼在 mirror_nav.PERF_JS 里，
用它的 node、mirror_perf_smart_ui 的 perfWinMemory/offloadNow、mirror_perf_act_ui 的 perfRow/steady。
还有窗口开着没关成的，那一行的按钮换成「强制关闭」。
"""

CSS = """
.tn-perf-wingo{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:-10px 0 -3px}
.tn-perf-win:first-child{margin-top:0}
.tn-perf-panel .tn-perf-wins{margin-top:-4px}
@media (max-width:899px){.tn-perf-wingo .tn-perf-btn{min-height:40px;font-size:13px}}
"""

JS = """
var winStuck=null;  // 刚才没关成的那个；换页、重开面板、它不在了或过了五分钟，就从头来
function winItem(r){
  var force=!!winStuck&&winStuck.name===r.name;
  return {id:'win:'+r.name,name:r.name,note:r.note,memory:r.memory,buttons:r.close?[{label:force?'强制关闭':'关闭',
    warn:force?'没保存的内容会丢':r.close,wait:'正在关，一般十几秒，最多一分钟…',action:force?{action:'win_close',app:r.name,force:true}:{action:'win_close',app:r.name}}]:[]};
}
function perfWindows(box){
  var o=offloadNow(),apps=o.memory&&o.memory.apps,out=perfWinMemory(true),list=node('div'),foot=node('p','没有按钮的是系统、网络、远程这些，关了会断线或出毛病；测试在总览的「Windows 分担」那里关');
  if(o.state==='offline'||!apps)return out;
  if(winStuck&&(Date.now()-winStuck.at>300000&&!armedKey||!apps.rows.some(function(r){return r.name===winStuck.name})))winStuck=null;
  var rows=apps.rows.map(winItem);list.className='tn-perf-wins';foot.className='tn-perf-foot';
  steady('win',rows,rows,held(box,'.tn-perf-wins')).forEach(function(r){list.append(perfRow('win',r))});
  if(apps.small.memory)list.append(perfRow('win',{id:'win-small',name:'其余 '+apps.small.count+' 个小的',note:'每个都不到 30M',memory:apps.small.memory}));
  out.push(list,foot);return out;
}
"""
