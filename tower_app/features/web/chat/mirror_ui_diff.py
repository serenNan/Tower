"""mirror_ui_diff.py — 对话页前端的视图切换与单文件 diff 渲染：#main[data-view=chat|files|diff]，
.sht 覆盖层盖住聊天（宽屏右栏在时让出右栏宽度 --rw，默认 320px，可拖边线改，见 mirror_ui_railsize）；diff 换行 / 横滚切换，行号 sticky。
两种来源共用 diffBody()：聊天里点工具卡看「这次编辑」（/s/<pane>/diff/<n>，单文件、不带上下一个），
和 Git 面板（mirror_ui_git_*）的工作区 / 提交文件。右栏 rail() 也在这里拼：产物 / 任务 / 改动三个分区同屏堆叠（分区壳 secHtml 在 mirror_ui_railsec），Codex 有内容时顶上多一条「任务和改动 | Codex」页签。
DIFF_JS 并进 mirror_sessions_ui.JS 的闭包（共用 $ / P / mounts / esc / num / RAIL / TG）。"""

DIFF_CSS = r""".sht{position:absolute;inset:0;z-index:30;display:none;flex-direction:column;background:var(--bg)}
#main[data-view=files] .sht.files,#main[data-view=diff] .sht.diff{display:flex}
.sh{display:flex;align-items:center;gap:6px;min-height:46px;padding:4px 12px 4px 4px;border-bottom:1px solid var(--line)}
.sb{flex:none;min-width:44px;min-height:44px;border:0;background:none;color:var(--fg);font:300 30px/1 var(--sans);margin-top:-3px}
.sh .tt{flex:1;min-width:0;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.sh .tt small{display:block;font-weight:400;font-size:11.5px;color:var(--mute);overflow:hidden;text-overflow:ellipsis}
.seg{flex:none;display:inline-flex;padding:2px;border-radius:9px;background:var(--sunk)}.seg button{border:0;background:none;padding:6px 10px;border-radius:7px;font-size:12.5px;color:var(--mute)}
.seg button.on{background:var(--sel);color:var(--fg);font-weight:600;box-shadow:0 1px 3px rgba(0,0,0,.12)}
.fl,.dv{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;touch-action:pan-y;padding:12px}
.note{padding:0 4px 10px;font-size:12px;color:var(--mute)}
.hk{margin-bottom:12px;border:1px solid var(--line);border-radius:12px;overflow:hidden;font:12.5px/1.6 var(--mono)}
.hk .hh{padding:5px 12px;background:var(--hunk);color:var(--mute);font-size:11.5px}
.hk .sc{overflow-x:auto;-webkit-overflow-scrolling:touch;touch-action:pan-x pan-y}
.hk .r i{width:34px;position:sticky;left:0;background:inherit}
.hk .r span{flex:1;padding-right:12px;white-space:pre-wrap;overflow-wrap:anywhere}
.nowrap .hk .r span{white-space:pre;overflow-wrap:normal}.nowrap .hk .r{width:max-content;min-width:100%}
.hk .r:not(.p):not(.m){background:var(--card)}
.fnav{display:flex;gap:8px;padding:8px 12px calc(10px + env(safe-area-inset-bottom));border-top:1px solid var(--line)}
.fnav button{flex:1;min-height:44px;border:1px solid var(--line);border-radius:12px;background:var(--card);font-size:13.5px}
.rail{display:none;position:absolute;top:0;right:0;bottom:0;width:var(--rw,320px);overflow-y:auto;border-left:1px solid var(--line);background:var(--side);padding:12px}
/* 切会话时不演加载：平常零点几秒就换好了，等久了才出细条。内容已经从本机存的那份显示出来的（seen），等得更久才说 */
.main.busy::after{content:"";position:absolute;left:0;top:0;height:2px;width:35%;background:var(--run);visibility:hidden;animation:mbar .9s .8s ease-in-out infinite;z-index:40}.main.busy.seen::after{animation:mbar2 .9s 4s ease-in-out infinite}@keyframes mbar{0%{margin-left:-35%;visibility:visible}100%{margin-left:100%;visibility:visible}}@keyframes mbar2{0%{margin-left:-35%;visibility:visible}100%{margin-left:100%;visibility:visible}}  /* 两个名字：从秒显的切去没存过的，计时才会重来 */
.hint.late{visibility:hidden;animation:late 0s .8s forwards}@keyframes late{to{visibility:visible}}
.rc{border:1px solid var(--line);border-radius:16px;background:var(--card);padding:6px;margin-bottom:12px}
.rc h4{display:flex;align-items:center;justify-content:space-between;margin:6px 10px 4px;font-size:13px}.rc h4 span{color:var(--mute);font-weight:500}
@media (min-width:1100px) and (orientation:landscape){
.main{overflow-x:clip}
.rail,.rail[hidden]{display:block;transform:translateX(100%);visibility:hidden}
.main.railon{padding-right:var(--rw,320px)}.main.railon .rail{transform:none;visibility:visible}
/* 只有手动点折叠才滑（rail-go 由 mirror_ui_fold 挂上、演完摘掉）；开页面、切会话、开右侧格子时一步到位，不让对话跟着挤来挤去 */
body.rail-go .main{transition:padding-right .2s var(--soft-ease)}body.rail-go .main .sht{transition:right .2s var(--soft-ease)}
body.rail-go .rail{transition:transform .2s var(--soft-ease),visibility 0s .2s}body.rail-go .main.railon .rail{transition:transform .2s var(--soft-ease)}.main.railon .sht{right:var(--rw,320px)}
.sht.files{display:none!important}.todo,.chg{display:none!important}}
@media (prefers-reduced-motion:reduce){.main,.main .sht,.main .rail{transition:none!important}}"""

