"""mirror_ver_js.py — 讲解页「改动对比」的前端（由 mirror_live.inject 拼进每个 /f/ 讲解页；md 和 html 都用）：
页面载好后向 /docs/ver 报到（存下这一版，有人真在看再记成看过），有更早的版本就取来比，把改动直接标在正文里：新加的绿底，删掉的红底划线；顶上一条可以一处处跳、只看改动、换一版比、翻旧版全文、把某处改回原话。
只改运行时的页面，不动原文件。两版都先按原始网页比，再把结果落到真页面上，脚本现生成的内容不会被当成改动。
和别的小件相处：批注、拍板卡、复制钮不参与比较；我们加的东西都带 dv 类（划掉的旧字是 del.dv），批注定位和点击复制会跳过它们。
「改回原话」不直接发：在会话页进待发列表，在阅读页进批注草稿，用户看过再发。分享页（/share/）整个不启用。OLD_JS 是旧版整页顶上那一条。"""
from tower_plugins.docs.mirror_ver_diff import JS as DIFF

CSS = """<style>
ins.dv{background:var(--add-bg,rgba(46,160,67,.2));color:var(--add-fg,inherit);text-decoration:none;border-radius:3px;padding:0 1px;box-decoration-break:clone;-webkit-box-decoration-break:clone}
del.dv{background:var(--del-bg,rgba(248,81,73,.2));color:var(--del-fg,inherit);text-decoration:line-through;border-radius:3px;padding:0 1px;-webkit-user-select:none;user-select:none;box-decoration-break:clone;-webkit-box-decoration-break:clone}
.dv-rm{margin:6px 0}li.dv-rm{margin:2px 0}.dv-rm.pre{white-space:pre-wrap;font-family:var(--mono,monospace);font-size:.87em}
.dv-cur{outline:2px solid var(--run,#10a37f)!important;outline-offset:3px;border-radius:4px}tr.dv-cur{outline-offset:-2px}.dv-hide{display:none!important}
.dv-gap{margin:10px 0;padding-top:6px;border-top:1px dashed var(--line,rgba(127,127,127,.4));color:var(--mute,inherit);font-size:13px;text-align:center}
.dv-tag{display:inline-block;margin-left:6px;padding:0 7px;border-radius:9px;background:var(--sunk,rgba(127,127,127,.15));color:var(--mute,inherit);font-size:12px}
.dv-bar{position:fixed;top:0;left:0;right:0;z-index:9000;padding:calc(6px + env(safe-area-inset-top)) 12px 6px;background:var(--bg,Canvas);color:var(--fg,CanvasText);border-bottom:1px solid var(--line,rgba(127,127,127,.35));font:14px/1.4 var(--sans,-apple-system,"PingFang SC",sans-serif)}
.dv-in{max-width:760px;margin:0 auto;display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px}.dv-in>b{font-weight:600;white-space:nowrap}.dv-in>.sp{flex:1}
.dv-nav{display:inline-flex;align-items:center;gap:4px}.dv-nav span{min-width:36px;text-align:center;font-size:13px;color:var(--mute,inherit);font-variant-numeric:tabular-nums}
.dv-bar button,.dv-bar select{box-sizing:border-box;height:32px;margin:0;padding:0 11px;border:0;border-radius:8px;background:var(--sunk,rgba(127,127,127,.14));color:inherit;font:500 13px/1 var(--sans,-apple-system,"PingFang SC",sans-serif);white-space:nowrap;cursor:pointer;box-shadow:none}
.dv-bar button{display:inline-flex;align-items:center;justify-content:center;gap:5px}.dv-bar button:hover,.dv-bar select:hover{background:var(--sel,rgba(127,127,127,.26))}
.dv-bar button:focus-visible,.dv-bar select:focus-visible{outline:2px solid var(--done,#2f6fe4);outline-offset:1px}.dv-bar .ic{width:32px;padding:0}
.dv-bar select{max-width:230px;text-overflow:ellipsis}.dv-bar svg{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.dv-seg{display:inline-flex;gap:2px;padding:2px;border-radius:9px;background:var(--sunk,rgba(127,127,127,.14))}.dv-seg button{height:28px;background:none;color:var(--mute,inherit)}.dv-seg button[aria-pressed=true]{background:var(--bg,Canvas);color:inherit;font-weight:600}
.dv-say{position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:9001;width:max-content;max-width:min(520px,calc(100% - 32px));padding:10px 14px;border-radius:12px;background:var(--fg,CanvasText);color:var(--bg,Canvas);font:14px/1.5 var(--sans,-apple-system,sans-serif)}.dv-say[hidden]{display:none}
@media (max-width:700px){.dv-bar select{flex:1 1 110px;max-width:none;min-width:0}.dv-in.mk>.sp{flex:0 0 100%}}
/* 整个窗口是手机宽：按钮加高，右上角浮着消息铃铛，条的右端让出来（电脑上的窄阅读栏不算） */
.dv-bar.ph{padding-right:60px}.dv-bar.ph button,.dv-bar.ph select{height:40px}.dv-bar.ph .ic{width:40px}
@media print{.dv-bar,.dv-say{display:none}}</style>"""

