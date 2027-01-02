"""mirror_ui_ctl.py — 对话页前端的控制部分：手机会话抽屉、不整页刷新的会话切换（pushState）、活动行、停止确认、
截图全屏查看、键盘弹起时输入栏贴键盘。CTL_JS 并进 mirror_sessions_ui.JS 的闭包（共用 c / P / hooks / mounts / poll 等）。"""

import json

from tower_app.features.web.core import mirror_nav

# 列表页自己的两块内容：整页渲染和浏览器里就地切回列表共用一份
LIST_SW = '<span class="swt"><span class="nm">会话</span></span>'
LIST_MAIN = '<div class="hint">选一个会话</div>'
LIST_DOC = ('<body class="home tn-pad"><header class="bar"><b class="ttl">会话</b><span class="swwrap"><button id="sw">' + LIST_SW +
            '</button></span></header><div id="main" data-pid="">' + LIST_MAIN + '</div></body>')

CTL_CSS = """/* 换会话：左栏的选中底色从旧的那行滑到新的那行，标题和消息区柔和地显出来（tnSoft）。都只动位移和透明度，输入框不动，点下去也不多等 */
.side a.sel{transition:none}
.side a,.head button,.say button{touch-action:manipulation}
@media (prefers-reduced-motion:no-preference){
.side a.glide{background-color:transparent!important;box-shadow:none!important}
.side a.glide::before{content:"";position:absolute;inset:0;border-radius:inherit;background:var(--gl-bg,transparent);box-shadow:var(--gl-sh,none);pointer-events:none;animation:glide .18s cubic-bezier(.2,.8,.2,1)}
@keyframes glide{from{transform:translateY(var(--gl-y,0))}}}
.side a .sm:empty{display:none}
.subs{margin:2px __COL__ 0}.subs[hidden]{display:none}.subpill{height:30px;font-size:12.5px;font:12.5px var(--mono);color:var(--mute)}
.ssheet{position:fixed;left:0;right:0;bottom:0;z-index:41;max-height:70dvh;overflow-y:auto;padding:6px 14px calc(18px + env(safe-area-inset-bottom));background:var(--side);
border-radius:16px 16px 0 0;box-shadow:0 -8px 32px rgba(0,0,0,.14);transform:translateY(105%);visibility:hidden;transition:transform .28s cubic-bezier(.2,.8,.2,1),visibility 0s .28s}
body.sub .ssheet{transform:none;visibility:visible;transition:transform .28s cubic-bezier(.2,.8,.2,1)}body.sub .scrim{opacity:1;pointer-events:auto}
.ssheet::before{content:"";display:block;width:38px;height:5px;margin:4px auto 6px;border-radius:3px;background:var(--line)}
.ssheet h3{font-size:11.5px;font-weight:600;color:var(--faint);margin:10px 10px 6px}
.ssheet a{display:flex;align-items:center;gap:10px;min-height:48px;padding:8px 10px;border-radius:8px;color:var(--fg);text-decoration:none;font-size:14px}
.ssheet a .tx{flex:1;min-width:0;display:flex;flex-direction:column}.ssheet a .nm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ssheet a .sm{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--mute);font-size:12.5px;line-height:1.4}
.ttl2{flex:1;min-width:0;text-align:center;font:600 15.5px var(--sans);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

@media (orientation:portrait),(max-width:820px){
body:has(#sw) .bar{padding-right:92px}body.home:has(#sw) .bar{padding-right:12px}:where(html:not(.mac-session-float,.mac-browser-open)) body:has(#sw) .head{position:relative;z-index:2;height:46px;min-height:0;margin-top:-47px;padding:0 10px 0 0;border:0;background:none;justify-content:flex-end;pointer-events:none}
:where(html:not(.mac-session-float,.mac-browser-open)) body:has(#sw) .hl{display:none}body:has(#sw) .acts{pointer-events:auto;gap:4px}
body:has(#sw) .pill.stop{order:2;margin-left:2px}}
.ssheet a small{flex:none;color:var(--faint);font-size:12px;white-space:nowrap}"""

