"""Git 工作台：在中栏（盖住聊天的 #shd）看一个文件的 diff 或一条提交的详情。只读，没有任何写操作。

打开时冻结「前后范围」ctx：工作区文件 = 同一组 + 当前过滤；提交 = 已加载的历史；提交内文件 = 该提交的文件。
上/下一个只在这个范围里走，到头就停，不跨组，也不回落到会话编辑记录。
工作区文件 409（列表快照过期）时：重取列表 → 用新 sig 再读一次 → 还不行就明说「刚刚又变了」，不循环。"""

WORK_JS = r"""
function tgCtx(key){var k=tgKey(key),w=TG.work;
  if(k.t==="c")return{label:"提交",keys:(TG.hist&&TG.hist.commits||[]).map(function(c){return "c|"+c.sha})};
  if(k.t==="cf"){var cw=w&&(w.kind==="commit"?w:w.back),fs=cw&&cw.detail&&cw.detail.files||[];return{label:"本提交文件",keys:fs.map(function(f){return "cf|"+k.a+"|"+f.path})}}
  return{label:tgIsRest(key)?"主树未提交":TG_L[k.t]||"",keys:tgKeys(k.t,key)}}
function tgOpen(key,ctx){
  var k=tgKey(key),old=TG.work,w={key:key,kind:k.t==="c"?"commit":k.t==="cf"?"cfile":"file",ctx:ctx||tgCtx(key),state:"loading",tries:0};
  if(w.kind==="commit")w.sha=k.a;
  else if(w.kind==="cfile"){w.sha=k.a;w.path=k.b;w.back=old&&old.kind==="commit"&&old.sha===k.a?old:old&&old.back||null}
  else{w.group=k.t;w.path=k.a;var fg=tgIsRest(key)?"rest":w.group,i=w.ctx.keys.indexOf(key);TG.fold[fg]=false;if(i>=tgCap(fg))TG.more[fg]=i+1}
  TG.sel=w.kind==="cfile"?"c|"+w.sha:key;TG.work=w;setView("diff");tgFetch(w);tgPaint();
  var r=RAIL()&&$("rail"),e=r&&r.querySelector(".tg-row.is-sel");if(e&&e.scrollIntoView)e.scrollIntoView({block:"nearest"})}
function tgUrl(w){var b="/s/"+encodeURIComponent(P);
  if(w.kind==="commit")return tgWT(b+"/gitlog/"+encodeURIComponent(w.sha));
  if(w.kind==="cfile")return tgWT(b+"/gitlog/"+encodeURIComponent(w.sha)+"/"+encodeURIComponent(w.path));
  var u=b+"/gitchanges/"+w.group+"/"+encodeURIComponent(w.path)+(GV.sig?"?sig="+encodeURIComponent(GV.sig):"");
  return TG.wtv?u+"&wt="+encodeURIComponent(TG.wtv):u}
/* quiet：列表刷新后悄悄重读正在看的文件，内容没变就不重画 */
function tgFetch(w,quiet){
  var p0=P,q=++TGW;if(!quiet)w.state="loading";w.sig=GV.sig;
  fetch(tgUrl(w),{credentials:"same-origin"}).then(function(r){return r.json().then(function(d){return{code:r.status,d:d}})}).then(function(x){
    if(p0!==P||q!==TGW||TG.work!==w)return;
    if(x.code===409&&w.kind==="file"){
      if(w.tries++<1){loadGit(true,function(){if(TG.work!==w)return;if(!w.gone){tgFetch(w,quiet);return}
        w.state="error";w.err="这个文件已经不在「"+w.ctx.label+"」里了（可能已暂存、提交或还原）";tgWorkRender()});return}
      w.state="changed";tgWorkRender();return}
    w.tries=0;
    if(x.code>=400||x.d.error){w.state="error";w.err=x.d.error||"读取失败";tgWorkRender();return}
    if(quiet&&w.state==="ok"&&JSON.stringify(w.detail.hunks)===JSON.stringify(x.d.hunks))return;
    w.state="ok";w.detail=x.d;tgWorkRender();
  }).catch(function(){if(p0!==P||q!==TGW||TG.work!==w)return;if(quiet)return;w.state="error";w.err="读取失败（网络或看板服务不通）";tgWorkRender()})}
function tgStep(n){var w=TG.work;if(!w)return;var i=w.ctx.keys.indexOf(w.key),k=i<0?null:w.ctx.keys[i+n];if(k)tgOpen(k,w.ctx)}
function tgBack(){var w=TG.work;if(!w)return;
  if(w.kind==="cfile"&&w.back){TG.work=w.back;tgWorkRender();return}
  TG.work=null;setView(RAIL()?"chat":"files");tgPaint()}
function tgStat(a,d){return '<span class="tg-stat"><span class="tg-add">+'+(a||0)+'</span> <span class="tg-del">−'+(d||0)+'</span></span>'}
function tgFnav(w){var i=w.ctx.keys.indexOf(w.key),n=w.ctx.keys.length,unit=w.kind==="commit"?"条":"个";
  return '<div class="fnav tg-fnav"><button type="button" data-tgact="prev"'+(i>0?"":" disabled")+'>‹ 上一'+unit+'</button>'
    +'<span class="tg-pos" title="上一个 / 下一个只在这个范围里走">'+(i<0?"已不在「"+esc(w.ctx.label)+"」里":esc(w.ctx.label)+" "+(i+1)+" / "+n)+'</span>'
    +'<button type="button" data-tgact="next"'+(i>=0&&i<n-1?"":" disabled")+'>下一'+unit+' ›</button></div>'}
function tgFileBody(w){
  if(w.state==="loading")return '<div class="hint soft-wait">读取中…</div>';
  if(w.state==="changed")return '<div class="tg-em">这个文件刚刚又变了。<button type="button" class="tg-btn" data-tgact="reload">再读一次</button></div>';
  if(w.state==="error")return '<div class="tg-em"><b class="tg-bad">'+esc(w.err)+'</b><button type="button" class="tg-btn" data-tgact="reload">重试</button></div>';
  var f=w.detail,h="";
  if(w.gone)h+=tgBan("这个文件已经不在「"+esc(w.ctx.label)+"」里了（可能已暂存、提交或还原）。下面是刚才读到的内容。");
  if(w.group==="untracked")h+='<div class="note">新文件，Git 还没记录，整份按新增显示。</div>';
  if(f.note)h+='<div class="note">'+esc(f.note)+'</div>';
  return h+diffBody({path:w.path,hunks:f.hunks||[],binary:f.binary,trunc:f.trunc,too_large:f.too_large},true)}
function tgCommitFile(sha,f){var p=f.path||"",dir=dn(p),st=f.status||"";
  return '<button type="button" class="tg-row tg-file" data-tgkey="'+esc("cf|"+sha+"|"+p)+'" title="'+esc(p)+'"><span class="tg-st tg-st-'+esc(st)+'" title="'+(TG_ST[st]||"")+'">'+esc(st)+'</span>'
    +'<span class="tg-name">'+esc(bn(p))+(f.old_path?' <span class="tg-dim">← '+esc(bn(f.old_path))+'</span>':"")+'</span><span class="tg-path">'+(dir?'<bdi>'+esc(dir)+'</bdi>':"")+'</span>'
    +(f.binary?'<span class="tg-stat tg-dim">二进制</span>':tgStat(f.add,f.del))+'</button>'}
function tgCommitBody(w){
  if(w.state==="loading")return '<div class="hint soft-wait">读取中…</div>';
  if(w.state==="error")return '<div class="tg-em"><b class="tg-bad">'+esc(w.err)+'</b><button type="button" class="tg-btn" data-tgact="reload">重试</button></div>';
  var d=w.detail,t=d.total||{},refs=tgRefs(d.sha),body=d.body||"";
  if(d.subject&&body.indexOf(d.subject)===0)body=body.slice(d.subject.length);body=body.replace(/^\s+|\s+$/g,"");
  var h='<div class="tg-cv"><h3>'+esc(d.subject||"")+'</h3><div class="tg-kv"><span>'+esc(d.author||"")+'</span><span>'+esc(tgDate(d.time))+'</span><code title="完整提交号，点一下全选">'+esc(d.sha||"")+'</code></div>';
  if(refs.length)h+='<div class="tg-refs">'+refs.map(tgChip).join("")+'</div>';
  if(d.base&&d.base.kind==="first-parent")h+=tgBan("合并提交：下面的文件是相对第一个父提交 "+esc((d.base.sha||"").slice(0,7))+" 的差异。");
  else if(d.base&&d.base.kind==="root")h+='<div class="note">这是第一条提交，文件按全部新增显示。</div>';
  if(body)h+='<pre class="tg-msg">'+esc(body)+'</pre>';
  h+='<div class="tg-sum">'+(t.files!=null?t.files:(d.files||[]).length)+' 个文件 '+tgStat(t.add,t.del)+(d.trunc?' · 内容太多，可能没列全':"")+'</div><div class="tg-flist">';
  (d.files||[]).forEach(function(f){h+=tgCommitFile(d.sha,f)});
  return h+'</div></div>'}
function tgWorkRender(){
  var s=$("shd"),w=TG.work;if(!s||!w)return;
  var dv=s.querySelector(".dv"),top=dv&&s.dataset.k===w.key?dv.scrollTop:0,ok=w.state==="ok",tt,sub,file=w.kind!=="commit";
  if(file){tt=esc(bn(w.path));sub=(w.kind==="cfile"?"提交 "+esc(w.sha.slice(0,7)):TG_L[w.group])+(dn(w.path)?" · "+esc(dn(w.path)):"")+(ok?" · "+tgStat(w.detail.add,w.detail.del):"")}
  else{tt="提交 "+esc(w.sha.slice(0,7));sub=ok?esc(w.detail.author||"")+" · "+esc(tgDate(w.detail.time)):"读取中…"}
  s.className="sht diff tg-work"+(DV.wrap?"":" nowrap");s.dataset.k=w.key;
  s.innerHTML='<div class="sh"><button type="button" class="sb" data-tgact="back" aria-label="返回" title="返回（Esc）">‹</button><div class="tt">'+tt+'<small>'+sub+'</small></div>'+(file?wrapSeg():tgExpBtnHtml("explain-commit",w.sha))+'</div><div class="dv">'+(file?"":tgExpCardHtml(w.sha))+(file?tgFileBody(w):tgCommitBody(w))+'</div>'+tgFnav(w);
  if(top)s.querySelector(".dv").scrollTop=top}
function tgAct(a){
  if(a==="refresh"){loadGit(true);if(TG.hist||TG.tab==="hist")tgLoadHist(0)}
  else if(a==="adv"){TG.adv=!TG.adv;if(!TG.adv){TG.tab="changes";TG.wto=false;TG.q="";TG.more={}}tgPaint()}
  else if(a==="hretry")tgLoadHist(0);
  else if(a==="hmore"){if(TG.hist&&!TG.hbusy)tgLoadHist(TG.hist.next_offset)}
  else if(a==="back")tgBack();
  else if(a==="prev"||a==="next")tgStep(a==="next"?1:-1);
  else if(a==="reload"&&TG.work){TG.work.tries=0;tgFetch(TG.work)}
  else if(a==="explain"){tgExpFetch("",false)}
  else if(a==="explain-re"){tgExpFetch("",true)}
  else if(a==="explain-commit"&&TG.work&&TG.work.sha){tgExpFetch(TG.work.sha,false)}
  else if(a==="explain-commit-re"&&TG.work&&TG.work.sha){tgExpFetch(TG.work.sha,true)}
  else if(a==="explain-close"){TG_EXP.open=false;tgExpRepaint(TG_EXP.sha)}}
/* 右栏每次重画都会换掉里面的节点，所以委托到 document，只绑一次 */
/* 宽屏右栏和手机全屏页各一份面板，DOM 里两份都在：只找当前可见那份，否则焦点落到看不见的副本 */
function tgFocusBack(){var e=tgVisRoot().querySelector("[data-tgwt]");if(e&&e.focus)e.focus()}
function tgVisRoot(){
  var cur=document.activeElement&&document.activeElement.closest&&document.activeElement.closest(".tg-panel");if(cur)return cur.parentNode;
  var all=document.querySelectorAll(".tg-panel"),best=null;
  for(var i=0;i<all.length;i++){var r=all[i].getBoundingClientRect();
    if(r.width>0&&r.height>0)best=all[i].parentNode}
  return best||document}
document.addEventListener("click",function(ev){
  var t=ev.target.closest&&ev.target.closest("[data-tgtab],[data-tgkey],[data-tgfold],[data-tgmore],[data-tgact],[data-tgwt],[data-tgwtsel]");
  if(TG.wto&&!(t&&t.dataset&&(t.dataset.tgwt||t.dataset.tgwtsel!==undefined))
     &&!(ev.target.closest&&ev.target.closest(".tg-wtp"))){TG.wto=false;tgPaint();tgFocusBack();if(!t)return}
  if(!t||!t.closest(".tg-panel,.tg-work"))return;var d=t.dataset;
  if(d.tgwt){TG.wto=!TG.wto;tgPaint();return}
  if(d.tgwtsel!==undefined){tgSetWt(d.tgwtsel);return}
  if(d.tgtab){TG.tab=d.tgtab;if(d.tgtab==="hist"&&!TG.hist&&!TG.hbusy)tgLoadHist(0);else tgPaint()}
  else if(d.tgkey)tgOpen(d.tgkey);
  else if(d.tgfold){TG.fold[d.tgfold]=!tgFolded(d.tgfold);tgPaint()}
  else if(d.tgmore){TG.more[d.tgmore]=tgCap(d.tgmore)+300;tgPaint()}
  else tgAct(d.tgact)});
document.addEventListener("input",function(ev){var t=ev.target;if(!t.classList||!t.classList.contains("tg-q")||ev.isComposing)return;TG.q=t.value;TG.more={};tgPaint()});
document.addEventListener("compositionstart",function(ev){if(ev.target.classList&&ev.target.classList.contains("tg-q"))TG.ime=true});
document.addEventListener("compositionend",function(ev){if(!TG.ime)return;TG.ime=false;TG.q=ev.target.value;TG.more={};tgPaint()});
/* 键盘只在工作台开着、焦点不在输入框时生效：Esc 返回，j / k 下一个 / 上一个 */
document.addEventListener("keydown",function(ev){
  if(TG.wto&&ev.key==="Escape"){TG.wto=false;tgPaint();tgFocusBack();ev.preventDefault();return}
  if(!TG.work||view()!=="diff"||ev.isComposing)return;
  var step=window.towerKeys?window.towerKeys.action(ev):ev.metaKey||ev.ctrlKey||ev.altKey?null:({j:'diffNext',k:'diffPrev'})[ev.key];
  var t=ev.target;if(t&&t.matches&&t.matches("input,textarea,select,[contenteditable]"))return;
  if(ev.key==="Escape"&&!ev.metaKey&&!ev.ctrlKey&&!ev.altKey)tgBack();else if(step==='diffNext')tgStep(1);else if(step==='diffPrev')tgStep(-1);else return;
  ev.preventDefault()});
"""
