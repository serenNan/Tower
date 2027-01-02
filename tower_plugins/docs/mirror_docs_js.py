"""mirror_docs_js.py — 讲解页目录（/docs）的前端脚本：第一层列表、历史、资料柜、阅读视图（同源 iframe 嵌 /f/...?embed=1）、
自动目录、pushState 深链（/docs/r?pane=<id> 或 ?doc=<栏目/相对路径>，?from=<页面> 决定返回去哪）。数据是页面里的 <script id=dd> JSON。
刷新：只在回到页面（visibilitychange / pageshow）时重取 /docs/m 换左侧列表，右侧阅读区不动（iframe 不会被重载）。"""
from tower_plugins.docs.mirror_docs_find import API as FIND
from tower_plugins.docs.mirror_docs_pure import PURE
from tower_plugins.docs.mirror_docs_toc import JS as TOC

JS = "<script>(function(){" + TOC + FIND + r"""
var D=JSON.parse(document.getElementById("dd").textContent),Q=new URLSearchParams(location.search),FROM=Q.get("from")||"",off=D.now-Date.now()/1000,T={items:[],act:0,fr:null},
st={v:"list",sid:Q.get("pane")||"",key:Q.get("doc")||"",i:0,c:"",q:"",lq:"",dyAll:false,arm:"",sheet:""},armT=0,enc=encodeURIComponent,LAP='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 5h14v10H5zM2.5 19h19"/></svg>';
var FOLDER='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7V5h6l2 2h10v12H3z"/></svg>',CO='<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7V5h6l2 2h10v12H3z"/><circle cx="12" cy="11.5" r="1.8"/><path d="M8.5 17c.4-2 1.8-3 3.5-3s3.1 1 3.5 3"/></svg>';
function $(i){return document.getElementById(i)}
function E(s){return String(s==null?"":s).replace(/[&<>"]/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]})}
function wide(){return matchMedia("(min-width:900px)").matches}
""" + PURE + r"""function ago(t){var m=Math.max(0,(Date.now()/1000+off-t)/60);return m<1?"刚刚":m<60?Math.floor(m)+" 分钟前":m<1440?Math.floor(m/60)+" 小时前":Math.floor(m/1440)+" 天前"}
var KC={"修改方案":"x","确认稿":"x","方案":"a","问卷":"q","提问清单":"q","复盘":"f","总结":"f","摸底":"p","原理":"p"};
function tag(d){return d.kind?'<span class="tg '+(KC[d.kind]||"")+'">'+E(d.kind)+"</span>":""}
function source(d){return d.source?'<small class="tm">'+E(d.source)+"</small>":""}
function lines(){return D.live}
function sess(id){return lines().find(function(s){return s.id===id})}
function pools(){var o=(D.pinned||[]).slice();lines().forEach(function(s){o=o.concat(s.docs)});o=o.concat(D.today||[],(D.days||[]).reduce(function(a,g){return a.concat(g.docs)},[]),D.hist.closed,D.hist.plain,D.arch,D.cab.reduce(function(a,c){return a.concat(c.files)},[]));return D.direct?o.concat([D.direct]):o}
function findDoc(k){return pools().find(function(d){return d.key===k})}
function ctx(){if(st.sid){var s=sess(st.sid);if(s)return{name:s.name,s:s,docs:s.docs}}
if(st.key){var d=findDoc(st.key);if(d)return{name:(d.num?"#"+d.num+" ":"")+d.title,s:null,docs:[d]}}return null}
function row(s){var d=s.docs[0];return'<div class="row'+(st.sid===s.id?" sel":"")+'" data-a="s" data-sid="'+E(s.id)+'"><i class="sd k-'+s.kind+'"></i><div><div class="l1"><b>'+E(s.name)+"</b>"+(s.co?"<small>"+E(s.co)+"</small>":"")+'</div><div class="l2">'+tag(d)+'<span class="tt">'+E(d.title)+
source(d)+'</span></div></div><span class="cnt">'+s.docs.length+" 份</span></div>"}
function lastKey(){try{return localStorage.getItem("tn-docs-last")||""}catch(e){return""}}
function saveLast(k){if(k&&(k.indexOf("pinned/")===0||k.indexOf("daily/")===0))try{localStorage.setItem("tn-docs-last",k)}catch(e){}}
function pinLi(d){var sel=st.key===d.key?" sel":"",arm=st.arm===d.id;return'<li class="'+sel+'" data-a="d" data-key="'+E(d.key)+'"><span class="tt">'+E(d.title)+"</span>"+(d.exists?'<span class="tm">'+ago(d.mt)+"</span>":'<span class="miss">不存在</span>')+'<button type="button" class="unpin'+(arm?" arm":"")+'" data-a="unpin" data-id="'+E(d.id)+'" title="从讲解页移除">'+(arm?"确认移除":"取消")+"</button></li>"}
function dyLi(d){return'<li class="'+(st.key===d.key?"sel":"")+'" data-a="d" data-key="'+E(d.key)+'"><span class="tt">'+E(d.title)+'</span><span class="tm">'+ago(d.mt)+"</span></li>"}
function listBody(){var q=(st.lq||"").trim().toLowerCase(),ps=(D.pinned||[]).filter(function(d){return!q||d.title.toLowerCase().indexOf(q)>=0}),dy=D.cab.find(function(c){return c.col==="daily"}),dfs=dy&&dy.files?dy.files:[],mdy=q?dfs.filter(function(d){return d.title.toLowerCase().indexOf(q)>=0}):st.dyAll?dfs:dfs.slice(0,1),td=(D.today||[]).filter(function(d){return!q||d.title.toLowerCase().indexOf(q)>=0}),h="";
if(q&&!ps.length&&!td.length&&!mdy.length)return'<div class="none">没有匹配的</div>';
if(!q||ps.length){h+='<div class="sec">指定文件<span>'+ps.length+" 份</span></div>";
h+=ps.length?'<ul class="hl pinl">'+ps.map(pinLi).join("")+"</ul>":'<div class="pin-empty">还没指定文件，对总管或会话说「把某文件放到讲解页」即可添加。</div>'}
if(!q||td.length){h+='<div class="sec">今天<span>'+td.length+" 份</span></div>";
h+=td.length?'<ul class="hl pinl">'+td.map(li).join("")+"</ul>":'<div class="nonew">今天还没有新的讲解页</div>'}
if(dy&&(!q||mdy.length)){var tog=!q&&dfs.length>1?'<button type="button" class="dytog" data-a="dytog">'+(st.dyAll?"只看最新":"展开全部 "+dfs.length+" 份")+"</button>":"<span>"+(dy.bad?"读不到":mdy.length+" 份")+"</span>";
h+='<div class="sec">日报'+tog+"</div>";
h+=mdy.length?'<ul class="hl pinl">'+mdy.map(dyLi).join("")+"</ul>":'<div class="pin-empty">'+(dy.bad?"Mac 上还没允许读日报目录":"暂无日报")+"</div>"}
if(!q)h+='<button type="button" class="dyarch" data-a="days">往期 ›</button>';
return h}
function list(){return'<input class="q" id="lq" type="search" placeholder="筛选指定文件、今天或日报" value="'+E(st.lq)+'"><div id="lb">'+listBody()+"</div>"}
function li(d){return'<li data-a="d" data-key="'+E(d.key)+'">'+tag(d)+'<span class="tt">'+E((d.num?"#"+d.num+" ":"")+d.title)+source(d)+'</span><span class="tm">'+ago(d.mt)+"</span></li>"}
function grp(n,ds){var q=st.q.toLowerCase();ds=ds.filter(function(d){return!q||d.title.toLowerCase().indexOf(q)>=0});return ds.length?'<div class="hg">'+n+" · "+ds.length+'</div><ul class="hl">'+ds.map(li).join("")+"</ul>":""}
function hg(){if(st.v==="days")return dg()||'<div class="none">'+(st.q?"没有匹配的":"还没有往期讲解页")+"</div>";if(st.v==="done")return grp("已完成的讲解页",D.done)||'<div class="none">没有匹配的</div>';if(st.v==="arch")return grp("已完成的方案",D.arch)||'<div class="none">没有匹配的</div>';return grp("已关闭的线",D.hist.closed)+grp("没编号的页",D.hist.plain)||'<div class="none">没有匹配的</div>'}
function dayName(k){var y=String(new Date((Date.now()/1000+off)*1000).getFullYear());return k.indexOf(y+"-")===0?k.slice(5):k}
function dg(){var q=st.q.toLowerCase();return(D.days||[]).map(function(g){var ds=g.docs.filter(function(d){return!q||d.title.toLowerCase().indexOf(q)>=0});return ds.length?'<div class="hg">'+E(dayName(g.day))+" · "+ds.length+' 份</div><ul class="hl">'+ds.map(li).join("")+"</ul>":""}).join("")}
function head(t){return'<div class="hh"><button type="button" class="bk" data-a="list"><i>‹</i></button>'+t+"</div>"}
function hist(){return head("历史")+'<input class="q" id="q" type="search" placeholder="搜索历史讲解页" value="'+E(st.q)+'"><div id="hg">'+hg()+"</div>"}
function days(){return head("往期")+'<input class="q" id="q" type="search" placeholder="搜索往期讲解页" value="'+E(st.q)+'"><div id="hg">'+hg()+"</div>"}
function cab(){var c=D.cab.find(function(x){return x.col===st.c})||D.cab[0];return head(E(c.name))+(c.files.length?'<ul class="hl" style="margin-top:12px">'+c.files.map(li).join("")+"</ul>":'<div class="none">'+(c.bad?"Mac 上还没允许读这个文件夹":"这里还没有文件")+"</div>")}
function donev(){return head("已完成")+'<input class="q" id="q" type="search" placeholder="搜索已完成的讲解页" value="'+E(st.q)+'"><div id="hg">'+hg()+"</div>"}
function arch(){return head("归档")+'<input class="q" id="q" type="search" placeholder="搜索归档" value="'+E(st.q)+'"><div id="hg">'+hg()+"</div>"}
function left(){return st.v==="hist"?hist():st.v==="arch"?arch():st.v==="days"?days():st.v==="done"?donev():st.v==="cab"?cab():list()}
function macbtn(body,title,icon){return'<button type="button" class="ibtn macbtn" title="'+E(title)+'" aria-label="'+E(title)+'" data-body="'+E(JSON.stringify(body))+'">'+icon+"</button>"}
function macb(d,s){if(d.pinned&&!d.exists)return"";var op=d.pinned?{open:d.key}:{doc:d.key};return macbtn(op,"在 Mac 上打开这份讲解页",LAP)+macbtn({reveal:d.key},"在 Finder 里打开这份讲解页所在文件夹并选中它",FOLDER)+(s&&s.co&&s.folder?macbtn({folder:s.co},"打开 "+s.co+" 资料夹（公司资料，不是本讲解页所在文件夹）",CO):"")}
function chat(s){return s?'<a href="/s/'+enc(s.id)+'">看对话</a>':""}
function reader(c){var d=c.docs[st.i]||c.docs[0],n=c.docs.length,s=c.s||lines().find(function(s){return s.docs.some(function(x){return x.key===d.key})}),pk=s&&s.pick,go=pk?'<a class="decide'+(s.tier===0?" hot":"")+'" href="/s/'+enc(s.id)+'?focus=1">去拍板</a>':"";
var ft=fullTitle(d),tb='<button type="button" class="tocb ibtn" data-a="toc" hidden aria-label="目录" style="width:auto;padding:0 10px;font-size:13px;font-weight:600;color:var(--fg)">目录</button><button type="button" class="fndb ibtn" data-a="find" aria-label="页内查找">查找</button>';
return'<div class="rcol"><div class="rbar"><button type="button" class="bk" data-a="back"><i>‹</i></button><b class="rt" title="'+E(ft)+'">'+E(ft)+"</b>"+tb+(n>1?'<button type="button" class="pos" data-a="sheet">第 '+(st.i+1)+"/"+n+" 份 ▾</button>":"")+macb(d,s)+"</div>"+
'<div class="ih"><div><b title="'+E(ft)+'">'+E(ft)+"</b><small>"+(s&&s.co?E(s.co)+" · ":"")+stamp(d.mt)+"</small></div>"+tb+chat(s)+go+macb(d,s)+"</div>"+
(n>1?'<div class="tabs">'+c.docs.map(function(x,j){return'<button type="button" class="tab'+(j===st.i?" on":"")+'" data-a="tab" data-i="'+j+'">'+tag(x)+"<span>"+E(x.title)+source(x)+"</span></button>"}).join("")+"</div>":"")+
'<div class="meta">'+tag(d)+'<small><span class="st">'+stamp(d.mt)+" · </span>"+ago(d.mt)+"</small>"+source(d)+(d.rep?'<span class="rep">替代了 <b>'+E(d.rep)+"</b></span>":"")+'</div><div class="nv" id="nv" hidden></div><div class="fnd-bar" id="fnd" hidden><input id="fndq" type="search" placeholder="在本页查找" autocomplete="off"><span class="fc" id="fndc"></span><button type="button" data-a="fprev" aria-label="上一处">↑</button><button type="button" data-a="fnext" aria-label="下一处">↓</button><button type="button" data-a="fclose" aria-label="关闭查找">✕</button></div><iframe class="fr" src="'+E(d.url)+'?embed=1" title="'+E(d.title)+'"></iframe><div id="dc-top"></div>'+
'<div class="anbar" id="anbar" hidden></div><div class="abar">'+(n>1?'<button type="button" data-a="step" data-d="-1"'+(st.i<=0?" disabled":"")+'>‹ 上一份</button><button type="button" data-a="step" data-d="1"'+(st.i>=n-1?" disabled":"")+'>下一份 ›</button>':"")+'<span class="sp"></span>'+chat(s)+go+'</div></div><div class="toc" id="toc"></div>'}
function sheet(c){if(!st.sheet||!c)return"";var h;if(st.sheet==="toc")h="<h4>目录</h4><ul>"+T.items.map(function(x,j){return'<li class="'+(j===T.act?"cur":"")+'" data-a="goto" data-j="'+j+'" style="padding-left:'+(16+(x.l-1)*14)+'px"><b>'+E(x.t)+"</b></li>"}).join("")+"</ul>";
else h="<h4>这条线的讲解页</h4><ul>"+c.docs.map(function(x,j){return'<li class="'+(j===st.i?"cur":"")+'" data-a="tab" data-i="'+j+'">'+tag(x)+"<b>"+E(x.title)+source(x)+'</b><span class="tm">'+ago(x.mt)+"</span></li>"}).join("")+"</ul>";
return'<div class="scrim" data-a="sheet0"></div><div class="sheet">'+h+"</div>"}
function url(){return st.v==="read"?"/docs/r?"+(st.sid?"pane="+enc(st.sid):"doc="+enc(st.key))+(FROM?"&from="+enc(FROM):""):"/docs"}
function renderL(){var l=$("lf");if(l)l.innerHTML=left()}
function bars(oc,nc,of,nf){while(oc.firstChild&&oc.firstChild!==of)oc.removeChild(oc.firstChild);while(nc.firstChild&&nc.firstChild!==nf)oc.insertBefore(nc.firstChild,of);
var ab=oc.querySelector(".abar"),nb=nc.querySelector(".abar");if(ab&&nb)ab.replaceWith(nb)}
function barsOnly(c){var r=$("rd"),fd=T.fr&&T.fr.contentDocument;if(fd)TnFind.clear(fd);  // 栏重建后查找条是关着的，iframe 里的高亮一并清掉
var tmp=document.createElement("div");tmp.innerHTML=reader(c);var oc=r&&r.querySelector(".rcol"),nc=tmp.querySelector(".rcol"),of=oc&&oc.querySelector("iframe"),nf=nc&&nc.querySelector("iframe");if(of&&nf)bars(oc,nc,of,nf)}
function nvShow(){var n=$("nv");if(!n)return;var c=ctx(),d=st.nv&&c&&c.docs.find(function(x){return x.key===st.nv}),cur=c&&(c.docs[st.i]||c.docs[0]);
if(!d||(cur&&cur.key===d.key)){st.nv="";n.hidden=true;return}n.hidden=false;n.innerHTML="有新版：<b>"+E(d.title)+'</b><button type="button" data-a="nvgo">查看</button>'}
function swapR(r,c){var tmp=document.createElement("div");tmp.innerHTML=reader(c);var oc=r.querySelector(".rcol"),nc=tmp.querySelector(".rcol"),of=oc&&oc.querySelector("iframe"),nf=nc&&nc.querySelector("iframe");
if(!of||!nf)return false;var pend=oc.querySelector("iframe.ld");if(pend)pend.remove();  // 点得快：上一个还没加载完的新 iframe 作废
bars(oc,nc,of,nf);  // iframe 前面的栏（标题、标签、说明）和底栏直接换成新的
nf.className="fr ld";of.after(nf);oc.classList.add("ld");  // 新 iframe 先藏着加载，load 之后再换掉旧的，中间一直看得到旧内容（带顶部加载条）
var dd=c.docs[st.i]||c.docs[0];nf.addEventListener("load",function(){if(!nf.parentNode)return;of.remove();nf.className="fr";if(window.tnSoft)window.tnSoft(nf,.25);oc.classList.remove("ld");T.fr=nf;T.items=[];initToc(nf);
if(window.Annot)Annot.attach({fr:nf,key:dd.key,pane:c.s&&c.s.id,sess:c.name,cli:D.annot_cli,aw:c.s&&c.s.aw})});
document.body.classList.toggle("reading",st.v==="read"&&!!c);$("sh").innerHTML=sheet(c);nvShow();return true}
function renderR(){var c=ctx(),r=$("rd");if(c&&(st.v==="read"||wide())&&swapR(r,c))return;
T={items:[],act:0,fr:null};document.body.classList.toggle("reading",st.v==="read"&&!!c);
r.innerHTML=c&&(st.v==="read"||wide())?reader(c):wide()?'<div class="none">选一份讲解页</div>':"";var f=r.querySelector("iframe");if(f){T.fr=f;var dd=c.docs[st.i]||c.docs[0],rc=r.querySelector(".rcol");if(rc)rc.classList.add("ld");f.addEventListener("load",function(){if(rc)rc.classList.remove("ld");initToc(f);if(window.Annot)Annot.attach({fr:f,key:dd.key,pane:c.s&&c.s.id,sess:c.name,cli:D.annot_cli,aw:c.s&&c.s.aw})})}$("sh").innerHTML=sheet(c);nvShow()}
function render(){if(wide()&&!ctx()&&st.v==="list"){var lk=lastKey(),ps=D.pinned||[],dy=D.cab.find(function(c){return c.col==="daily"});if(lk&&findDoc(lk))st.key=lk;else if(ps.length)st.key=ps[0].key;else if(dy&&dy.files&&dy.files.length)st.key=dy.files[0].key;else if(D.live.length)st.sid=D.live[0].id}$("app").innerHTML='<div class="wrap"><div class="list" id="lf"></div><section class="rd" id="rd"></section></div><div id="sh"></div>';renderL();renderR()}
function tocOpen(){try{return localStorage.getItem("tn-toc")==="1"}catch(e){return false}}  // 目录列默认折叠，用户展开过就记住
function tocBtn(){var t=$("toc"),b=$("tcx");if(!t||!b)return;var o=!t.classList.contains("cl");b.title=o?"收起目录（⌘⇧T）":"展开目录（⌘⇧T）";b.setAttribute("aria-expanded",o?"true":"false")}
function tocTog(){var t=$("toc");if(!t||!t.classList.contains("on"))return;var o=t.classList.toggle("cl")===false;try{localStorage.setItem("tn-toc",o?"1":"0")}catch(e){}tocBtn();if(o)mark(true)}
window.tnToc=tocTog;
function tocHtml(it){var tr=tocTree(it),a=function(j,c){return'<a href="#" class="'+c+'" data-a="goto" data-j="'+j+'">'+E(it[j].t)+"</a>"};  // 只列一级节，带子节的前面有 ▸，点开才看二级
return(tr.root>=0?a(tr.root,"tcr"):"")+tr.groups.map(function(g){return'<div class="tcg">'+(g.k.length?'<button type="button" class="tcw" data-a="tcw" aria-label="展开子节" aria-expanded="false">▸</button>':"")+a(g.j,"tcp")+(g.k.length?'<div class="tcc">'+g.k.map(function(j){return a(j,"tcs")}).join("")+"</div>":"")+"</div>"}).join("")}
function initToc(f){try{var w=f.contentWindow,doc=f.contentDocument;doc.addEventListener("keydown",fndKey,true);var els=[].slice.call(doc.querySelectorAll("h1,h2,h3")),
it=mkToc(els.map(function(e){return{l:+e.tagName[1],t:e.textContent,id:e.id}}));it.forEach(function(x){if(!els[x.i].id)els[x.i].id=x.id});T.items=it;T.els=it.map(function(x){return els[x.i]});
var t=$("toc");if(t){t.className="toc"+(it.length?" on":"")+(tocOpen()?"":" cl");t.innerHTML='<button type="button" class="tcx" id="tcx" data-a="tocx"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 6h16M4 12h16M4 18h10"/></svg><b>目录</b><i>‹</i></button><div class="tcl" id="tcl">'+tocHtml(it)+"</div>";tocBtn()}
document.querySelectorAll(".tocb").forEach(function(b){b.hidden=!it.length});var tick=0;w.addEventListener("scroll",function(){if(tick)return;tick=requestAnimationFrame(function(){tick=0;mark()})});mark()}catch(e){}}
function mark(force){if(!T.els||!T.els.length)return;var a=activeAt(T.els.map(function(e){return e.getBoundingClientRect().top}),90);if(a===T.act&&T.marked&&!force)return;T.act=a;T.marked=1;
document.querySelectorAll("#toc a").forEach(function(x){var on=+x.dataset.j===a;x.classList.toggle("on",on);if(!on)return;var g=x.closest(".tcg");if(g){g.classList.add("open");var w=g.querySelector(".tcw");if(w)w.setAttribute("aria-expanded","true")}  // 读到哪一节，它所在的一级节自动展开
var p=$("tcl");if(p&&p.offsetHeight){var pr=p.getBoundingClientRect(),xr=x.getBoundingClientRect();if(xr.top<pr.top||xr.bottom>pr.bottom)p.scrollTop+=xr.top-pr.top-40}})}
function jump(j){var e=T.els&&T.els[j],w=T.fr&&T.fr.contentWindow;if(e&&w){openAncestors(e);w.scrollTo({top:e.getBoundingClientRect().top+w.scrollY-8,behavior:"smooth"})}}
function fndRun(){var q=$("fndq"),c=$("fndc"),d=T.fr&&T.fr.contentDocument;if(!q||!d)return;var n=TnFind.run(d,q.value);c.textContent=q.value?(n?"1/"+n:"无结果"):""}
function fndStep(k){var d=T.fr&&T.fr.contentDocument,c=$("fndc");if(!d)return;var i=TnFind.step(d,k),n=d.querySelectorAll("mark.fnd").length;if(c&&n)c.textContent=i+"/"+n}
function fndOpen(o){var b=$("fnd");if(!b)return;b.hidden=!o;if(o){$("fndq").focus();$("fndq").select()}else{var d=T.fr&&T.fr.contentDocument;if(d)TnFind.clear(d);$("fndq").value="";$("fndc").textContent=""}}
function nav(push){if($("rd")&&$("lf")){renderL();renderR()}else render();if(push)history.pushState(null,"",url())}
function leave(){if(FROM&&st.v==="read"){var a=document.referrer;if(history.length>1&&a&&a.indexOf(FROM.split("?")[0])>=0)history.back();else location.href=FROM;return}st.v="list";nav(true)}
function renderLB(){var b=$("lb");if(b)b.innerHTML=listBody();else renderL()}
function unpin(id){if(st.arm!==id){st.arm=id;clearTimeout(armT);armT=setTimeout(function(){if(st.arm===id){st.arm="";renderLB()}},3000);renderLB();return}
st.arm="";clearTimeout(armT);fetch("/docs/pins",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":document.body.dataset.csrf||""},body:JSON.stringify({action:"remove",id:id})}).then(function(r){return r.json()}).then(function(res){if(!res||!res.ok)return;D.pinned=res.pinned||[];if(st.key==="pinned/"+id){st.key="";if(st.v==="read")st.v="list"}renderL();renderR()}).catch(function(){})}
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest("[data-a]");if(!b)return;var d=b.dataset,a=d.a;if(a==="unpin"){e.preventDefault();e.stopPropagation();unpin(d.id);return}if(a==="dytog"){e.preventDefault();st.dyAll=!st.dyAll;renderLB();return}if(a==="goto"||a==="tocx"||a==="tcw"||a==="toc"||a==="sheet"||a==="sheet0"||a==="tab"||a==="step"){e.preventDefault()}
if(a==="s"){st.sid=d.sid;st.key="";st.i=0;st.v="read";nav(true)}else if(a==="d"){st.sid="";st.key=d.key;st.i=0;st.v="read";saveLast(d.key);var f=lines().find(function(s){return s.docs.some(function(x){return x.key===d.key})});if(f){st.sid=f.id;st.i=f.docs.findIndex(function(x){return x.key===d.key})}nav(true)}
else if(a==="back")leave();else if(a==="list"){st.v="list";st.q="";nav(true)}else if(a==="hist"){st.v="hist";renderL()}else if(a==="arch"){st.v="arch";renderL()}else if(a==="days"){st.v="days";st.q="";renderL()}else if(a==="done"){st.v="done";renderL()}else if(a==="cab"){st.v="cab";st.c=d.c;renderL()}
else if(a==="tab"){st.i=+d.i;st.sheet="";renderR()}else if(a==="step"){st.i+=+d.d;renderR()}else if(a==="sheet"||a==="sheet0"){st.sheet=a==="sheet"?"docs":"";$("sh").innerHTML=sheet(ctx())}
else if(a==="find")fndOpen($("fnd").hidden);else if(a==="fclose")fndOpen(false);else if(a==="fnext")fndStep(1);else if(a==="fprev")fndStep(-1);
else if(a==="nvgo"){var c0=ctx();st.i=Math.max(0,c0.docs.findIndex(function(x){return x.key===st.nv}));st.nv="";renderR()}
else if(a==="tocx")tocTog();else if(a==="tcw"){var g=b.closest(".tcg"),o=g.classList.toggle("open");b.setAttribute("aria-expanded",o?"true":"false")}else if(a==="toc"){st.sheet="toc";$("sh").innerHTML=sheet(ctx())}else if(a==="goto"){jump(+d.j);if(st.sheet){st.sheet="";$("sh").innerHTML=""}}});
document.addEventListener("input",function(e){if(e.target.id==="q"){st.q=e.target.value;$("hg").innerHTML=hg()}else if(e.target.id==="lq"){st.lq=e.target.value;renderLB()}else if(e.target.id==="fndq")fndRun()});
function fndKey(e){if(!TnFind.isKey(e)||!$("fnd"))return;e.preventDefault();e.stopPropagation();fndOpen(true)}  // 正文在 iframe 里，焦点在正文时键事件只到 iframe，所以两边都挂
document.addEventListener("keydown",fndKey,true);
var esc0=window.tnEsc;window.tnEsc=function(e){return e.target.id==="fndq"||!!(esc0&&esc0(e))};  // 查找框里的 Esc 是关查找条，全站的「Esc 只失焦」让开
document.addEventListener("keydown",function(e){if(e.target.id!=="fndq")return;if(e.key==="Enter"){e.preventDefault();fndStep(e.shiftKey?-1:1)}else if(e.key==="Escape"){e.stopPropagation();fndOpen(false)}});
window.addEventListener("popstate",function(){var q=new URLSearchParams(location.search);st.sid=q.get("pane")||"";st.key=q.get("doc")||"";st.i=0;st.v=st.sid||st.key?"read":"list";render()});
var WD=wide();window.addEventListener("resize",function(){var w=wide();if(w!==WD){WD=w;render()}});
function needFull(){return location.pathname==="/docs/r"||!!st.sid||(!!st.key&&st.key.indexOf("pinned/")!==0&&st.key.indexOf("daily/")!==0)}
function refresh(){if(document.hidden)return;var u=needFull()?"/docs/m?full=1"+(st.key?"&doc="+enc(st.key):""):"/docs/m";fetch(u,{credentials:"same-origin"}).then(function(r){return r.json()}).then(function(d){var c0=ctx(),cd=c0&&(c0.docs[st.i]||c0.docs[0]),pk=c0&&c0.s&&c0.docs.map(function(x){return x.key});D=d;off=D.now-Date.now()/1000;
var c1=ctx();if(cd&&c1&&c1.s&&c0.s&&c1.s.id===c0.s.id){var nk=newKeys(pk,c1.docs);st.i=keepIdx(cd.key,c1.docs,st.i);if(nk.length)st.nv=nk[0];if(nk.length||c1.docs.length!==pk.length){barsOnly(c1);nvShow()}}
var ae=document.activeElement;if(ae&&ae.id==="lq")renderLB();else if(!(ae&&ae.id==="q"))renderL()}).catch(function(){})}
setInterval(refresh,15000);document.addEventListener("visibilitychange",refresh);window.addEventListener("pageshow",function(e){if(e.persisted)refresh()});
if(st.sid||st.key)st.v="read";
if(st.key){var f0=lines().find(function(s){return s.docs.some(function(x){return x.key===st.key})});if(f0){st.sid=f0.id;st.i=f0.docs.findIndex(function(x){return x.key===st.key});st.key=""}}
if(st.v==="read"&&!ctx())st.v="list";render()})()</script>"""