# 两处共用：建元素、时间、把正文往下让出顶条的高度
BASE = r"""
function el(t,c,x){var e=document.createElement(t);if(c)e.className=c;if(x!=null)e.textContent=x;return e}
function when(t){var d=new Date(t*1000),n=new Date(),z=function(v){return("0"+v).slice(-2)},y=new Date(n.getFullYear(),n.getMonth(),n.getDate()-1),h=" "+z(d.getHours())+":"+z(d.getMinutes());
return(d.toDateString()===n.toDateString()?"今天":d.toDateString()===y.toDateString()?"昨天":z(d.getMonth()+1)+"-"+z(d.getDate()))+h}
function room(b){var B=document.body,h=0,W=innerWidth,lower=[];try{W=parent.innerWidth}catch(e){}if(W<701)b.classList.add("ph");function f(){if(b.offsetHeight===h)return;h=b.offsetHeight;B.style.removeProperty("padding-top");B.style.setProperty("padding-top",parseFloat(getComputedStyle(B).paddingTop)+h+"px","important");document.documentElement.style.scrollPaddingTop=h+10+"px";
lower.forEach(function(x){x[0].style.top=x[1]+h+"px";if(x[2]){x[0].style.boxSizing="border-box";x[0].style.maxHeight=x[2]-h+"px"}})}
// 网页自己钉在顶上的导航、按钮：往下让出顶条的高度；整高的侧栏同时收短；整屏的遮罩、滚动框里面钉住的表头不动
var all=B.getElementsByTagName("*");if(all.length<6000)[].forEach.call(all,function(e){var c=getComputedStyle(e),t=parseFloat(c.top),tall=0;if(!/^(fixed|sticky)$/.test(c.position)||!(t>=0&&t<90)||e.closest(".dv-ui,.tn-off"))return;
if(c.position==="fixed"){var r=e.getBoundingClientRect();if(!r.height||r.height>innerHeight*.9&&r.width>innerWidth*.9)return;if(r.height>innerHeight*.6)tall=e.offsetHeight}
else for(var p=e.parentElement;p&&p!==B;p=p.parentElement)if(/auto|scroll|hidden/.test(getComputedStyle(p).overflowY))return;lower.push([e,t,tall])});
f();if(window.ResizeObserver)new ResizeObserver(f).observe(b)}
"""