DIFF_JS = r"""
var RAIL_EXT={ime:false,work:null,renderWork:null,reset:null,load:null,wake:null,showFiles:null,onFeed:null,railHtml:null,railCount:null,railSum:null};
var DV={files:null,n:0,wrap:true,sig:"",cur:null};
function view(){var m=$("main");return m&&m.dataset.view||"chat"}
function setView(v){var m=$("main");if(m)m.dataset.view=v}
function bn(p){return p.replace(/\\/g,"/").split("/").pop()}
function dn(p){var a=p.replace(/\\/g,"/").split("/");a.pop();return a.join("/")}
var RP=false,RD1=false,DPRE=null;  // RP：刚切会话，右栏还留着上一条的内容；RD1：新会话的第一份数据到了；DPRE：切会话时跟新页一起预取的改动列表
/* 内容没变不重画；重画时留住过滤框的焦点和光标、全屏列表的滚动位置 */
function swapHtml(el,h){if(el.dataset.h===h)return;var a=document.activeElement,q=a&&a.classList&&el.contains(a)&&["tg-q","art-q"].filter(function(k){return a.classList.contains(k)})[0],pos=q?a.selectionStart:0,fl=el.querySelector(".fl"),top=fl?fl.scrollTop:0,sc={};
if(el.querySelectorAll)Array.prototype.forEach.call(el.querySelectorAll(".rsec-b"),function(b){sc[b.parentNode.dataset.sec]=b.scrollTop});  // 右栏各分区自己的滚动位置
el.innerHTML=h;el.dataset.h=h;fl=el.querySelector(".fl");if(fl)fl.scrollTop=top;
if(el.querySelectorAll)Array.prototype.forEach.call(el.querySelectorAll(".rsec-b"),function(b){var t=sc[b.parentNode.dataset.sec];if(t)b.scrollTop=t});
if(q){var n=el.querySelector("."+q);if(n){n.focus();try{n.setSelectionRange(pos,pos)}catch(e){}}}}
// 页头按上次的样子给右栏留了位置（mirror_ui_railsize.HEAD），摆出来就撤；同时记下这次开没开
var RHOLD=null;function railFree(){var d=document.documentElement;if(d&&d.dataset)delete d.dataset.railhold}
mounts.push(function(){if($("rail"))setTimeout(railFree,500);else railFree()});  // 没有右栏的会话、右栏一直没动静：预留的位置自己撤
function railHold(on){if(!RAIL())return;if(on)railFree();if(RHOLD===on)return;RHOLD=on;try{localStorage.setItem("tower-rail-on",on?"1":"0")}catch(e){}}
var RAT={};  // 分区 -> 内容开始淡入的时刻
function railKeys(r){var k={};if(r.querySelectorAll)Array.prototype.forEach.call(r.querySelectorAll(".rsec"),function(s){if(!s.querySelector(".soft-wait"))k[s.dataset.sec]=1});return k}  // 已经摆出内容的分区
function railSet(r,h,hid){var was=window.tnSoft&&r.dataset.h!==h?railKeys(r):null;swapHtml(r,h);r.hidden=hid;var m=$("main");if(m)m.classList.toggle("railon",!hid);railHold(!hid);
if(was&&!hid)Object.keys(railKeys(r)).forEach(function(k){if(!was[k])RAT[k]=Date.now();window.tnSoft(r.querySelector('.rsec[data-sec="'+k+'"]'),.25,RAT[k])})}  // railon 驱动右栏显隐和中间栏收窄；刚有内容的分区淡进来，已经在的只换字不闪
function rail(){var r=$("rail");if(!r||RAIL_EXT.ime||SECD)return;if(RP){if(!RD1)return;RP=false}var h="";if(RT==="mat"||RT==="arts")RT="work";  // 老状态里的「资料」「产物」页签已撤，落回「任务和改动」
h+=codexTabs();
if(RT==="codex"&&CXHTML){railSet(r,h+'<div class="rhalf rcx">'+CXHTML+"</div>",!RAIL());return}  // rcx：宽屏右栏是 flex+overflow:hidden，Codex 内容要放进可滚容器
var s=secHtml();  // 产物 / 任务卡（goal MCP 写，只读）/ Git 改动：三区同屏堆叠、各自折叠、可拖拽换序；没内容的分区不画
railSet(r,h+s,!(h||s)||!RAIL())}  // 三区全空且没有 Codex 页签时整栏藏起来
function loadFiles(then){var p0=P,u="/s/"+encodeURIComponent(P)+"/diff",q=DPRE&&DPRE.u===u?DPRE.q:fetch(u,{credentials:"same-origin"}).then(function(r){return r.ok?r.json():null});DPRE=null;q.then(function(d){
if(!d)return;if(p0!==P)return;DV.files=d.files;rail();if(then)then()}).catch(function(){})}
function openDiff(x){loadFiles(function(){var i=typeof x==="number"?x:DV.files.findIndex(function(f){return f.path===x}),p0=P;if(i<0||i>=DV.files.length)return;DV.n=i;
fetch("/s/"+encodeURIComponent(P)+"/diff/"+i,{credentials:"same-origin"}).then(function(r){return r.ok?r.json():null}).then(function(f){if(!f||p0!==P)return;RAIL_EXT.work=null;DV.cur=f;setView("diff");renderDiff();rail()}).catch(function(){})})}
function rowsOf(h){var o=h.os,n=h.ns,has=o||n,r=[];h.lines.forEach(function(l){var t=l[0];r.push({t:t,s:l[1],g:l[2]||[],k:0,n:has?(t==="-"?o:n):""});if(t!=="+")o++;if(t!=="-")n++});return r}
function ded(r){var m=1e9;r.forEach(function(x){if(!x.s.trim())return;var k=x.s.match(/^[ \t]*/)[0].length;if(k<m)m=k});return m===1e9||!m?r:r.map(function(x){x.s=x.s.slice(m);x.k=m;return x})}
function hl(x){var s=x.s,p=0,o="";x.g.forEach(function(g){var a=Math.max(g[0]-x.k,0),b=g[1]-x.k;if(b<=a||a<p)return;o+=esc(s.slice(p,a))+"<em>"+esc(s.slice(a,b))+"</em>";p=b});return o+esc(s.slice(p))}
/* 一个文件的 diff 正文；git=true 时是 Git 的净 diff，不带「会话里改过多次」那句说明 */
function diffBody(f,git){var hk=(f.hunks||[]).map(function(h){var rs=rowsOf(h);if(DV.wrap)rs=ded(rs);return'<div class="hk"><div class="hh">'+(h.ns?"第 "+h.ns+" 行起":"改动")+'</div><div class="sc">'+rs.map(function(r){
return'<div class="r '+(r.t==="+"?"p":r.t==="-"?"m":"")+'"><i>'+r.n+"</i><s>"+(r.t===" "?"":r.t)+"</s><span>"+hl(r)+"</span></div>"}).join("")+"</div></div>"}).join("");
var note=(f.binary?"二进制文件，不显示内容。":"")+(f.too_large?"文件太大，未完整读取。":"")+(!git&&f.hunks.length>1?"这个文件改过多次，按时间顺序列出，行号是各次改动当时的行号，不是最终的净 diff。":"")+(f.mod?"其中有你在终端手动改过的内容。":"")+(f.trunc?"太长，只显示前 400 行。":"");
if(git&&!hk&&!note)note="没有可显示的文本差异（可能只改了权限，或是空文件）。";
return(note?'<div class="note">'+note+"</div>":"")+hk}
function wrapSeg(){return'<div class="seg"><button type="button" data-wrap="1" class="'+(DV.wrap?"on":"")+'">换行</button><button type="button" data-wrap="0" class="'+(DV.wrap?"":"on")+'">横滚</button></div>'}
function renderDiff(){if(RAIL_EXT.work&&RAIL_EXT.renderWork){RAIL_EXT.renderWork();return}var s=$("shd"),f=DV.cur;if(!s||!f)return;
s.className="sht diff"+(DV.wrap?"":" nowrap");
s.innerHTML='<div class="sh"><button type="button" class="sb" data-go="chat" aria-label="返回">‹</button><div class="tt">'+esc(bn(f.path))+"<small>这次编辑 · "+esc(dn(f.path))+" · "+num(f.add,f.del)+"</small></div>"+wrapSeg()+'</div><div class="dv">'+diffBody(f)+"</div>"}
function sigChg(g){var s=g?g.n+"/"+g.add+"/"+g.del:"";if(s===DV.sig)return;DV.sig=s;if(!g){DV.files=null;rail();return}
if(view()==="diff"&&!RAIL_EXT.work)openDiff(DV.n);else if(RAIL()||view()==="files")loadFiles()}
function nav(e){var b=e.target.closest("button");if(!b)return;var d=b.dataset;
if(d.go){setView(d.go);rail()}else if(d.wrap!==undefined){DV.wrap=d.wrap==="1";renderDiff()}}
window.addEventListener("resize",function(){if(RAIL()&&RAIL_EXT.load)RAIL_EXT.load()});  // 只绑一次：mount 每次换页都会跑
mounts.push(function(){RD1=false;DV={files:null,n:0,wrap:true,sig:"",cur:null};if(RAIL_EXT.reset)RAIL_EXT.reset();setView("chat");["shf","shd","rail"].forEach(function(id){var e=$(id);if(e)e.addEventListener("click",nav)});if(RAIL()&&RAIL_EXT.load)RAIL_EXT.load();var c=$("chg");if(c)c.addEventListener("click",function(){setView("chat");if(RAIL_EXT.load)RAIL_EXT.load();rail()})});"""
