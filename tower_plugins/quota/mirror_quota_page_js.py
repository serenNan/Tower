"""mirror_quota_page_js.py — 额度页内联脚本：三标签切换（记在网址 #left/#use/#roles）、只轮询当前标签、
总览与排行默认最新一天，分组记 localStorage，轮询保留展开、筛选与搜索。
剩余额度标签轮询 /quota/m（派活分工标签也轮询它，只为同步额度摘要）；消耗标签轮询 /quota/m?t=use&r=<范围>&g=<分组>。
剩余额度 15 秒一轮、消耗 60 秒一轮（数据半小时才更新，排行片段较大），页面隐藏暂停、恢复立即刷新、失败保留旧内容并提示；同一时刻只有一个请求在飞，期间的催促排到它结束后补一次。"""

JS = """<script>(function(){if(window.__tnQ)return;window.__tnQ=1;
var D=document,st=D.getElementById("qs"),P={left:D.getElementById("qb"),use:D.getElementById("qu"),roles:D.getElementById("qr")},
timer=null,busy=false,again=false,tab="left",cur="latest",grp="session",q="",all=false,opened={},agent="",order="cost";
var GS=["session","line"],hub="all",jumpSession=null;
function ls(k,v){try{if(v===undefined)return localStorage.getItem(k);localStorage.setItem(k,v)}catch(e){}return null}
var v0=ls("tnQ.g");if(GS.indexOf(v0)>=0)grp=v0;
var want="left";try{var h0=String(location.hash||"").slice(1);if(["left","use","roles"].indexOf(h0)>=0)want=h0}catch(e){}
function qa(el,s){return el&&el.querySelectorAll?el.querySelectorAll(s):[]}
function cls(el,c,on){if(el&&el.classList)el.classList.toggle(c,!!on)}
function note(t,bad){if(!st)return;st.textContent=t||"";st.className="qst"+(bad?" bad":"")}
function url(){if(tab==="roles")return "/quota/m?t=roles";
return tab==="use"?"/quota/m?t=use&r="+cur+"&g="+grp+(agent?"&agent="+encodeURIComponent(agent):"")+(order==="tokens"?"&order=tokens":"")+(hub==="all"?"":"&hub="+hub):
 (cur==="latest"?"/quota/m":"/quota/m?r="+cur)}
function apply(){var u=P.use,i,b=qa(u,".cr-bar button[data-r]"),t=qa(u,"tbody[data-r]"),g=qa(u,".useg button");
for(i=0;i<b.length;i++)b[i].setAttribute("aria-pressed",b[i].dataset.r===cur?"true":"false");
for(i=0;i<t.length;i++)t[i].hidden=t[i].dataset.r!==cur;
for(i=0;i<g.length;i++)g[i].setAttribute("aria-pressed",g[i].dataset.g===grp?"true":"false");
var ad=qa(u,".ua details");for(i=0;i<ad.length;i++)if(opened[ad[i].dataset.k])ad[i].open=true;
var l=qa(u,".ul")[0],r=qa(u,".ur"),n=0,ql=q.toLowerCase();
for(i=0;i<r.length;i++){var k=r[i].dataset.k;if(opened[k])r[i].open=true;var hit=!ql||(r[i].dataset.n||"").indexOf(ql)>=0;cls(r[i],"hit-none",!hit);if(hit)n++}
cls(l,"fold",!all&&!ql&&qa(l,".ur.more").length>0);cls(l,"q0",ql&&!n);
var inp=qa(u,".uq")[0];if(inp&&inp.value!==q)inp.value=q}
function showAccounts(expanded){var button=D.getElementById("qd-toggle"),panel=D.getElementById("qd-accounts");
if(!button||!panel)return;button.setAttribute("aria-expanded",String(expanded));panel.hidden=!expanded;
button.textContent=expanded?"收起明细":"账号明细"}
function revealSession(box){
var target=Array.from(qa(box,".ur")).find(function(row){return row.dataset.k===jumpSession});jumpSession=null;
if(!target){note("排行已更新，未找到该会话");return}
if(target.classList.contains("more")){all=true;apply()}
target.open=true;target.querySelector("summary").focus({preventScroll:true});target.scrollIntoView({block:"center"})}
function paint(where,h){if(typeof h!=="string")throw Error("invalid quota html");var box=P[where];if(!box)return;
var accountsOpen=qa(box,"#qd-toggle[aria-expanded=true]").length>0;
var keep=Array.from(qa(box,"details[data-keep][open]"),function(item){return item.dataset.keep});
var bars=qa(box,".qd-bars")[0],offset=bars?bars.scrollLeft:0;
var a=D.activeElement,typing=!!(a&&a.classList&&a.classList.contains("uq"));var blank=!box.firstElementChild;box.innerHTML=h;if(blank&&window.tnSoft)window.tnSoft(box,.25);note("");if(where==="use")apply();
if(where==="use"&&jumpSession!==null)revealSession(box);
if(where==="left"){showAccounts(accountsOpen);Array.from(qa(box,"details[data-keep]")).forEach(function(item){item.open=keep.includes(item.dataset.keep)});
bars=qa(box,".qd-bars")[0];if(bars)bars.scrollLeft=offset}
if(typing&&where==="use"){var inp=qa(box,".uq")[0];if(inp&&inp.focus){inp.focus();try{inp.setSelectionRange(q.length,q.length)}catch(e){}}}}
function syncSum(d){if(d&&d.summary&&window.__tnQSum)window.__tnQSum(d.summary)}
function arm(){clearTimeout(timer);if(!D.hidden)timer=setTimeout(tick,tab==="use"?60000:15000)}
function tick(force){if(D.hidden)return;if(busy){if(force===true)again=true;return}busy=true;again=false;clearTimeout(timer);
var where=tab,request=url();
fetch(request,{credentials:"same-origin",cache:"no-store"}).then(function(r){if(!r.ok)throw Error(r.status);return r.json()})
.then(function(d){if(request!==url())return;if(where!=="roles")paint(where,d.html);else note("");syncSum(d)}).catch(function(){note("刷新失败",true)})
.finally(function(){busy=false;if(again)tick(true);else arm()})}
function show(t){if(["left","use","roles"].indexOf(t)<0)t="left";var changed=t!==tab;tab=t;var b=qa(D,".qtabs button"),i,k;
if(t!=="use")jumpSession=null;
for(i=0;i<b.length;i++){var on=b[i].dataset.t===t;b[i].setAttribute("aria-selected",on?"true":"false");b[i].tabIndex=on?0:-1}
for(k in P)if(P[k])P[k].hidden=k!==t;try{history.replaceState(null,"","#"+t)}catch(e){}
if(changed)tick(true)}
var tb=qa(D,".qtabs")[0]||(D.querySelector?D.querySelector(".qtabs"):null);
if(tb&&tb.addEventListener){tb.addEventListener("click",function(e){var b=e.target&&e.target.closest?e.target.closest("button[data-t]"):null;if(b)show(b.dataset.t)});
tb.addEventListener("keydown",function(e){var b=qa(tb,"button[data-t]"),i,n=-1;for(i=0;i<b.length;i++)if(b[i].dataset.t===tab)n=i;
if(e.key==="ArrowRight"||e.key==="ArrowLeft"){n=(n+(e.key==="ArrowRight"?1:b.length-1))%b.length;show(b[n].dataset.t);b[n].focus();e.preventDefault()}})}
if(P.left&&P.left.addEventListener)P.left.addEventListener("click",function(event){var toggle=event.target.closest("#qd-toggle");
if(toggle){showAccounts(toggle.getAttribute("aria-expanded")!=="true");return}
var session=event.target.closest("button[data-session]");
if(session){jumpSession=session.dataset.session;cur="latest";grp="session";order="tokens";hub="all";agent="";q="";opened={};all=false;show("use");return}
var button=event.target.closest("button[data-range]");
if(button){cur=button.dataset.range;opened={};all=false;tick(true)}});
var U=P.use;if(U&&U.addEventListener){
U.addEventListener("change",function(event){var field=event.target.dataset.filter;if(!field)return;jumpSession=null;
if(field==="agent")agent=event.target.value;else order=event.target.value;opened={};all=false;tick(true)});
U.addEventListener("click",function(e){jumpSession=null;var t=e.target,b=t&&t.closest?t.closest("button"):null;if(!b)return;
if(b.dataset.r){cur=b.dataset.r;opened={};all=false;apply();tick(true)}
else if(b.dataset.g){grp=b.dataset.g;ls("tnQ.g",grp);opened={};all=false;apply();tick(true)}
else if(b.dataset.hub){hub=b.dataset.hub;opened={};all=false;tick(true)}
else if(b.dataset.sort){order=b.dataset.sort;opened={};all=false;tick(true)}
else if(b.classList&&b.classList.contains("umore")){all=true;apply()}});
U.addEventListener("toggle",function(e){var d=e.target;if(d&&d.dataset&&d.dataset.k!==undefined)opened[d.dataset.k]=d.open},true);
U.addEventListener("input",function(e){var t=e.target;if(t&&t.classList&&t.classList.contains("uq")){jumpSession=null;q=t.value||"";apply()}})}
var rf=D.getElementById("qrf");
if(rf&&rf.addEventListener)rf.addEventListener("click",function(){if(rf.disabled)return;rf.disabled=true;note("正在采集，约需 1 分钟…");
var tk=(D.body&&D.body.dataset.csrf)||"",request;
fetch("/quota/refresh",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":tk},body:"{}"})
.then(function(r){if(!r.ok)throw Error(r.status);return r.json()})
.then(function(d){if(!d.cost&&!d.daily&&!d.agy&&!d.sessions)throw Error("all failed");request=url();return fetch(request,{credentials:"same-origin",cache:"no-store"})})
.then(function(r){if(!r.ok)throw Error(r.status);return r.json()})
.then(function(d){if(request!==url())return;if(tab!=="roles")paint(tab,d.html);syncSum(d);note("已刷新")})
.catch(function(){note("刷新失败，稍后重试",true)})
.finally(function(){rf.disabled=false;clearTimeout(timer);arm()})});
D.addEventListener("visibilitychange",function(){if(D.hidden){clearTimeout(timer);return}tick()});
window.__tnQTick=tick;apply();if(want!=="left")show(want);else tick()})()</script>"""