MAIN = r"""
var KEY;try{KEY=decodeURIComponent(location.pathname.slice(3))}catch(e){return}
if(location.pathname.slice(0,3)!=="/f/")return;
var URL_="/docs/ver?doc="+encodeURIComponent(KEY),EMB=/[?&]embed\b/.test(location.search),VS=[],CUR=null,base=null,mode="mark",at=-1,CH=[],LIVE=[],NEW=null,OLD={},back={},bar=null,box=null,tip=null,tipT=0,seq=0;
var INL=new Set("A ABBR B BDI BDO BIG CITE CODE DATA DEL DFN EM FONT I INS KBD LABEL MARK Q S SAMP SMALL SPAN STRONG SUB SUP TIME U VAR WBR BR IMG".split(" ")),
SKIP="script,style,noscript,template,svg,button,input,textarea,select,iframe,.dc-card,.an-n,.an-dot,.cpb,.dv-ui,del.dv,.dv-rm,#cp-toast";
var IC={up:'<path d="m18 15-6-6-6 6"/>',dn:'<path d="m6 9 6 6 6-6"/>',un:'<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>'};
function texts(e,all){var o=[];(function go(n){for(var c=n.firstChild;c;c=c.nextSibling)if(c.nodeType===3)o.push(c);else if(c.nodeType===1&&!c.matches(SKIP)&&(all||INL.has(c.tagName)))go(c)})(e);return o}
// 这一段里的链接、图片、图形：字没变但它们变了也要说一声
function media(e,all){var o=[];(function go(n){for(var c=n.firstElementChild;c;c=c.nextElementSibling){if(c.tagName==="A")o.push({k:"a",el:c,s:c.getAttribute("href")||""});if(c.tagName==="IMG")o.push({k:"i",el:c,s:c.getAttribute("src")||""});
if(c.tagName.toLowerCase()==="svg"){o.push({k:"i",el:c,s:c.outerHTML});continue}if(!c.matches(SKIP)&&(all||INL.has(c.tagName)))go(c)}})(e);return o}
function addr(m){return!m?"没有":m.s[0]==="<"?"一张图形":/^data:/.test(m.s)?"一张内嵌的图":m.s.length>160?m.s.slice(0,160)+"…":m.s||"空的"}
function swap(x,y){var r=null;["i","a"].some(function(k){var p=x.filter(function(m){return m.k===k}),q=y.filter(function(m){return m.k===k}),n=Math.max(p.length,q.length);for(var j=0;j<n;j++)if((p[j]||{}).s!==(q[j]||{}).s){r={k:k,j:j,was:addr(p[j]),now:addr(q[j])};return true}});return r}
function str(ns){return ns.map(function(n){return n.data}).join("")}
// 页面 -> 段落清单：box 摆放用的那层，parts 每格/每段的文字节点。表格一行算一段；列表项里第一段算这个列表项
function scan(root){var o=[];function add(k,bx,ps,m){var t=ps.map(function(p){return p.t}).join(" ");if(/\S/.test(t))o.push({k:k,box:bx,parts:ps,t:t,m:m});else if(m.length){var i=m.find(function(z){return z.k==="i"});o.push({k:"IMG",box:bx,parts:[{el:bx,ns:[],t:""}],t:i?"［图片］":"［链接］",m:m,say:(i?"［图片 ":"［链接 ")+addr(i||m[0])+"］"})}}
(function go(e){if(e.matches(SKIP))return;
if(e.tagName==="TR"){add("TR",e,[].map.call(e.children,function(c){var n=texts(c,1);return{el:c,ns:n,t:str(n)}}),media(e,1));return}
if(!INL.has(e.tagName)){var n=texts(e),p=e.parentElement,li=p&&p.tagName==="LI"&&p.firstElementChild===e;add(li?"LI":e.tagName,li?p:e,[{el:e,ns:n,t:str(n)}],media(e))}
for(var c=e.firstElementChild;c;c=c.nextElementSibling)go(c)})(root);return o}
function get(n){return fetch(URL_+"&n="+n,{credentials:"same-origin",cache:"no-store"}).then(function(r){if(!r.ok)throw 0;return r.text()}).then(function(s){return scan(new DOMParser().parseFromString(s,"text/html").body)})}
function wrap(n){if(!/\S/.test(n.data))return;var i=el("ins","dv");n.parentNode.insertBefore(i,n);i.appendChild(n)}
function put(part,w){var ns=[],p=0;part.ns.forEach(function(n){ns.push({n:n,s:p});p+=n.data.length});
function cut(at){for(var k=0;k<ns.length;k++){var x=ns[k],l=x.n.data.length;if(at===x.s)return k;if(at>x.s&&at<x.s+l){ns.splice(k+1,0,{n:x.n.splitText(at-x.s),s:at});return k+1}}return ns.length}
w.ins.forEach(function(r){var a=cut(r[0]),b=cut(r[1]);for(;a<b;a++)wrap(ns[a].n)});
w.del.slice().reverse().forEach(function(d){var k=cut(d.at),x=ns[k]||ns[k-1],e=el("del","dv",d.text);if(!x){part.el.appendChild(e);return}
var h=x.n.parentNode;h=h.nodeName==="INS"&&h.classList.contains("dv")?h:x.n;h.parentNode.insertBefore(e,ns[k]?h:h.nextSibling)})}
function out(e){for(var x;x=e.parentElement&&e.closest("li,tr,dt,dd");)e=x.closest("ul,ol,table,dl")||x;return e}
// 删掉的那段放回原来的位置：照旧版里它和前后段的层级关系，在真页面上找同一层；pv/nx 是 [旧段, 真页面上对应的元素]
function beside(b,o){if(!o)return null;var h=b.box.parentElement,x=o[0].box,e=o[1];for(;x&&x.parentElement!==h;x=x.parentElement){if(!x.parentElement||!e.parentElement||e.parentElement===document.body)return null;e=e.parentElement}return x?e:null}
function gone(b,pv,nx){var k=b.k,e;if(k==="TR"){e=el("tr","dv-rm");b.parts.forEach(function(p){e.appendChild(el("td")).appendChild(el("del","dv",p.t.trim()))})}
else{e=el(k==="LI"?"li":"div","dv-rm"+(k==="PRE"?" pre":""));e.appendChild(el("del","dv",k==="PRE"?b.t:b.t.replace(/\s+/g," ").trim()))}
var it=e,a=beside(b,pv),z=a?null:beside(b,nx);if(a){a.after(e);return it}if(z){z.before(e);return it}
if(k==="TR"||k==="LI"){var w=el(k==="TR"?"table":"ul","dv-rm");w.appendChild(e);e=w}  // 整张表、整个列表都删了：补一个壳装着
if(pv)out(pv[1]).after(e);else if(nx)out(nx[1]).before(e);else document.body.prepend(e);return it}
function unmark(){[].forEach.call(document.querySelectorAll("del.dv,.dv-rm,.dv-gap,.dv-tag"),function(x){x.remove()});
[].forEach.call(document.querySelectorAll("ins.dv"),function(x){while(x.firstChild)x.parentNode.insertBefore(x.firstChild,x);x.remove()});
[].forEach.call(document.querySelectorAll(".dv-hide,.dv-cur"),off);document.body.normalize()}
function off(x){x.classList.remove("dv-hide","dv-cur");if(!x.className)x.removeAttribute("class")}
function cells(a,b){var pv=null;dvCells(a.parts.map(function(p){return p.t}),b.parts.map(function(p){return p.t})).forEach(function(c){var p=b.parts[c.j];if(c.op==="-"){var t=el("td","dv-rm");t.appendChild(el("del","dv",a.parts[c.i].t.trim()));if(pv)pv.after(t);else b.box.prepend(t);pv=t;return}
if(c.op==="+")p.ns.forEach(wrap);else put(p,dvWords(a.parts[c.i].t,p.t));pv=p.el})}
// 比：旧版原文对新版原文，再把新版每段对到真页面上的那段
function calc(mark){unmark();LIVE=scan(document.body);CH=[];var A=OLD[base],ops=dvBlocks(A,NEW),mp=dvPairs(NEW.map(function(x){return dvKey(x.t)}),LIVE.map(function(x){return dvKey(x.t)}));if(!ops||!mp)return false;
var L={};mp.forEach(function(p){L[p[0]]=LIVE[p[1]]});var prev=null,last=null,P=[];ops.forEach(function(o){if(o.i!==undefined&&o.j!==undefined&&L[o.j])P[o.i]=L[o.j].box});
function side(i,d){for(i+=d;i>=0&&i<A.length;i+=d)if(P[i])return[A[i],P[i]];return null}
ops.forEach(function(o,x){var b=o.j===undefined?null:L[o.j],a=o.i===undefined?null:A[o.i];
var alt=a&&b?swap(a.m,NEW[o.j].m):null,near=prev,pic=null;if(o.op==="="&&!alt){if(b)prev=b;last=null;return}if(alt&&o.op==="=")o.op="~";if(o.op!=="-"&&!b)return;  // 真页面上找不到（脚本换掉了）就不标
var one=a&&a.k!=="PRE"?a.parts.map(function(p){return p.t.replace(/\s+/g," ").trim()}).join(" "):a?a.t.trim():"",now=b?b.parts.map(function(p){return p.t.replace(/\s+/g," ").trim()}).join(" "):"",e;
if(a&&a.say)one=a.say;if(b&&b.k==="IMG")now=NEW[o.j].say||"";
if(o.op==="-"){if(mark)e=P[o.i]=gone(a,side(o.i,-1),side(o.i,1))}
else{if(mark){if(o.op==="+")b.parts.forEach(function(p){p.ns.forEach(wrap)});else cells(a,b);if(alt||o.op==="+"&&b.k==="IMG"){var ms=b.m.filter(function(z){return z.k===(alt?alt.k:b.t==="［图片］"?"i":"a")});pic=(ms[alt?alt.j:0]||{}).el;
var tg=el("span","dv-ui dv-tag",alt?alt.k==="i"?"图换了":"链接换了":b.t==="［图片］"?"新加的图":"新加的链接");if(pic)pic.after(tg);else hang(b.box,tg)}}e=b.box===document.body&&pic||b.box;prev=b}
var k=/^(TR|LI)$/.test((b||a).k)?(b||a).k:"";if(last&&last.op===o.op&&last.k===k&&o.op!=="~"){  // 连着加（删）的算一处；列表、表格、正文各算各的
last.els.push(e);if(one)last.old+="\n"+one;if(now)last.now+="\n"+now}
else CH.push(last={op:o.op,alt:alt,k:k,els:[e],old:one,now:now,near:near,img:(b||a).k==="IMG"});if(o.op==="~")last=null});return true}
function only(){var K=new Set,UP=new Set;function keep(e){K.add(e);for(var p=e.parentElement;p;p=p.parentElement)UP.add(p)}
var heads=LIVE.filter(function(b){return/^H[1-4]$/.test(b.k)}).map(function(b){return b.box});
CH.forEach(function(c){c.els.forEach(function(e){keep(e);var h=null;heads.forEach(function(x){if(x!==e&&x.compareDocumentPosition(e)&4)h=x});if(h)keep(h);var t=e.closest("table");if(t&&t.tHead)keep(t.tHead)})});
(function go(p){var run=null,txt=/^(UL|OL|DL|TABLE|TBODY|THEAD|TR|DETAILS)$/.test(p.tagName);[].slice.call(p.children).forEach(function(e){if(e.matches(SKIP)&&!K.has(e)&&!UP.has(e))return;if(K.has(e)){run=null;return}if(UP.has(e)){run=null;if(!INL.has(e.tagName))go(e);return}
if(e.tagName==="SUMMARY"||INL.has(e.tagName)||getComputedStyle(e).position==="fixed")return;  // 行内的字藏了会把留下的那句弄断；钉在屏幕上的提示不是正文
e.classList.add("dv-hide");if(!run&&!txt&&/\S/.test(e.textContent)){run=el("div","dv-ui dv-gap","中间没改的先收起");e.before(run)}})})(document.body)}
var held=false;window.tnDv={hold:function(on){if(!bar||on===held||mode==="plain")return;held=on;if(on)unmark();else{at=-1;draw()}}};  // 页内查找用：先收起标注，查完再标回来
function draw(){held=false;var ok=calc(mode!=="plain");if(!ok){say("这两版差得太多，比不出来");mode="plain";unmark()}
if(mode==="only")only();if(mode!=="plain")CH.forEach(function(c,i){if(back[i+":"+base])tagIt(c)});paint()}
function hang(e,x){if(e.matches("img,svg"))e.after(x);else(e.tagName==="TR"?e.lastElementChild||e:e).appendChild(x)}
function tagIt(c){hang(c.els[c.els.length-1],el("span","dv-ui dv-tag","已请它改回"))}
function say(x){if(!tip){tip=el("div","dv-ui dv-say");tip.setAttribute("role","status");document.body.appendChild(tip)}tip.textContent=x;tip.hidden=false;clearTimeout(tipT);tipT=setTimeout(function(){tip.hidden=true},4500)}
function go(i){if(held)draw();var n=CH.length;if(!n)return;at=(i+n)%n;[].forEach.call(document.querySelectorAll(".dv-cur"),off);var es=CH[at].els;es.forEach(function(e){e.classList.add("dv-cur")});paint();
for(var d=es[0].closest("details");d;d=d.parentElement&&d.parentElement.closest("details"))d.open=true;
if(!es[0].getClientRects().length){say("这处在页面没展开的地方，点开对应的栏目才看得到");return}
es[0].scrollIntoView({block:"center",behavior:matchMedia("(prefers-reduced-motion:reduce)").matches?"auto":"smooth"})}
// 改回原话交给谁：会话页的待发列表，或阅读页的批注；都没有就不出这个钮
function sink(){try{if(parent===window)return"";if(parent.tnComposer)return parent.tnComposer.can()?"c":"";if(parent.Annot&&parent.Annot.add)return"a"}catch(e){}return""}
function undo(){if(held)go(at);var c=CH[at],to=sink();if(!c||!to)return;var near=c.near?c.near.t.replace(/\s+/g," ").trim():"",cut=function(s,n){return s.length>n?s.slice(0,n)+"…":s},
at2=c.op==="-"||c.img,q=(at2?near||(c.op==="-"?c.old:c.now):c.now).slice(0,600),pos=c.img&&near?"这段后面":"这处",n=c.op==="+"?pos+"新加的"+(c.img?c.now:"")+"不要，删掉":c.op==="~"&&c.alt&&(c.img||c.old===c.now)?pos+"的"+(c.alt.k==="a"?"链接":"图")+"换回原来的"+(c.alt.was===c.alt.now?"":"。原来："+c.alt.was+"；现在："+c.alt.now):c.op==="~"?"把这处改回原来的：「"+cut(c.old,1800)+"」":(near?"这段后面原来还有这些，请放回来：「":"这些请放回来：「")+cut(c.old,1800)+"」";
if(!at2?LIVE.filter(function(b){return dvKey(b.t)===dvKey(q)}).length>1:near&&LIVE.filter(function(b){return b.t===c.near.t}).length>1){var hd=null;LIVE.forEach(function(b){if(/^H[1-4]$/.test(b.k)&&b.box.compareDocumentPosition(c.els[0])&4)hd=b});if(hd)n="（「"+hd.t.trim()+"」这一节里的）"+n}  // 同样的话不止一处：说清是哪一节
function ok(x){back[at+":"+base]=1;tagIt(c);paint();say(x)}
if(to==="c"){if(parent.tnComposer.addQuote(q,n,document.title))ok("已放进输入框上方的待发列表，你看过再发");else say("没放进去：这个会话现在不能输入");return}
parent.Annot.add(q,n,at2&&c.near?c.near.box:c.els[0]).then(function(){ok("已加进批注，点下面「交给会话」再发")},function(e){say("没加上："+(e&&e.message||"网络不通"))})}
function btn(x,f,ic,lb){var b=el("button",x?"":"ic",x);b.type="button";if(ic)b.insertAdjacentHTML("afterbegin",'<svg viewBox="0 0 24 24" aria-hidden="true">'+IC[ic]+"</svg>");if(lb){b.setAttribute("aria-label",lb);b.title=lb}b.addEventListener("click",f);return b}
function pick(){var s=el("select"),olds=VS.slice(0,-1).reverse();s.setAttribute("aria-label","和哪一版比");
olds.forEach(function(v,i){var o=el("option","",(i?"和第 "+v.n+" 版比":"和上次看的比")+" · "+when(v.mt));o.value="c"+v.n;s.appendChild(o)});
olds.forEach(function(v){var o=el("option","","翻看第 "+v.n+" 版全文 · "+when(v.mt));o.value="v"+v.n;s.appendChild(o)});s.value="c"+base;
s.addEventListener("change",function(){var n=+s.value.slice(1);if(s.value[0]==="v"){location.replace(URL_+"&n="+n+"&view=1"+(EMB?"&embed=1":""));return}against(n)});return s}
function setMode(m){mode=m;at=-1;save();draw();if(m==="only")scrollTo(0,0)}
function paint(){var fresh=!bar;if(fresh){bar=el("div","dv-ui dv-bar");bar.setAttribute("role","region");bar.setAttribute("aria-label","改动对比");box=bar.appendChild(el("div","dv-in"));document.body.prepend(bar)}
var h=box,n=CH.length,f=document.activeElement,lb=f&&bar.contains(f)?f.getAttribute("aria-label")||f.textContent:"";h.textContent="";h.classList.toggle("mk",mode!=="plain"&&n>0);h.appendChild(el("b","",n?"改了 "+n+" 处":"文字没变，版式或脚本有改动"));
if(mode!=="plain"&&n){var v=el("span","dv-nav");v.appendChild(btn("",function(){go(at<0?-1:at-1)},"up","上一处改动"));v.appendChild(el("span","",(at<0?"–":at+1)+"/"+n));v.appendChild(btn("",function(){go(at+1)},"dn","下一处改动"));h.appendChild(v);
if(at>=0&&!back[at+":"+base]&&sink())h.appendChild(btn("改回原话",undo,"un"))}
h.appendChild(el("span","sp"));if(mode!=="plain"||!n)h.appendChild(pick());
var g=el("span","dv-seg");[["mark","标出来"],["only","只看改动"],["plain","不标"]].forEach(function(m){var b=btn(m[1],function(){if(mode!==m[0])setMode(m[0])});b.setAttribute("aria-pressed",String(m[0]===mode));g.appendChild(b)});if(n)h.appendChild(g);if(fresh)room(bar);
if(lb)[].some.call(bar.querySelectorAll("button,select"),function(x){if((x.getAttribute("aria-label")||x.textContent)===lb){x.focus({preventScroll:true});return true}})}
// 这一版选过「不标/只看改动」就记住；新版出来重新标
function save(){try{var m=JSON.parse(localStorage.getItem("tn-dv")||"{}");delete m[KEY];m[KEY]=[CUR.n,mode];var k=Object.keys(m);k.slice(0,-60).forEach(function(x){delete m[x]});localStorage.setItem("tn-dv",JSON.stringify(m))}catch(e){}}
function saved(){try{var x=JSON.parse(localStorage.getItem("tn-dv")||"{}")[KEY];return x&&x[0]===CUR.n&&/^(mark|only|plain)$/.test(x[1])?x[1]:""}catch(e){return""}}
function against(n){var my=++seq;return Promise.all([OLD[n]||get(n),NEW||get(CUR.n)]).then(function(r){if(my!==seq)return;OLD[n]=r[0];NEW=r[1];base=n;at=-1;if(!bar){calc(false);if(!CH.length&&mode==="plain")return}draw()}).catch(function(){if(bar){say("这一版取不到");paint()}})}
// 真有人在看才算看过：自己点开的，页面亮着就算；自动刷新、整页重载带出来的，要等人在这页或外面那页动一下（滚动、点、按键）。看过的版本才会留作下次对比的底
function watch(auto){var evs=["pointerdown","wheel","touchstart","keydown"],ws=[window],on=false;try{if(parent!==window){var ua=parent.navigator.userActivation;if(ua&&!ua.hasBeenActive)auto=1;if(parent.document)ws.push(parent)}}catch(e){}
function bind(f){ws.forEach(function(w){evs.forEach(function(e){w[f](e,done,{capture:true,passive:true})})})}
function done(){if(on||document.visibilityState!=="visible")return;on=true;bind("removeEventListener");document.removeEventListener("visibilitychange",done);fetch(URL_+"&seen="+CUR.n,{credentials:"same-origin",cache:"no-store",keepalive:true}).catch(function(){})}
if(navigator.webdriver)return;  // AI 用自动化浏览器自查，不算你看过
bind("addEventListener");addEventListener("pagehide",function(){bind("removeEventListener")});if(!auto){done();document.addEventListener("visibilitychange",done)}}
function start(){var auto="";try{auto=sessionStorage.getItem("tn-dv-auto");sessionStorage.removeItem("tn-dv-auto")}catch(e){}
fetch(URL_,{credentials:"same-origin",cache:"no-store"}).then(function(r){if(!r.ok)throw 0;return r.json()}).then(function(d){VS=d.list||[];if(!VS.length)return;CUR=VS[VS.length-1];if(!CUR.seen)watch(auto);if(VS.length<2)return;
mode=saved()||(CUR.seen&&Date.now()/1000-CUR.seen>86400?"plain":"mark");return against(VS[VS.length-2].n)}).catch(function(){})}  // 存档口子不通：页面照常看，只是没有对比
if(document.readyState==="complete")start();else addEventListener("load",function(){setTimeout(start,0)});
"""

OLD_MAIN = r"""
var o=document.getElementById("dv-old"),b=el("div","dv-ui dv-bar"),i=b.appendChild(el("div","dv-in")),k=el("button","","回到最新版");k.type="button";
i.appendChild(el("b","","正在看第 "+o.dataset.n+" 版 · "+when(+o.dataset.mt)));i.appendChild(el("span","sp"));i.appendChild(k);k.addEventListener("click",function(){location.replace(o.dataset.back)});document.body.prepend(b);room(b);
document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest('a[href^="#"]');if(!a)return;e.preventDefault();var id=a.getAttribute("href").slice(1);try{id=decodeURIComponent(id)}catch(x){}var t=document.getElementById(id);if(t)t.scrollIntoView()});
"""


def _js(body):
    return "<script>(function(){try{" + BASE + body + "}catch(e){console.error(e)}})();</script>"


JS = _js(DIFF + MAIN)
OLD_JS = _js(OLD_MAIN)
