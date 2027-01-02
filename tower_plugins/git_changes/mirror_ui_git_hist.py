"""Git 面板「历史」页签：当前 HEAD 可达的提交，一条一行（圆点 + 标题 + 小字），不画分支图。
点提交在中栏工作台看详情，右栏只留列表。分页 40 条，带 head 快照；HEAD 变了（409）从头再取一次。"""

HIST_JS = r"""
function tgDate(t){if(!t)return "";var d=new Date(t);if(isNaN(d))return "";function p(n){return(n<10?"0":"")+n}
  return d.getFullYear()+"-"+p(d.getMonth()+1)+"-"+p(d.getDate())+" "+p(d.getHours())+":"+p(d.getMinutes())}
function tgChip(r){var k=r.kind==="tag"?" tg-chip-tag":r.kind==="remote"?" tg-chip-rem":"";
  return '<span class="tg-chip'+k+'" title="'+esc(r.name)+'">'+esc(r.name)+'</span>'}
function tgRefs(sha){var cs=TG.hist&&TG.hist.commits||[];for(var i=0;i<cs.length;i++)if(cs[i].sha===sha)return(cs[i].refs||[]).filter(function(r){return r.kind!=="head"});return[]}
function tgCommitRow(c){
  var refs=c.refs||[],head=refs.some(function(r){return r.kind==="head"}),rest=refs.filter(function(r){return r.kind!=="head"}),merge=(c.parents||[]).length>1,key="c|"+c.sha;
  var chips=rest.slice(0,1).map(tgChip).join("")+(rest.length>1?'<span class="tg-chip tg-chip-n" title="'+esc(rest.slice(1).map(function(r){return r.name}).join(" · "))+'">+'+(rest.length-1)+'</span>':"");
  return '<button type="button" class="tg-row tg-commit'+(TG.sel===key?" is-sel":"")+(merge?" tg-mg":"")+(head?" tg-hd":"")+'" data-tgkey="'+esc(key)+'" title="'+esc(c.subject||"")+'">'
    +'<span class="tg-dot"></span><span class="tg-cm"><span class="tg-subj">'+esc(c.subject||"")+'</span>'
    +'<span class="tg-meta"><span>'+esc((c.sha||"").slice(0,7))+'</span><span class="tg-au">'+esc(c.author||"")+'</span><span>'+esc(tgDate(c.time).slice(5))+'</span>'+chips+'</span></span></button>'}
function tgHist(){
  var d=TG.hist,h="";
  if(!d)return TG.herr?tgErr(TG.herr,"hretry"):'<div class="tg-em soft-wait">读取中…</div>';
  if(d.error)return tgErr(d.error,"hretry");
  if(!d.commits||!d.commits.length)return '<div class="tg-em">这里还没有任何提交。</div>';
  if(TG.herr)h+=tgBan(esc(TG.herr));
  d.commits.forEach(function(c){h+=tgCommitRow(c)});
  if(d.more&&d.next_offset!=null)h+='<button type="button" class="tg-more" data-tgact="hmore">'+(TG.hbusy?"读取中…":"再读 40 条")+'</button>';
  return h}
function tgLoadHist(offset,again){
  var p0=P,q=++TGH,prev=offset?TG.hist:null,u=tgWT("/s/"+encodeURIComponent(P)+"/gitlog?limit=40&offset="+(offset||0));
  if(prev&&prev.head)u+="&head="+encodeURIComponent(prev.head);
  TG.hbusy=true;if(!offset)TG.herr="";
  fetch(u,{credentials:"same-origin"}).then(function(r){return r.json().then(function(d){return{code:r.status,d:d}})}).then(function(x){
    if(p0!==P||q!==TGH)return;TG.hbusy=false;var d=x.d;
    if(x.code===409){if(!again){TG.hist=null;tgLoadHist(0,true)}else TG.herr="历史刚刚变了，点右上角 ↻ 重新读取";tgPaint();return}
    if(prev&&prev.commits)d.commits=prev.commits.concat(d.commits||[]);
    TG.hist=d;TG.herr="";
    var w=TG.work;if(w&&w.kind==="commit")w.ctx.keys=d.commits.map(function(c){return "c|"+c.sha});
    tgPaint();
  }).catch(function(){if(p0!==P||q!==TGH)return;TG.hbusy=false;TG.herr="读不到提交历史（网络或看板服务不通）";tgPaint()});
  tgPaint()}
"""
