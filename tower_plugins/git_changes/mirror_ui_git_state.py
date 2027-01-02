"""Git 面板的状态与取数：改动快照 GV、面板 UI 状态 TG、/gitchanges 的取与重取。

规矩：底栏 Git 摘要（分支、HEAD、条目数、增删行数）一变就重取列表；失败不冒充干净；
迟到的响应按会话 P 和序号丢弃；列表刷新不关正在看的文件，只悄悄重读它，或标一句「已不在这组」。"""

STATE_JS = r"""
var GVCACHE={},GVCMAX=60;
var GV={sig:"",data:null,err:"",busy:false,gk:undefined,sn:0,dirty:false};
var TG={tab:"changes",adv:false,q:"",fold:{},more:{},sel:"",hist:null,herr:"",hbusy:false,work:null,g:null,ime:false,wtv:"",wto:false,wtErr:""};
var TGQ=0,TGW=0,TGH=0;  /* 列表 / 工作台 / 历史的请求序号：只增不减，切会话再切回也不会撞号 */
var TG_L={staged:"已暂存",unstaged:"未暂存",untracked:"未跟踪",merged:"上次改的"};
function gvPut(p,d,sig,gk){if(!p||!d||d.error)return;delete GVCACHE[p];GVCACHE[p]={data:d,sig:sig||"",gk:gk};
  var ks=Object.keys(GVCACHE);while(ks.length>GVCMAX)delete GVCACHE[ks.shift()]}
function gvDrop(p){if(p)delete GVCACHE[p]}
function tgVisible(){if(RAIL()){if(typeof railFolded==="function"&&railFolded())return false;
  if(typeof SEC!=="undefined"&&SEC&&SEC.collapsed&&SEC.collapsed.git)return false;return true}
  var v=view();return v==="files"||v==="diff"}
function tgReset(){var hit=P&&GVCACHE[P]||null;
  GV=hit?{sig:hit.sig,data:hit.data,err:"",busy:false,gk:hit.gk,sn:0,dirty:false}:{sig:"",data:null,err:"",busy:false,gk:undefined,sn:0,dirty:false};
  TG={tab:"changes",adv:false,q:"",fold:{},more:{},sel:"",hist:null,herr:"",hbusy:false,work:null,g:null,ime:false,wtv:"",wto:false,wtErr:""};TGQ++;TGW++;TGH++;if(typeof tgExpReset==="function")tgExpReset()}
function tgData(){return GV.data&&GV.data.r===P?GV.data:null}
function tgGroup(g){var d=tgData(),o=tgOwn();return g==="merged"?o&&o.merged&&o.merged.files||[]:d&&d[g]||[]}
/* 自动停在共用的主树时，服务端给 own：哪些未提交文件是本会话改的、上次合并了什么；没给就照原样全列 */
function tgOwn(){var d=tgData();return d&&d.own&&d.own.split?d.own:null}
function tgMine(p){var o=tgOwn();return !o||o.mine.indexOf(p)>=0}
function tgRows(g){return g==="merged"?tgGroup(g):tgGroup(g).filter(function(f){return tgMine(f.path)})}
function tgRest(){var a=[];if(tgOwn())["staged","unstaged","untracked"].forEach(function(g){tgGroup(g).forEach(function(f){if(!tgMine(f.path))a.push({g:g,f:f})})});return a}
function tgIsRest(key){var k=tgKey(key);return k.t!=="merged"&&!!TG_L[k.t]&&!tgMine(k.a)}
function tgMatch(f){var q=TG.q.trim().toLowerCase();return !q||(f.path||"").toLowerCase().indexOf(q)>=0}
/* 上/下一个走的集合：同一组（同一条基线）里、当前过滤后的文件，不跨组；共用文件自成一组 */
function tgKeys(g,key){if(key&&tgIsRest(key))return tgRest().filter(function(x){return tgMatch(x.f)}).map(function(x){return x.g+"|"+x.f.path});
  return tgRows(g).filter(tgMatch).map(function(f){return g+"|"+f.path})}
function tgKey(key){var i=key.indexOf("|"),t=key.slice(0,i),r=key.slice(i+1);if(t!=="cf")return{t:t,a:r};var j=r.indexOf("|");return{t:t,a:r.slice(0,j),b:r.slice(j+1)}}
function tgPaint(){if(TG.ime)return;rail();if(view()==="files")tgNavRender();if(view()==="diff"&&TG.work)tgWorkRender()}
/* 选中的工作树：服务端给的同一份块（自动 / 手选 / 分支 / 可选项），三处共用 */
function tgWtb(){return GV.data&&GV.data.worktree||null}
function tgManual(){return !!TG.wtv||!!(tgWtb()&&tgWtb().source==="pick")}
function tgQ(u,k,v){return u+(u.indexOf("?")<0?"?":"&")+k+"="+encodeURIComponent(v)}
/* 手选只在 URL 上带 wt（不写存储）；自动时一个参数都不带，服务端按会话自己判断 */
function tgWT(u){return TG.wtv?tgQ(u,"wt",TG.wtv):u}
function tgListUrl(){return tgWT("/s/"+encodeURIComponent(P)+"/gitchanges")}
/* 每轮 feed 都来：摘要变了就重取，没变且手里有数据就什么都不做；面板不可见时只记脏标记，展开再拉 */
/* 摘要键必须带上归属状态与候选身份集合：查看目录仍是 main、diff 也没变时，
   识别结果从未识别/索引中变成多候选（或反之）同样要重取，否则面板停在旧状态 */
function tgWtKey(w){return w?[w.status||"",w.reason||"",w.source||"",w.selected||"",w.last||"",(w.candidates||[]).slice().sort().join(",")].join("~"):""}
function tgWake(){if(tgVisible()&&(!tgData()||GV.dirty||GV.err))loadGit(true)}
function gchg(d){if(d&&d.tok==="part"&&!d.git)return;  /* 切会话首包为了快不带 Git：是「还不知道」，不是「没有」 */
  var g=d&&d.git||null,k=g?[g.head||"",g.text,g.add,g.del,g.wt||"",tgWtKey((d&&d.worktree)||g.worktree)].join("|"):"";TG.g=g;
  if(k===GV.gk){if(!tgData())loadGit();return}
  var had=GV.gk!==undefined&&!!tgData();GV.gk=k;if(!had&&P&&GVCACHE[P])GVCACHE[P].gk=k;
  if(!tgVisible()){GV.dirty=true;return}
  loadGit(had||!!GV.err)}
function loadGit(force,then){
  if(!P)return;
  if(!force&&!tgVisible()){GV.dirty=true;return}
  if(!force&&(tgData()||GV.busy||GV.err))return;
  var p0=P,q=++TGQ,wt0=TG.wtv;GV.busy=true;GV.dirty=false;
  fetch(tgListUrl(),{credentials:"same-origin"}).then(function(r){return r.json()}).then(function(d){
    if(p0!==P||q!==TGQ)return;
    GV.busy=false;GV.err="";d.r=P;GV.data=d;GV.sig=d.sig||"";
    if(!wt0&&!d.error&&d.state==="ok")gvPut(p0,d,GV.sig,GV.gk);
    tgAfterList();tgPaint();if(then)then();
    /* 服务端说这份快照偏旧、正在后台重读：稍后再要一次，最多连着两次 */
    if(d.state==="stale"&&!d.error&&GV.sn<2){GV.sn++;setTimeout(function(){if(p0===P&&tgVisible())loadGit(true)},1500)}else if(d.state==="ok")GV.sn=0;
  }).catch(function(){if(p0!==P||q!==TGQ)return;GV.busy=false;GV.err="读不到 Git 状态（网络或看板服务不通）";tgPaint()});
  if(force)tgPaint()}
/* 切工作树：只改「看哪个树」，不执行 checkout。POST 成功后旧树的列表 / 历史 / 工作台全部作废，
   置空 seq 让在飞的响应直接丢弃，然后立刻重取，不等下一轮 feed。 */
function tgSetWt(v){
  var p0=P,same=(v||"")===TG.wtv;
  fetch("/s/"+encodeURIComponent(P)+"/gitwt",{credentials:"same-origin",method:"POST",
    headers:{"content-type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify({wt:v||""})})
  .then(function(r){return r.json().then(function(d){return{code:r.status,d:d}})}).then(function(x){
    if(p0!==P)return;
    if(x.code!==200){TG.wtErr=(x.d&&x.d.error)||"切不了这个工作树";tgPaint();return}
    TG.wtv=v||"";TG.wtErr="";TG.wto=false;
    if(same){tgPaint();return}
    gvDrop(p0);
    GV={sig:"",data:null,err:"",busy:false,gk:undefined,sn:0,dirty:false};
    TG.hist=null;TG.herr="";TG.sel="";TG.work=null;TGQ++;TGH++;
    loadGit(true);if(TG.tab==="hist")tgLoadHist(0);
    tgPaint();
  }).catch(function(){if(p0!==P)return;TG.wtErr="切不了这个工作树（网络或看板服务不通）";tgPaint()})}
/* 列表换了新快照：正在看的工作区文件留着，按同组同过滤重算前后范围 */
function tgAfterList(){var w=TG.work;if(!w||w.kind!=="file")return;
  w.ctx.keys=tgKeys(w.group,w.key);w.gone=w.ctx.keys.indexOf(w.key)<0;
  if(!w.gone&&w.state==="ok"&&w.sig!==GV.sig)tgFetch(w,true)}
/* 入口（摘要胶囊；底栏 Git 行只显示、不再是入口）：宽屏切到右栏「改动」，窄屏开全屏 Git 页 */
function showFiles(){TG.tab="changes";
  if(RAIL()){RT="work";if(typeof SEC!=="undefined"&&SEC&&SEC.collapsed&&SEC.collapsed.git){SEC.collapsed.git=false;if(typeof secSave==="function")secSave()}rail();railUnfold()}  /* 右栏或改动区收着就先展开 */
  else{setView("files");tgNavRender()}
  loadGit(!!GV.err||!!GV.dirty)}
"""