CTL_JS = """
var LISTDOC=__LISTDOC__,BACKBTN=__BACKBTN__;
// 手机顶栏：标题给右侧按钮区让位，按按钮区实际宽度算（按钮多了、停止键显隐都会变），不写死
var NARROW=matchMedia("(orientation:portrait),(max-width:820px)"),RO=window.ResizeObserver?new ResizeObserver(fitBar):null;
function fitBar(){var a=document.querySelector(".head .acts"),b=document.querySelector(".bar");if(!b)return;b.style.paddingRight=a&&NARROW.matches&&$("sw")?(a.offsetWidth+16)+"px":""}
mounts.push(function(){var a=document.querySelector(".head .acts");if(RO){RO.disconnect();if(a)RO.observe(a)}fitBar()});window.addEventListener("resize",fitBar);
var sw=$("sw"),scrim=$("scrim"),side=document.querySelector(".side");
function sheet(on){document.body.classList.toggle("sheet",on);if(!on)document.body.classList.remove("sub")}
if(sw)sw.addEventListener("click",function(){sheet(true);var t=sl&&sl.querySelector("a.sel,.subw.subsel");sideReveal(t&&t.closest?t.closest("a[data-pid]"):t)});
if(scrim)scrim.addEventListener("click",function(){sheet(false)});
document.addEventListener("keydown",function(e){if(e.key!=="Escape"||e.isComposing||e.keyCode===229)return;
var m=$("cfm");if(m&&!m.hidden){m.hidden=true;e.preventDefault();e.stopPropagation();return}
if(document.body.classList.contains("sheet")){sheet(false);e.preventDefault();e.stopPropagation()}});
var ty=0;if(side){side.addEventListener("touchstart",function(e){ty=e.touches[0].clientY},{passive:true});
side.addEventListener("touchend",function(e){if(side.scrollTop<=0&&e.changedTouches[0].clientY-ty>80)sheet(false)},{passive:true})}
function sideSel(pid){if(!sl||!pid||!sl.querySelectorAll)return null;var so=sl.querySelectorAll("a.sel,.subw.subsel");for(var i=0;i<so.length;i++){so[i].classList.remove("sel","subsel","glide");if(so[i].removeAttribute)so[i].removeAttribute("aria-current")}
var a=null;try{a=sl.querySelector('a[data-pid="'+pid+'"]')}catch(e){}
if(!a){var c=null;try{c=sl.querySelector('.subw[data-sub="'+pid+'"]')}catch(e){}
if(c){c.classList.add("subsel");c.setAttribute("aria-current","true");return c.closest?c.closest("a[data-pid]"):null}}
if(a){a.classList.add("sel");if(a.classList.remove)a.classList.remove("unread");if(a.querySelector){var u=a.querySelector(".uw");if(u&&u.remove)u.remove()}}
return a}
function selSlide(from,to){if(!from||!to||from===to||!to.style||!from.getClientRects||!from.getClientRects().length)return;var y=from.getBoundingClientRect().top-to.getBoundingClientRect().top,s=getComputedStyle(to);
to.style.setProperty("--gl-bg",s.backgroundColor);to.style.setProperty("--gl-sh",s.boxShadow);to.style.setProperty("--gl-y",y+"px");playOnce(to,"glide")}
function playOnce(el,cls){if(matchMedia("(prefers-reduced-motion:reduce)").matches)return;el.classList.add(cls);el.addEventListener("animationend",function end(e){if(e.target===el&&e.animationName===cls){el.classList.remove(cls);el.removeEventListener("animationend",end)}})}  // 演完就摘掉：留着的话，藏起来再露出来会又演一遍
var NAV=0;function go(url,push,a){cancelWarm();var nav=++NAV,t0=performance.now();busy(true);  // 点下去立刻有反应：左栏马上高亮、右侧留着旧内容，等久了才显示加载条
var hista=a&&sg0(url)?{u:url,tnFrom:1}:null;  // 从左侧列表点进来的会话：历史项打来源标记，返回列表时直接退回去
var sg=(new URL(url,location.href).pathname.match(/^\\/s\\/([^\\/]+)$/)||[])[1];FPRE=null;
var tpid="";try{tpid=sg?decodeURIComponent(sg):""}catch(e){}
if(!a&&sl&&tpid){try{a=sl.querySelector('a[data-pid="'+tpid+'"]')}catch(e){}}  // 不是点左栏发起的切换（待你指示、提醒、前进后退）：按目标 pid 找左栏那行，一样立刻高亮
if(sl&&tpid){var was=sl.querySelector("a.sel"),psel=sideSel(tpid);if(psel)a=psel;if(a)sideReveal(a);selSlide(was,psel)}
if(!sg&&new URL(url,location.href).pathname==="/s"&&navTabs()){try{paint(LISTDOC,url,push,t0,"c",null);return}catch(e){}}  // 回列表：左栏一直在页面里，顶栏就地改，不等看板、不重下整页
if(sg&&push&&window.towerHeavy&&mayRenew()){if((history.state||{}).tnFrom===1&&sg0(location.pathname))location.replace(url);else location.href=url;return}  // 换掉当前这条历史的条件跟 paint 里一样
  // 局部页自带首包，改动列表并行预取但不卡主对话区渲染；没有标签栏的页面回列表仍用完整 HTML
if(sg&&!(a&&a.dataset.identityPending==="1")){var j=function(u){return{u:u,q:fetch(u,{credentials:"same-origin"}).then(function(r){return r.ok?r.json():null}).catch(function(){return null})}};
DPRE=j("/s/"+sg+"/diff")}
var hdrs=hd();
var old=null;if(sg&&hdrs["X-Part-NoNav"]&&!(a&&a.dataset.identityPending==="1")){try{old=PC[decodeURIComponent(sg)]||null}catch(e){}}  // 会话页之间互切且浏览器里有这个会话的旧首包：先秒显，不等看板
var page=sg?fetch(url+(url.indexOf("?")<0?"?":"&")+"part=main",{credentials:"same-origin",headers:hdrs}).then(function(r){return r.redirected?Promise.reject("gone"):r.ok?r.json():Promise.reject()}).then(function(d){
pcPut(d);if(nav!==NAV)throw 0;
var same=old&&shell(d)===shell(old);
if(old&&(!calm(d.pid)||same)){
busy(false);if(same&&$("main")&&$("main").dataset.pid===d.pid){if(d.sw!==old.sw&&sw)sw.innerHTML=d.sw;
if(!TOK){var fd=feedState(Object.assign({},d,{history_rev:null}),true);hooks.forEach(function(fn){fn(fd)})}  // 完整数据还在路上：先用首包更新状态；记录版本留给完整数据，跟消息一起换，不先清空。完整数据已经到了就不倒回去
tm("s",t0,url)}
return null}  // 已秒显旧内容且还是同一条会话（或用户已打字/上翻）：不再整块销毁重绘，只做增量更新
FPRE={u:"/s/"+encodeURIComponent(d.pid)+"/m",q:Promise.resolve(d)};
return partHtml(d)
}):fetch(url,{credentials:"same-origin"}).then(function(r){return r.ok?r.text():Promise.reject()});
page.then(function(h){if(nav!==NAV||h===null)return;paint(h,url,push&&!old,t0,"s",hista)}).catch(function(e){if(nav!==NAV)return;if(old&&!(e==="gone"&&calm(old.pid)))busy(false);else location.href=url});  // 会话已经关了（看板把请求转回列表）：别挂着旧内容；写了一半的留着
if(old){try{FPRE={u:"/s/"+encodeURIComponent(old.pid)+"/m",q:Promise.resolve(old),old:1};paint(partHtml(old),url,push,t0,"c",hista);busy(true,true)}catch(e){old=null}}}  // 秒显后新首包到了再无感换上
function mayRenew(){var s=window.tnSideChat;return !!window.__tnBusy&&!window.__tnBusy()&&!scFlights.length&&!(s&&s.isOpen())}  // 电脑版说这页占内存太多：这次切会话改成整页打开，外壳趁机换个新的网页进程。自动换新版本时不能打断的（附件、语音、正打着字），加上还在路上的消息、开着的小对话，有一样就先不换
function sg0(u){return /^\/s\/[^\/?#]+(?:[?#]|$)/.test(new URL(u,location.href).pathname+((new URL(u,location.href).search)||""))}
function shell(d){var h=d.main||"",m=function(r){return(h.match(r)||[""])[0]},c0=m(/<div[^>]*\\sid="chat"[^>]*>/);if(!c0)return h+d.sw+d.bodyclass;  // 认不出聊天区的页（还没落盘的会话等）照旧整份比
return[h.slice(0,h.indexOf(c0)).replace(/<span class=.dot.[^>]*>/,"").replace(/(<span id="st">)[^<]*/,"$1").replace(/ id="stop"[^>]*/,"").replace(/\\d+:\\d+ 更新/,""),c0.replace(/ data-history-rev="[^"]*"/,""),m(/<form[^>]*\\sid="say"[^>]*>/).replace(/ data-can-stop="[^"]*"/,""),m(/<b class="nm"[^]*?<\\/b>/),d.bodyclass].join("|")}  // 顶栏（按钮、菜单、置顶）、会话身份、输入框、标题：变了才值得整块换；消息、额度、状态点这些由增量那条路更新，和一直开着的页面一样
function hd(){var h={"X-Part-NoMsgs":"1"},cnav=typeof document!=="undefined"&&document.querySelector&&document.querySelector('header.bar nav.tn a[aria-current]');
if(EMB()||cnav&&cnav.getAttribute("href")==="/s")h["X-Part-NoNav"]="1";return h}
function EMB(){var b=typeof document!=="undefined"&&document.body;return !!(b&&b.classList&&b.classList.contains&&b.classList.contains("emb"))}  // 嵌在别的页里（机器人页）：没有顶栏导航，会话之间一样原地换
var PC={},PT={},PCN=[],PMAX=60;  // 浏览器里留最近 60 个会话的首包（含首屏消息）：电脑卡、看板慢时切会话也立刻有画面
function pcPut(d){if(!d||!d.pid)return;var k=d.pid;PCN=PCN.filter(function(x){return x!==k});PCN.push(k);PC[k]=d;PT[k]=Date.now();while(PCN.length>PMAX){var x=PCN.shift();delete PC[x];delete PT[x]}}
var PL=0;function preload(){if(PL||document.hidden||!sl)return;var h=hd();if(!h["X-Part-NoNav"])return;h["X-Part-Warm"]="1";var now=Date.now();  // 左栏前几个会话空闲时逐个预取首包，第一次切过去也能秒显；标明是预取，不算看过
var q=([].slice.call(sl.querySelectorAll("a[data-pid]")).filter(function(a){return a.dataset.identityPending!=="1"}).map(function(a){return a.dataset.pid})).filter(function(p){return p&&p!==P&&!(PT[p]&&now-PT[p]<180000)});q=q.filter(function(p,i){return i<(P?16:8)||P&&!NARROW.matches&&!PC[p]});  // 电脑上每个会话都先备一份，之后只给前面几个续新；手机和列表页少取一些
PL=1;var tail="?part=main";(function next(){var p=q.shift(),t=Date.now();if(!p||document.hidden){PL=0;return}fetch("/s/"+encodeURIComponent(p)+tail,{credentials:"same-origin",headers:h}).then(function(r){return r.ok?r.json():null}).then(pcPut).catch(function(){}).then(function(){setTimeout(next,Math.max(350,2*(Date.now()-t)))})})()}  // 看板越慢取得越稀，不给它添堵
[setTimeout(preload,800),setInterval(preload,180000)].forEach(function(t){if(t&&t.unref)t.unref()});  // unref：node 跑前端脚本测试时不被这两个定时器挂住
function busy(on,seen){var m=$("main");if(m){m.classList.toggle("busy",on);m.classList.toggle("seen",!!seen)}}
function calm(pid){var m=$("main"),t=$("txt"),c=$("chat"),at=$("atts");return !!m&&m.dataset.pid===pid&&!(t&&t.value)&&!(at&&!at.hidden)&&!(c&&c.scrollHeight-c.scrollTop-c.clientHeight>80)}
function partHtml(d){return '<body class="'+d.bodyclass+'"><header class="bar">'+d.nav+'<b class="ttl">会话</b><span class="swwrap"><button id="sw">'+d.sw+'</button></span></header><div id="main" data-pid="'+d.pid+'">'+d.main+'</div></body>'}
var SC={},SCN=[];  // 记住最近 60 个会话离开时的滚动位置（含锚点气泡 id，上面的内容高度变了也能精准恢复），切回来不硬拽回底部
function scrollPut(k,v){SCN=SCN.filter(function(x){return x!==k});SCN.push(k);SC[k]=v;while(SCN.length>PMAX)delete SC[SCN.shift()]}
function scrollSnap(chat){var top=chat.scrollTop,bot=gap()<=80,aid="",ady=0;
if(!bot&&chat.querySelectorAll&&chat.getBoundingClientRect){var cr=chat.getBoundingClientRect().top,bs=chat.querySelectorAll(".b[data-id]");
for(var i=0;i<bs.length;i++){var r=bs[i].getBoundingClientRect();if(r.bottom>=cr){aid=bs[i].dataset.id||"";ady=Math.round(cr-r.top);break}}}
return{top:top,bot:bot,aid:aid,ady:ady}}
function scrollRestore(chat,s){if(!s||s.bot)return;
var el=s.aid&&chat.querySelector?chat.querySelector('.b[data-id="'+s.aid+'"]'):null;
if(el&&el.scrollIntoView){el.scrollIntoView({block:"start"});if(s.ady)chat.scrollTop+=s.ady}else{chat.scrollTop=s.top}
stick=false;if(typeof sync==="function")sync()}
function paint(h,url,push,t0,k,st){
var d=new DOMParser().parseFromString(h,"text/html"),nm=d.getElementById("main"),m=$("main");if(!nm||!m)throw 0;
var tx=$("txt"),fo=!!tx&&document.activeElement===tx;  // 秒显后再换新内容时输入框焦点跟过去；换到别的会话由 bfArrive 决定要不要聚焦
var or=$("rail"),oh=or&&!or.hidden?or.innerHTML:"",sp=m.dataset.pid===nm.dataset.pid;  // 同会话局部刷新：右栏旧内容先带过去，新数据到齐再一次换上；换了会话就不带，免得先显示上一个会话的内容
if(!sp&&P&&c&&typeof gap==="function"){scrollPut(P,scrollSnap(c))}
if(!sp&&P){delete PT[P];delete WARM[P]}  // 刚离开的那条，手上的首包还是进去那一刻的：算旧的，指回去时先取新的
if(!sp&&oh)oh='<div class="hint late">读取中…</div>';  // 等久了才写出来
m.innerHTML=nm.innerHTML;m.dataset.pid=nm.dataset.pid;if(nm.dataset.feed)m.dataset.feed=nm.dataset.feed;else delete m.dataset.feed;busy(false);var nr=$("rail");RP=false;
if(nr&&oh){nr.innerHTML=oh;nr.dataset.h=oh;nr.hidden=false;RP=true;setTimeout(function(){if(RP)rail()},3000)}
var s1=d.getElementById("sw");if(s1&&sw)sw.innerHTML=s1.innerHTML;head(d)
var hs=history.state||{};if(push&&hs.tnFrom===1&&sg0(location.pathname))history.replaceState(st||null,"",url);  // 当前这条历史就是从列表点进来的会话：就地换成新会话，别往上叠一层，否则返回列表会先退到上一个会话
else if(push)history.pushState(st||null,"",url);sheet(false);mount();if(typeof Event==="function"&&document.dispatchEvent)document.dispatchEvent(new Event("tower-painted"));  // 顶栏整块换过了：挂在上面的胶囊这类当场补回去，跟聊天同一帧出现，不等它们自己下一轮

if(!sp&&P&&c&&SC[P]&&!SC[P].bot){scrollRestore(c,SC[P])}
if(!sp&&push&&window.tnSoft)[".head .hl","#chat"].forEach(function(q){window.tnSoft(m.querySelector(q),.25)});if(fo&&sp){var t2=$("txt");if(t2&&t2.focus)t2.focus({preventScroll:true})}tm(k,t0,url)}
function head(d){var hb=document.querySelector("header.bar"),nb=d.querySelector("header.bar"),tt=hb&&hb.querySelector(".ttl"),nt=nb&&nb.querySelector(".ttl");  // 手机上列表页和会话页互切：顶栏导航（返回钮/标签）和 body 的 home 布局跟着新页换
if(tt&&nt&&nb.firstChild!==nt){var pm=function(n){return n.nodeType===1&&(n.classList.contains("tn-pomo")||n.classList.contains("tn-pomo-mask"))};  // 番茄钟胶囊/遮罩：旧的留着、新页自带的不搬，否则每切一次多一份
var x=hb.firstChild,y;while(x!==tt){y=x.nextSibling;if(!pm(x))hb.removeChild(x);x=y}
while(nb.firstChild!==nt){x=nb.firstChild;if(pm(x))nb.removeChild(x);else hb.insertBefore(x,tt)}}
["home","tn-pad"].forEach(function(c){document.body.classList.toggle(c,d.body.classList.contains(c))});barKind(d.body.classList.contains("home"))}
function navTabs(){var n=document.querySelector("header.bar nav.tn");return n&&n.classList?n:null}  // 停靠面板、访客页没有标签栏
function barKind(list){var n=navTabs();if(!n)return;var hb=n.parentNode,bk=hb.querySelector("a.bk"),s=n.querySelector('a[href="/s"]');  // 列表页和会话页的顶栏只差返回钮和标签栏的 sec
n.classList.toggle("sec",!list);if(list){if(bk)bk.remove();if(s)s.setAttribute("aria-current","page")}else if(!bk)hb.insertAdjacentHTML("afterbegin",BACKBTN)}
document.addEventListener("click",function(e){var a=e.target.closest&&e.target.closest('header.bar a[href="/s"]');if(!a||e.metaKey||e.ctrlKey||e.shiftKey||e.button)return;e.preventDefault();if(P)backToList()});  // 返回列表也不整页重载
function backToList(){var st=history.state||{},cur=location.pathname;  // 从列表点进来的：直接退回那条列表历史，打开 App/后退都落在列表
if(st.tnFrom===1&&sg0(cur)){
if(history.length>1){history.back();return}
history.replaceState(null,"","/s");go("/s",false,null);return}  // 历史里只剩这一条（直链或重启落在会话上）：就地换成列表
go("/s",true,null)}
function tm(k,t0,u){fetch("/t?w="+k+"&ms="+Math.round(performance.now()-t0)+"&p="+encodeURIComponent(u),{credentials:"same-origin"}).catch(function(){})}  // 点下去到换好的总时长报给服务端记日志（mirror_timing）
addEventListener("load",function(){var hs=navigator.standalone&&top===window,p=location.pathname;setTimeout(function(){var n=performance.getEntriesByType&&performance.getEntriesByType("navigation")[0];if(n)fetch("/t?w=n&ms="+Math.round(n.domContentLoadedEventEnd)+"&p="+encodeURIComponent(p)+(hs?"&h="+innerWidth+"x"+innerHeight+"/"+screen.width+"x"+screen.height+"/"+Math.round(document.documentElement.getBoundingClientRect().height):""),{credentials:"same-origin"}).catch(function(){})},hs?1500:0)})  // 手机主屏打开的：等画面撑满再报，附上画面/屏幕/整页大小
var WARM={},WT=null,WP="";function cancelWarm(){clearTimeout(WT);WT=null;WP=""}
function warm(a,fast){var p=a.dataset.pid;if(!fast&&p===WP)return;cancelWarm();if(!p||p===P||Date.now()-(WARM[p]||0)<8000)return;WP=p;
var run=function(){cancelWarm();if(p===P)return;var at=Date.now();WARM[p]=at;
var h=hd();if(h["X-Part-NoNav"]){if(PT[p]&&at-PT[p]<8000)return;h["X-Part-Warm"]="1";fetch("/s/"+encodeURIComponent(p)+"?part=main",{credentials:"same-origin",headers:h}).then(function(r){if(!r.ok)throw 0;return r.json()}).then(pcPut).catch(function(){if(WARM[p]===at)delete WARM[p]});return}  // 悬停/按下直接把首包取进浏览器缓存，点下去就能秒显
fetch("/s/"+encodeURIComponent(p)+"/m?warm=1",{credentials:"same-origin"}).then(function(r){if(!r.ok)throw 0}).catch(function(){if(WARM[p]===at)delete WARM[p]})};
if(fast)run();else WT=setTimeout(run,50)}
if(sl){["mouseover","touchstart"].forEach(function(k){sl.addEventListener(k,function(e){var a=e.target.closest&&e.target.closest("a");if(a)warm(a)},{passive:true})});
sl.addEventListener("pointerdown",function(e){if(e.button||e.pointerType!=="mouse")return;var a=e.target.closest&&e.target.closest("a");if(a)warm(a,true)},{passive:true});
sl.addEventListener("mouseout",function(e){var a=e.target.closest&&e.target.closest("a");if(!a||!a.contains(e.relatedTarget))cancelWarm()});
["mouseleave","touchend","touchmove","touchcancel"].forEach(function(k){sl.addEventListener(k,cancelWarm,{passive:true})})}
if(sl)sl.addEventListener("click",function(e){cancelWarm();if(e.metaKey||e.ctrlKey||e.shiftKey||e.button)return;
var c=e.target.closest&&e.target.closest(".subw[data-sub]");if(c){e.preventDefault();var sid=c.dataset.sub;if(!sid)return;if(sid===P){sheet(false);return}go("/s/"+encodeURIComponent(sid),true,c.closest?c.closest("a[data-pid]"):null);return}
var a=e.target.closest&&e.target.closest("a");if(!a||a.classList.contains("dl"))return;
e.preventDefault();if(a.dataset.pid===P){sheet(false);return}go(a.getAttribute("href"),true,a)});
window.addEventListener("popstate",function(){go(location.pathname+location.search,false,null)});
hooks.push(function(d){if(!window.__tnSleepSync)return;if(d&&d.sleep)window.__tnSleepSync(d.sleep);else if(d&&d.status==="在跑"&&P)window.__tnSleepSync({pane:P,suggested:false,sleeping:false})});
window.__tnPoll=function(){if(typeof poll==="function")poll()};
hooks.push(function(d){var s=$("subs");if(!s||!d.subs&&d.subs!==null)return;s.hidden=!d.subs;if(d.subs){$("subpill").textContent=d.subs.pill;$("sslist").innerHTML=d.subs.list}});
document.addEventListener("click",function(e){if(e.target.closest&&e.target.closest("#subpill"))document.body.classList.add("sub")});
hooks.push(function(d){var a=$("act"),s=$("stop"),m=$("cfm"),w=gap()<=80,canStop=f&&f.dataset.codex==="1"?d.can_stop===true:d.status==="在跑";if(s)s.hidden=!canStop;if(m&&!canStop)m.hidden=true;
if(!a)return;var x=d.act;a.hidden=!x;if(x){a.querySelector(".ak").textContent=x.k;var v=a.querySelector(".av");v.textContent=x.v;v.hidden=!x.v}
if(w)down(false)});
mounts.push(function(){var s=$("stop"),m=$("cfm");if(!s||!m)return;var bs=m.querySelectorAll(".ab");
s.addEventListener("click",function(){m.hidden=!m.hidden;if(!m.hidden)down(true)});bs[0].onclick=function(){m.hidden=true};
bs[1].onclick=stopCurrent});
function stopCurrent(){var m=$("cfm"),bs=m&&m.querySelectorAll(".ab"),p0=P;if(!bs||bs.length<2||!ap||bs[1].disabled)return;
if(f&&f.dataset.codex==="1"&&f.dataset.canStop!=="1")return;bs[0].disabled=bs[1].disabled=true;note.textContent="发送中…";
fetch("/s/"+encodeURIComponent(p0)+"/stop",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":ap.dataset.tok},body:"{}"})
.then(function(r){return r.text()}).then(function(x){if(p0===P)note.textContent=x}).catch(function(){if(p0===P)note.textContent="无法确认停止结果，请查看会话"})
.then(function(){bs[0].disabled=bs[1].disabled=false;m.hidden=true;if(p0===P){poll();setTimeout(poll,1500)}})}
var vv=window.visualViewport;
var composerWidth=window.innerWidth,composerLimit=0;
var composerQuery="(max-width:600px),(pointer:coarse) and (max-width:899px)",composerMobile=matchMedia(composerQuery).matches;
function fitComposer(keyboard){
var mobile=matchMedia(composerQuery).matches,wasMobile=composerMobile;
var limit=keyboard&&mobile?Math.floor(vv.height*.4):0;
if(limit===composerLimit&&composerWidth===window.innerWidth&&mobile===wasMobile)return;
composerMobile=mobile;
var previous=composerLimit;composerLimit=limit;composerWidth=window.innerWidth;
if(limit)document.body.style.setProperty("--composer-limit",limit+"px");
else if(previous)document.body.style.removeProperty("--composer-limit");
if(!t||!t.value||(!mobile&&!wasMobile))return;
grow();
if(t!==document.activeElement||t.scrollHeight<=t.clientHeight)return;
var caret=t.selectionDirection==="backward"?t.selectionStart:t.selectionEnd;
if(caret===0)t.scrollTop=0;else if(caret===t.value.length)t.scrollTop=t.scrollHeight;else caReveal(t,caret)}
function fit(){var b=document.body,a=document.activeElement,ed=a&&/^(TEXTAREA|INPUT)$/.test(a.tagName),was=gap()<=80,
kb=!!(vv&&ed&&(vv.scale||1)<1.2&&window.innerHeight-vv.height>120);b.classList.toggle("kb",kb);
if(kb){b.style.height=vv.height+"px";b.style.top=vv.offsetTop+"px";window.scrollTo(0,0)}else{b.style.height="";b.style.top=""}fitComposer(kb);if(was)down(false)}
function unkb(){var b=document.body,was=gap()<=80;b.classList.remove("kb");b.style.height="";b.style.top="";
if(window.scrollY)window.scrollTo(0,0);fitComposer(false);if(was)down(false)}
if(vv){vv.addEventListener("resize",fit);vv.addEventListener("scroll",fit)}
if(vv&&matchMedia("(pointer:coarse)").matches){var KT=[];function clr(){KT.forEach(clearTimeout);KT.length=0}
document.addEventListener("focusout",function(e){var t=e.target.tagName;if(!/^(TEXTAREA|INPUT)$/.test(t))return;
clr();[50,300,800].forEach(function(ms){KT.push(setTimeout(function(){var a=document.activeElement;
if(!a||!/^(TEXTAREA|INPUT)$/.test(a.tagName))unkb()},ms))})});
document.addEventListener("focusin",function(){clr()})}""".replace("__LISTDOC__", json.dumps(LIST_DOC, ensure_ascii=False)).replace("__BACKBTN__", json.dumps(mirror_nav.back("/s"), ensure_ascii=False))
