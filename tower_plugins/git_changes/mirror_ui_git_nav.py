"""Git 面板的导航部分：身份头、「改动 | 历史」页签、过滤框、三组改动列表。只放列表，不放内容——
点文件 / 提交在中栏工作台打开（mirror_ui_git_work）。右栏和手机全屏页用同一份 tgPanelHtml()。

长列表：每组先画 15 条，「显示其余 N 个」再展开；过滤作用于全部条目；未跟踪 ≥50 条默认折叠。
所有 Git 文本（路径、分支、错误原文）一律 esc()。"""

NAV_JS = r"""
var TG_G=[["staged","已暂存","已 add，等提交","HEAD → 暂存区"],["unstaged","未暂存","改了，还没 add","暂存区 → 工作文件"],["untracked","未跟踪","新文件","Git 还没记录的新文件"]];
var TG_ST={M:"修改",A:"新增",D:"删除",R:"重命名",C:"复制",T:"类型变了",U:"冲突","?":"新文件"};
function tgFolded(g){var v=TG.fold[g],o=tgOwn();if(v!==undefined)return v;if(TG.q.trim())return false;
  return g==="rest"||(g==="merged"&&!!o&&o.mine.length>0)||(g==="untracked"&&tgGroup(g).length>=50)}
function tgCap(g){return TG.more[g]||(TG.q.trim()?200:15)}
function tgBan(t){return '<div class="tg-ban">'+t+'</div>'}
function tgErr(msg,act){return '<div class="tg-em"><b class="tg-bad">'+esc(msg)+'</b><br>这不代表没有改动。<button type="button" class="tg-btn" data-tgact="'+(act||"refresh")+'">重试</button></div>'}
function tgNotRepo(d){return !!d&&d.state==="error"&&(d.error_code==="not_git"||d.error_code==="path_missing")}
function tgRef(d){
  if(!d)return "";
  var m=tgLast(),b=tgWtb();
  if(m)return '<span class="tg-ref" title="'+esc(m.branch)+'">'+esc(m.branch.replace(/^worktree-/,""))+'</span>';
  if(d.detached&&tgWtOn()==="cmd")return '<span class="tg-ref" title="游离 HEAD @'+esc((d.head||"").slice(0,7))+'：没挂分支的临时目录">'+esc(bn(b.selected))+'</span>';
  if(d.detached&&d.head)return '<span class="tg-ref tg-warn" title="游离 HEAD：现在不在任何分支上，新提交不属于任何分支">游离 @'+esc(d.head.slice(0,7))+'</span>';
  if(!d.branch)return "";
  return '<span class="tg-ref" title="'+esc(d.branch)+'">'+esc(d.branch)+'</span>'}
/* 手上没有未提交改动、但上次的分支已合并：整个面板讲那个分支 */
function tgLast(){var o=tgOwn();return o&&!o.mine.length&&o.merged&&o.merged.branch?o.merged:null}
/* 自动跟过去的理由：cmd=命令正在那棵树里跑，last=上次进的树还没合并 */
function tgWtOn(){var b=tgWtb();return b&&b.source==="auto"&&(b.reason==="cmd"||b.reason==="last")?b.reason:""}
/* 工作树选择器：只换「看哪个树」，不执行 checkout；自动态一句话说清，手选态标出目录防同名分支混淆 */
function tgWtBranch(o){return o.branch||(o.main?"main":"（游离）")}
/* 下拉里每行：分支名全写，目录只写有区分度的末段（完整路径在 title） */
function tgWtShort(o,main){
  if(o.main)return "主树";
  var pre=main+"/.claude/worktrees/";
  if(main&&o.path.indexOf(pre)===0)return o.path.slice(pre.length);
  return o.path.split("/").filter(Boolean).slice(-2).join("/")}
function tgWtRowBranch(o){return o.detached?"游离 @"+(o.head||"HEAD"):tgWtBranch(o)}
/* 排序：当前 → 本会话涉及 → 其余按名字；游离、失效各自殿后 */
function tgWtSort(b,main){
  var inv=b.involved||[],rank=function(o){return o.path===b.selected?0:(inv.indexOf(o.path)>=0?1:2)};
  return (b.options||[]).slice().sort(function(x,y){
    return rank(x)-rank(y)||tgWtShort(x,main).localeCompare(tgWtShort(y,main))})}
function tgWtRow(o,b,man,main){
  var cur=o.path===b.selected,sel=cur&&man,inv=(b.involved||[]).indexOf(o.path)>=0;
  var tip=esc(o.path)+"（"+esc(tgWtRowBranch(o))+"）";
  var body='<span class="tg-wtsel-b">'+esc(tgWtRowBranch(o))+'</span><span class="tg-wtsel-d">'+esc(tgWtShort(o,main))+'</span>'
    +(cur?'<span class="tg-tag">当前</span>':(inv?'<span class="tg-tag" title="本会话读写过这棵树">本会话</span>':""));
  if(o.prunable)return '<div role="option" aria-disabled="true" class="tg-wtsel is-off" title="'+tip+'，目录已不存在，不能选">'+body+'</div>';
  return '<button type="button" role="option" class="tg-wtsel'+(cur?" is-cur":"")+(o.detached?" is-dim":"")+'" aria-selected="'+(sel?true:false)+'" data-tgwtsel="'+esc(o.path)+'" title="'+tip+'">'+body+'</button>'}
function tgWtOpts(b,man){
  var main=((b.options||[]).filter(function(o){return o.main})[0]||{}).path||"";
  var rows=tgWtSort(b,main),g=[[],[],[]];
  rows.forEach(function(o){g[o.prunable?2:(o.detached?1:0)].push(o)});
  var cap=["","游离 HEAD（临时树，没挂分支）","已失效（目录不存在，不可选）"];
  return g.map(function(a,i){return a.length?(cap[i]?'<div class="tg-wtp-g">'+cap[i]+'</div>':"")+a.map(function(o){return tgWtRow(o,b,man,main)}).join(""):""}).join("")}
function tgWtName(o){var n=tgWtBranch(o);return n+" · "+o.label}
/* 三态：recognized（有把握看哪棵树）/ ambiguous（多棵都可能，不替人挑）/ unidentified（没有证据） */
function tgWtStatus(){var b=tgWtb();return (b&&b.status)||"recognized"}
/* 多候选时服务端默认挑了最近活动（写入 / 未提交改动 / 提交）的那棵（source=recent）：头部写明当前看的是哪棵 */
function tgWtRecent(b){return tgWtStatus()==="ambiguous"&&!!b&&b.source==="recent"?((b.options||[]).filter(function(o){return o.path===b.selected})[0]||{}).label||"":""}
function tgWtAutoLabel(b){
  if(tgWtStatus()==="ambiguous")return "多候选";
  if(tgWtStatus()==="unidentified")return "未关联任务";
  if(!b||!b.selected)return "自动";
  var hit=(b.options||[]).filter(function(o){return o.path===b.selected})[0];
  if(!hit||hit.main||tgWtOn())return "自动";  /* 主目录不重复显示分支，本来就写在旁边 */
  return hit.label}
/* 自动落在主树：有写证据是「识别到」，没证据只是兜底，一眼分开 */
function tgWtMainTag(b){var on=tgWtOn();if(on)return on==="cmd"?"正在干活":"上次在这";
  if(tgOwn()&&b.main)return tgLast()?"已合并":"主树";
  return b.reason==="main-write"?"主树":(b.reason==="main"?"暂按主树":"自动")}
function tgWtInside(){var b=tgWtb();return tgWtStatus()==="recognized"&&!!(b&&b.source==="pick")}
/* 非 recognized 时一句话说清：下面看的是会话目录，不是任务工作树 */
function tgWtHint(){
  var b=tgWtb(),st=tgWtStatus(),gone=b&&b.pick_gone?"你选的「"+b.pick_gone+"」已不存在，当前按自动显示":"";
  if(st==="ambiguous")return (gone?gone+"；":"")+"发现 "+(((b&&b.candidates)||[]).length)+" 个任务工作树"+(tgWtRecent(b)?"；当前自动显示最近活动的「"+tgWtRecent(b)+"」，可点上方切换":"，请选择；当前仅查看会话目录");
  if(st==="unidentified")return (gone?gone+"；":"")+(b&&b.reason==="indexing"?"正在识别…":"没有任务工作树归属证据，当前仅查看会话目录");
  return gone}
function tgWtHtml(){
  var b=tgWtb();if(!b||!(b.options||[]).length)return "";
  var man=tgWtInside(),label=man?tgWtName((b.options||[]).filter(function(o){return o.path===b.selected})[0]||b):tgWtAutoLabel(b);
  var st=tgWtStatus();
  var tag=man?"手选":(st==="ambiguous"?"待定":(st==="unidentified"?(b.reason==="indexing"?"识别中":"无证据"):(b.source==="scope"?"任务":tgWtMainTag(b))));
  if(tag===label)tag="";  /* 自动态主目录只写一次「自动」，右边不再重复 */
  var tip=st==="unidentified"&&b.reason==="indexing"?"正在识别这个会话属于哪个工作树，先按会话所在目录显示；只是换个视角，不会切分支"
    :st==="ambiguous"?"有 "+((b.candidates||[]).length)+" 棵树都可能属于这个任务，"+(tgWtRecent(b)?"现在自动显示最近活动的「"+tgWtRecent(b)+"」，":"")+"选一棵定下来；只是换个视角，不会切分支"
    :(st==="unidentified"?"没有找到能证明任务工作树归属的证据，先按下面对话所在的目录显示，可手选；只是换个视角，不会切分支"
    :!man&&tgWtOn()==="cmd"?"这个会话最近的命令都在 "+esc(b.selected)+" 里跑，所以看这里；点这里可换，只是换个视角，不会切分支"
    :!man&&tgWtOn()==="last"?"会话上次进的是 "+esc(b.selected)+"，还没合并，所以继续看这里；点这里可换，只是换个视角，不会切分支"
    :!man&&tgLast()?"这个会话上次的分支已经合并，下面是它改过的文件；点这里可换别的工作树，只是换个视角，不会切分支"
    :!man&&b.reason==="main"?"没找到会话在别的工作树干活的证据，暂按主树；点这里可手选，只是换个视角，不会切分支"
    :!man&&b.reason==="main-write"?"识别到会话在主树里改文件，所以看主树；点这里可换，只是换个视角，不会切分支"
    :"当前看的是 "+esc(b.selected||"")+(man?"（手选，不跟随会话）":"（跟随会话，自动判断）")+"，点这里换另一个工作树；只是换个视角，不会切分支");
  var h='<button type="button" class="tg-wt'+(man?" is-man":"")+(st!=="recognized"?" is-todo":"")+(!man&&(tgWtOn()||tgLast())?" is-on":"")+'" data-tgwt="1" aria-haspopup="listbox" aria-expanded="'+(TG.wto?true:false)+'" title="'+tip+'">'
    +'<span class="tg-wt-n">'+esc(label)+'</span>'+(tag?'<span class="tg-wt-t">'+tag+"</span>":"")+'</button>';
  if(!TG.wto)return h+(TG.wtErr?'<div class="tg-wterr">'+esc(TG.wtErr)+'</div>':"");
  var opt=tgWtOpts(b,man);
  var ph=(st!=="recognized"?"选中只换看哪棵树，不等于任务识别；不切分支、不改工作区":"只换看哪棵树，不切分支、不改工作区");
  return h+'<div class="tg-wtp" role="listbox" aria-label="选择工作树"><div class="tg-wtp-h">'+ph+'</div>'
    +'<button type="button" role="option" class="tg-wtsel'+(man?"":" is-cur")+'" aria-selected="'+(man?false:true)+'" data-tgwtsel="">跟随会话（自动）<span class="tg-wtsel-d">按会话最近改动判断</span></button>'
    +opt+'</div>'+(TG.wtErr?'<div class="tg-wterr">'+esc(TG.wtErr)+'</div>':"")}
function tgHead(){
  var o=tgOwn(),m=o&&!o.mine.length&&o.merged,last=tgLast();
  var d=tgData(),g=TG.g,root=d&&d.root||"",name=(g&&g.project)||bn(root)||"Git",u=d&&d.upstream,sub=[];
  var hint=tgWtHint();
  var h='<div class="tg-id'+(hint?" is-todo":"")+'"><b class="tg-repo" title="'+esc(root)+'">'+esc(name)+'</b>'+tgRef(d);
  if(!last&&u&&(u.ahead||u.behind))h+='<span class="tg-up" title="相对 '+esc(u.name)+'（本地记录，不联网）">'+(u.ahead?"↑"+u.ahead:"")+(u.ahead&&u.behind?" ":"")+(u.behind?"↓"+u.behind:"")+'</span>';
  if(d&&!tgNotRepo(d)&&d.state!=="error")h+=tgExpBtnHtml("explain","");
  h+='<button type="button" class="tg-btn tg-adv" data-tgact="adv" aria-expanded="'+!!TG.adv+'" title="历史、过滤、换工作树">'+(TG.adv?"收起":"更多")+'</button>';
  h+='<button type="button" class="tg-btn tg-ic'+(GV.busy||TG.hbusy?" is-busy":"")+'" data-tgact="refresh" title="重新读取" aria-label="重新读取">↻</button></div>';
  var wt=TG.adv||hint||tgWtInside()?tgWtHtml():"";if(wt)h+='<div class="tg-wtl">'+wt+'</div>';
  if(d&&d.detached&&tgWtOn()==="cmd"){sub.push("<span>临时目录，没挂分支</span>");if(d.shared&&d.shared.n<2)sub.push("<span>只有本会话在用</span>")}
  else if(d&&root&&!d.is_main_worktree&&bn(root)!==name)sub.push('<span title="'+esc(root)+'">工作树 '+esc(bn(root))+'</span>');
  if(d&&d.branch&&!d.head)sub.push("还没有提交");
  if(m)sub.push('<span title="'+m.commits+' 次提交合起来的增删行数">共改 <span class="tg-add">+'+(m.add||0)+'</span> <span class="tg-del">−'+(m.del||0)+'</span></span>',"<span>"+tgWhen(m.at)+(last?" 合进 "+esc(d.branch||"main"):" 提交")+"</span>");
  else if(o)sub.push('<span title="不同会话的未提交改动都在这个目录里">'+(d.shared&&d.shared.n||1)+' 个会话共用这个目录</span>');
  else if(g&&(g.add||g.del))sub.push('<span title="未提交改动的增删行数，新文件也算">未提交 <span class="tg-add">+'+(g.add||0)+'</span> <span class="tg-del">−'+(g.del||0)+'</span></span>');
  if(!o&&d&&d.shared&&d.shared.n>1)sub.push('<span title="改动按工作树汇总，不区分是哪个会话做的">'+d.shared.n+' 个会话共用</span>');
  return h+(sub.length?'<div class="tg-sub">'+sub.join("")+'</div>':"")+(hint?'<div class="tg-wt-hint'+(tgWtRecent(tgWtb())?" is-wrap":"")+'">'+esc(hint)+'</div>':"")}
function tgWhen(at){var t=new Date(at*1000),n=new Date(),p=function(x){return(x<10?"0":"")+x},hm=p(t.getHours())+":"+p(t.getMinutes());
  return t.toDateString()===n.toDateString()?hm:p(t.getMonth()+1)+"-"+p(t.getDate())+" "+hm}
function tgTabs(){return '<div class="tg-tabs" role="tablist"><button type="button" role="tab" data-tgtab="changes" class="'+(TG.tab==="changes"?"on":"")+'">改动</button><button type="button" role="tab" data-tgtab="hist" class="'+(TG.tab==="hist"?"on":"")+'">历史</button></div>'}
function tgFileRow(g,f,both){
  var p=f.path||"",st=f.status||"?",dir=dn(p),key=g+"|"+p;
  return '<button type="button" class="tg-row tg-file'+(TG.sel===key?" is-sel":"")+'" data-tgkey="'+esc(key)+'" title="'+esc(p)+'">'
    +'<span class="tg-st tg-st-'+(st==="?"?"q":esc(st))+'" title="'+(TG_ST[st]||"")+'">'+esc(st)+'</span><span class="tg-name">'+esc(bn(p))+'</span>'
    +'<span class="tg-path">'+(dir?'<bdi>'+esc(dir)+'</bdi>':"")+'</span>'+(both[p]?'<span class="tg-tag" title="这个文件在已暂存和未暂存里各有一份改动">两组</span>':"")+'</button>'}
function tgGroupHtml(G,both){
  var g=G[0],rest=g==="rest",all=rest?tgRest():tgRows(g).map(function(f){return{g:g,f:f}});if(!all.length)return "";
  var fs=all.filter(function(x){return tgMatch(x.f)}),fold=tgFolded(g),cap=tgCap(g);if(fs.length<=cap+5)cap=fs.length;  /* 只多出几条就不折了 */
  var h='<button type="button" class="tg-grp" data-tgfold="'+g+'" aria-expanded="'+(!fold)+'" title="'+G[3]+'"><span class="tg-car"></span><b>'+G[1]+'</b><span class="tg-base">'+G[2]+'</span><span class="tg-cnt">'+(fs.length===all.length?all.length:fs.length+" / "+all.length)+'</span></button>';
  if(fold)return h;
  fs.slice(0,cap).forEach(function(x){h+=tgFileRow(x.g,x.f,x.g==="merged"?{}:both)});
  if(fs.length>cap)h+='<button type="button" class="tg-more" data-tgmore="'+g+'">显示其余 '+(fs.length-cap)+' 个</button>';
  if(!fs.length)h+='<div class="tg-em tg-none">这组里没有匹配的文件</div>';
  return h}
function tgChanges(){
  var d=tgData();
  if(!d)return GV.err?tgErr(GV.err):'<div class="tg-em soft-wait">读取中…</div>';
  if(tgNotRepo(d))return '<div class="tg-em">'+(d.error_code==="not_git"?"这个会话的工作目录不在 Git 仓库里。":"找不到这个会话的工作目录（目录可能已删除）。")+'</div>';
  if(d.state==="error")return tgErr(d.error||"读不到 Git 状态");
  var o=tgOwn(),n=tgGroup("staged").length+tgGroup("unstaged").length+tgGroup("untracked").length,h=tgExpCardHtml(""),both={},st={};
  if(GV.err)h+=tgBan("刷新失败："+esc(GV.err)+"。下面是上次读到的列表，可能已过时。");
  else if(d.error)h+=tgBan(esc(d.error)+"。下面的列表可能不完整。");
  if(d.limit_hit)h+=tgBan("改动太多，只列出前 "+n+" 项。用过滤缩小范围。");
  if(!n&&!o)return h+'<div class="tg-em">'+(d.error||GV.err?"没有读到改动。":d.state==="ok"?"工作区干净，没有未提交的改动。":"暂时没读到改动，正在重新读取…")+'</div>';
  tgGroup("staged").forEach(function(f){st[f.path]=1});tgGroup("unstaged").forEach(function(f){if(st[f.path])both[f.path]=1});
  if((TG.adv||TG.q)&&n+tgGroup("merged").length>8)h+='<input type="search" class="tg-q" placeholder="过滤路径…" aria-label="过滤路径" autocomplete="off" spellcheck="false" value="'+esc(TG.q)+'">';
  if(o&&!o.mine.length&&!o.merged)h+='<div class="tg-em">本会话没有改动。</div>';
  TG_G.concat(o?[["merged","本会话上次改的",o.merged&&o.merged.branch?"已提交并合并":"已提交","本会话最近一批已经进了 main 的提交"],
    ["rest","主树未提交","大家共用，没认出是本会话改的","主树是大家共用的目录；脚本整批改的文件认不出是谁改的，也放在这里"]]:[]).forEach(function(G){h+=tgGroupHtml(G,both)});
  return h}
function tgPanelHtml(){return '<div class="tg-panel">'+tgHead()+(TG.adv?tgTabs():"")+'<div class="tg-b">'+(TG.tab==="hist"?tgHist():tgChanges())+'</div></div>'}
/* 右栏收成一行时的摘要：只用每轮数据里现成的 Git 摘要，不为它去查文件列表 */
function tgSum(){var g=TG.g;if(!g)return "";
  var s=g.stats||{},n=(g.changed!=null?g.changed:(s.modified||0)+(s.added||0)+(s.deleted||0))+(g.untracked!=null?g.untracked:s.untracked||0);
  var b=g.detached?"游离 @"+(g.head||"").slice(0,7):g.branch||"";
  return '<span class="tg-sumb" title="'+esc(b)+'">'+esc(b.replace(/^worktree-/,""))+'</span><span title="整个目录没提交的改动，几个会话共用一个目录时都算在内">'+(n?"· "+n+" 个文件":"· 没有改动")+'</span>'
    +(g.add?'<span class="tg-add">+'+g.add+'</span>':"")+(g.del?'<span class="tg-del">−'+g.del+'</span>':"")}
/* 右栏：不是 Git 仓库就不占位；还不知道是不是（刚切过来）先占着那一行，免得后面冒出来 */
function tgRailHtml(){var d=tgData();if(d?tgNotRepo(d):!TG.g&&!GV.err&&GV.gk!==undefined)return "";return tgPanelHtml()}
/* 手机 / 窄屏：全屏 Git 页（聊天 → 这里 → 文件或提交） */
function tgNavRender(){var s=$("shf");if(!s)return;
  swapHtml(s,'<div class="sh"><button type="button" class="sb" data-go="chat" aria-label="回聊天">‹</button><div class="tt">Git</div></div><div class="fl tg-fl">'+tgPanelHtml()+'</div>')}
"""
