"""mirror_ui_palette.py — 各页共用的 ⌘P / Ctrl+P 命令面板（会话 / 快捷操作 / 功能页 / 产物与讲解页）。
只在打开时取一次只读索引，关窗立即释放；会话跳转优先走无刷新秒切（towerReminderNavigate）。"""

PALETTE_CSS = """.tnp[hidden]{display:none!important}
html:has(>body>.tnp:not([hidden]))>tower-voice{visibility:hidden}
.tnp{position:fixed;inset:0;z-index:2147483200;display:flex;align-items:flex-start;justify-content:center;padding:min(11vh,92px) 16px 16px;background:rgba(0,0,0,.38);backdrop-filter:blur(2px);-webkit-backdrop-filter:blur(2px);color:var(--fg);font:var(--fz)/1.5 var(--sans)}
.tnp-box{width:min(640px,100%);max-height:min(76vh,620px);max-height:min(76dvh,620px);display:flex;flex-direction:column;background:color-mix(in srgb,var(--bg) 90%,transparent);backdrop-filter:blur(20px) saturate(1.4);-webkit-backdrop-filter:blur(20px) saturate(1.4);border:1px solid var(--line);border-radius:var(--r-lg);box-shadow:0 18px 50px rgba(0,0,0,.28);overflow:hidden}
.tnp-hd{flex:none;display:flex;align-items:center;gap:8px;padding:0 12px 0 14px;border-bottom:1px solid var(--line)}
.tnp-ic{flex:none;width:16px;height:16px;color:var(--mute);fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.tnp .tnp-q{flex:1;min-width:0;min-height:48px;box-sizing:border-box;padding:12px 2px;border:0;border-radius:0;background:transparent;color:var(--fg);font:inherit;outline:none}
.tnp-q::placeholder{color:var(--mute)}
.tnp-clr{flex:none;display:inline-flex;align-items:center;justify-content:center;min-width:30px;height:30px;padding:0;border:0;border-radius:8px;background:transparent;color:var(--mute);font:500 18px/1 var(--sans);cursor:pointer}
.tnp-clr:hover{background:var(--sel);color:var(--fg)}.tnp-clr[hidden]{display:none}
.tnp-esc{flex:none;padding:2px 6px;border:1px solid var(--line);border-radius:6px;background:var(--sunk);color:var(--mute);font:500 11px/1.3 var(--mono)}
.tnp-tabs{flex:none;display:flex;align-items:center;gap:6px;padding:7px 12px;border-bottom:1px solid var(--line);overflow-x:auto;scrollbar-width:none;background:color-mix(in srgb,var(--sunk) 55%,transparent)}
.tnp-tabs::-webkit-scrollbar{display:none}
.tnp .tnp-tab{flex:none;display:inline-flex;align-items:center;gap:5px;min-height:30px;padding:0 11px;border:1px solid transparent;border-radius:8px;background:transparent;color:var(--mute);font:500 var(--fz-s)/1 var(--sans);cursor:pointer;white-space:nowrap}
.tnp .tnp-tab:hover{background:var(--sel);color:var(--fg)}
.tnp .tnp-tab[aria-selected=true]{background:var(--fg);color:var(--bg);font-weight:600}
.tnp .tnp-tab[aria-selected=true] b{color:inherit;opacity:.78}
.tnp-tab b{font:500 11px/1 var(--sans);opacity:.72}
.tnp-sub{flex:none;display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:6px 12px;border-bottom:1px solid var(--line);background:var(--bg)}
.tnp-sub[hidden]{display:none}
.tnp-fg{display:inline-flex;align-items:center;gap:4px}
.tnp .tnp-pill{min-height:26px;padding:0 9px;border:1px solid var(--line);border-radius:7px;background:transparent;color:var(--mute);font:500 12px/1 var(--sans);cursor:pointer;white-space:nowrap}
.tnp .tnp-pill:hover{background:var(--sel);color:var(--fg)}
.tnp .tnp-pill[aria-pressed=true]{background:color-mix(in srgb,var(--you) 14%,transparent);border-color:color-mix(in srgb,var(--you) 45%,var(--line));color:var(--you);font-weight:600}
.tnp-list{flex:1;min-height:0;overflow-y:auto;overscroll-behavior:contain;margin:0;padding:6px;list-style:none}
.tnp-grp{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px 10px 4px;font-size:11px;font-weight:600;letter-spacing:.03em;color:var(--mute);user-select:none}
.tnp-more{border:0;background:transparent;color:var(--you);font:500 12px/1.2 var(--sans);padding:2px 6px;border-radius:6px;cursor:pointer}
.tnp-more:hover{background:color-mix(in srgb,var(--you) 12%,transparent)}
.tnp-grp:first-child{padding-top:4px}
.tnp .tnp-row{display:flex;align-items:center;gap:10px;min-height:44px;padding:8px 10px;border-radius:var(--r-sm);color:var(--fg);text-decoration:none;cursor:pointer}
.tnp .tnp-row.is-msg{align-items:flex-start}
.tnp-row[aria-selected=true],.tnp-row:hover{background:var(--sel)}
.tnp-dot{flex:none;width:8px;height:8px;margin:0 4px;border-radius:50%}
.tnp-ico{flex:none;width:26px;height:26px;border-radius:7px;display:inline-flex;align-items:center;justify-content:center;background:var(--sunk);color:var(--mute)}
.tnp-ico svg{width:14px;height:14px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.tnp-row[aria-selected=true] .tnp-ico{background:var(--card);color:var(--fg)}
.tnp-tag{flex:none;padding:2px 6px;border-radius:5px;font-size:11px;font-weight:600;line-height:1.4;background:var(--sunk);color:var(--mute)}
.tnp-tag[data-k=doc]{background:color-mix(in srgb,var(--ask) 15%,transparent);color:var(--ask)}
.tnp-tag[data-k=art]{background:color-mix(in srgb,var(--done) 15%,transparent);color:var(--done)}
.tnp-tag[data-k=park]{background:color-mix(in srgb,var(--ask) 15%,transparent);color:var(--ask)}
.tnp-tag[data-k=me]{background:color-mix(in srgb,var(--you) 15%,transparent);color:var(--you)}
.tnp-tag[data-k=ai]{background:color-mix(in srgb,var(--done) 15%,transparent);color:var(--done)}
.tnp-main{flex:1;min-width:0;display:flex;align-items:baseline;gap:2px;flex-wrap:wrap}
.tnp-main.is-msg{flex-direction:column;align-items:stretch;gap:3px}
.tnp-mhd{display:flex;align-items:center;gap:6px;min-width:0}
.tnp-snip{font-size:var(--fz-s);color:var(--mute);line-height:1.45;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.tnp-name{min-width:0;overflow-wrap:anywhere}.tnp-company{color:var(--mute);font-size:var(--fz-s)}
.tnp-meta{flex:none;margin-left:auto;padding-left:8px;color:var(--mute);font-size:11px;white-space:nowrap}
.tnp-hi{background:color-mix(in srgb,var(--you) 22%,transparent);color:var(--fg);border-radius:3px;padding:0 1px}
.tnp-msg{padding:18px 10px;text-align:center;color:var(--mute)}
.tnp-foot{flex:none;display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px 14px;border-top:1px solid var(--line);color:var(--mute);font-size:var(--fz-s);background:color-mix(in srgb,var(--sunk) 50%,transparent)}
@media (max-width:600px){
.tnp{padding:calc(10px + env(safe-area-inset-top)) 10px 10px}
.tnp-box{max-height:calc(86dvh - env(safe-area-inset-top))}
.tnp-tabs{gap:4px;padding:6px 8px}
.tnp .tnp-tab{min-height:40px;padding:0 8px;gap:3px;font-size:12px}
.tnp .tnp-pill{min-height:40px;padding:0 10px}
.tnp-clr{min-width:40px;height:40px}
.tnp-esc,.tnp-meta,.tnp-keys{display:none}}"""

PALETTE_JS = r"""<script>(function(){if(window.tnPalette)return;
var box=null,q=null,clr=null,tabs=null,subBar=null,list=null,footR=null,all=[],items=[],ix=0,cat="all",focus=null,ticket=0,EMB=self!==top,CAP=80,REC_K="tn-palette-rec",REC_MAX=6;
var msgScope="all",msgRole="all",msgHits=[],msgTotal=0,msgBusy=false,msgOff=false,msgDeb=0,msgTick=0,msgCtrl=null,msgLastKey="";
var CATS=[["all","全部"],["sess","会话"],["act","操作"],["nav","页面"],["doc","文档"],["msg","内容"]];
var IC={
  search:"M21 21l-4.35-4.35M11 19a8 8 0 1 1 0-16 8 8 0 0 1 0 16z",
  park:"M21 8v13H3V8M1 3h22v5H1zM10 12h4",
  moon:"M21 12.79A9 9 0 1 1 11.21 3a7 7 0 0 0 9.79 9.79z",
  sun:"M12 3v2M12 19v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M3 12h2M19 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z",
  auto:"M12 3a9 9 0 1 0 0 18V3z",
  chat:"M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z",
  plus:"M12 5v14M5 12h14",
  set:"M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.08a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.08a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z",
  page:"M4 6h16M4 12h16M4 18h10",
  web:"M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zM2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z",
  toc:"M4 6h16M4 12h10M4 18h14"
};
function open(){return box&&!box.hidden}
function cancelMsg(){clearTimeout(msgDeb);msgDeb=0;msgTick++;if(msgCtrl){try{msgCtrl.abort()}catch(e){}msgCtrl=null}msgBusy=false}
function shut(){if(!open())return;box.hidden=true;ticket++;cancelMsg();msgHits=[];msgTotal=0;msgLastKey="";all=[];items=[];ix=0;if(list)list.innerHTML="";if(focus&&focus.isConnected)focus.focus()}
function readRec(){try{var a=JSON.parse(localStorage.getItem(REC_K)||"[]");return Array.isArray(a)?a.slice(0,REC_MAX):[]}catch(e){return[]}}
function saveRec(k){if(!k)return;var a=readRec().filter(function(x){return x!==k});a.unshift(k);try{localStorage.setItem(REC_K,JSON.stringify(a.slice(0,REC_MAX)))}catch(e){}}
function itemKey(s){return s.kind==="msg"?"m:"+(s.src==="park"?s.park_id:(s.pane+":"+s.bid)):s.kind==="sess"?"s:"+s.pane:s.kind==="doc"?"d:"+s.key:s.kind==="art"?"r:"+s.artId:s.kind==="nav"?"n:"+s.url:"a:"+s.actId}
function svgPath(d){return '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="'+d+'"/></svg>'}
function mk(){if(box)return;box=document.createElement("div");box.className="tnp";box.hidden=true;
box.innerHTML='<section class="tnp-box" role="dialog" aria-modal="true" aria-label="命令面板"><div class="tnp-hd"><svg class="tnp-ic" viewBox="0 0 24 24" aria-hidden="true"><path d="'+IC.search+'"/></svg><input class="tnp-q" role="combobox" aria-label="搜索会话、聊天内容、快捷操作、功能页或讲解页" aria-autocomplete="list" aria-expanded="true" aria-controls="tnpList" placeholder="搜索会话、聊天内容、操作或讲解页…" autocomplete="off" spellcheck="false"><button type="button" class="tnp-clr" aria-label="清空搜索" hidden>×</button><kbd class="tnp-esc">Esc</kbd></div><div class="tnp-tabs" role="tablist" aria-label="分类筛选"></div><div class="tnp-sub" hidden><div class="tnp-fg" data-fg="scope"><button type="button" class="tnp-pill" data-ms="all" aria-pressed="true">活跃+停放</button><button type="button" class="tnp-pill" data-ms="live" aria-pressed="false">仅活跃</button><button type="button" class="tnp-pill" data-ms="park" aria-pressed="false">仅停放</button></div><div class="tnp-fg" data-fg="role"><button type="button" class="tnp-pill" data-mr="all" aria-pressed="true">全部人</button><button type="button" class="tnp-pill" data-mr="me" aria-pressed="false">我说</button><button type="button" class="tnp-pill" data-mr="ai" aria-pressed="false">助手</button></div></div><ul class="tnp-list" id="tnpList" role="listbox" aria-label="命令与跳转结果"></ul><div class="tnp-foot"><span class="tnp-keys">↑ ↓ 选择 · Tab 切类 · Enter 执行 · Esc 关闭</span><span class="tnp-cnt"></span></div></section>';
document.body.appendChild(box);q=box.querySelector(".tnp-q");clr=box.querySelector(".tnp-clr");tabs=box.querySelector(".tnp-tabs");subBar=box.querySelector(".tnp-sub");list=box.querySelector(".tnp-list");footR=box.querySelector(".tnp-cnt");
q.addEventListener("input",function(){filter();scheduleMsg()});
if(clr)clr.addEventListener("click",function(){q.value="";cancelMsg();msgHits=[];msgTotal=0;msgLastKey="";filter();q.focus()});
if(tabs)tabs.addEventListener("click",function(e){var b=e.target&&e.target.closest?e.target.closest(".tnp-tab"):null;if(!b)return;cat=b.dataset.cat||"all";filter();scheduleMsg();q.focus()});
if(subBar)subBar.addEventListener("click",function(e){var b=e.target&&e.target.closest?e.target.closest(".tnp-pill"):null;if(!b)return;
if(b.dataset.ms)msgScope=b.dataset.ms;if(b.dataset.mr)msgRole=b.dataset.mr;
syncSubBar();msgLastKey="";scheduleMsg(true);q.focus()});
box.addEventListener("click",function(e){if(e.target===box)shut()})}
function syncSubBar(){if(!subBar)return;subBar.hidden=cat!=="msg";
if(subBar.querySelectorAll){Array.prototype.forEach.call(subBar.querySelectorAll("[data-ms]"),function(b){b.setAttribute("aria-pressed",b.dataset.ms===msgScope?"true":"false")});
Array.prototype.forEach.call(subBar.querySelectorAll("[data-mr]"),function(b){b.setAttribute("aria-pressed",b.dataset.mr===msgRole?"true":"false")})}}
function scheduleMsg(immediate){clearTimeout(msgDeb);msgDeb=0;var raw=q?q.value.trim():"";
if(!raw||msgOff||(cat!=="all"&&cat!=="msg")){if(!raw){cancelMsg();msgHits=[];msgTotal=0;msgLastKey=""}return}
var sc=cat==="msg"?msgScope:"all",rl=cat==="msg"?msgRole:"all",key=raw+"\t"+sc+"\t"+rl;
if(key===msgLastKey&&!msgBusy)return;
var run=function(){if(!open())return;var tk=++msgTick;if(msgCtrl){try{msgCtrl.abort()}catch(e){}msgCtrl=null}
var ctrl=typeof AbortController==="function"?new AbortController():null;msgCtrl=ctrl;msgBusy=true;msgLastKey=key;
if(cat==="msg")paint();
var u="/chat-search/all?q="+encodeURIComponent(raw)+"&scope="+encodeURIComponent(sc)+"&role="+encodeURIComponent(rl);
fetch(u,{credentials:"same-origin",cache:"no-store",signal:ctrl?ctrl.signal:undefined}).then(function(r){
if(r.status===404){msgOff=true;return null}if(!r.ok)return null;return r.json().catch(function(){return null})
}).then(function(d){if(tk!==msgTick||!open())return;msgCtrl=null;msgBusy=false;
if(!d||!d.ok){msgHits=[];msgTotal=0;filter();return}
msgTotal=Number(d.total||0)||0;
msgHits=(Array.isArray(d.hits)?d.hits:[]).map(function(h){return{kind:"msg",src:h.kind==="park"?"park":"live",pane:h.pane||"",park_id:h.park_id||"",id:h.task_id,title:h.title||"",company:h.company||"",role:h.role||"",time:h.time||"",bid:h.bid||"",snippet:h.snippet||""}});
filter()}).catch(function(err){if(tk!==msgTick||!open())return;msgCtrl=null;msgBusy=false;if(!(err&&err.name==="AbortError"))filter()})};
if(immediate)run();else msgDeb=setTimeout(run,180)}
function message(text){q.removeAttribute("aria-activedescendant");list.innerHTML="";var li=document.createElement("li");li.className="tnp-msg";li.setAttribute("role","status");li.textContent=text;list.appendChild(li);if(footR)footR.textContent=""}
function wideDoc(){return !!(window.tnDocPane&&window.tnDocPane.open&&window.matchMedia&&matchMedia("(min-width:900px) and (orientation:landscape)").matches)}
function localArts(){if(!(window.tnArts&&window.tnArts.list))return[];
return window.tnArts.list().map(function(x){return{kind:"art",artId:x.id,docKey:x.kind==="doc"?x.id.slice(2):"",
title:x.title||x.path||"",sub:x.kind==="link"?(x.ext==="预览"?"预览地址":"网址"):(x.path||x.ext||""),url:x.reader_url||x.url||"#"}})}
function navItems(){var out=[],seen={};
Array.prototype.forEach.call(document.querySelectorAll(".tn a[href]"),function(a){
if(a.classList&&a.classList.contains("off"))return;
var h=a.getAttribute("href");if(!h||seen[h])return;seen[h]=1;
var sp=a.querySelector("span"),lb=((sp&&sp.textContent)||a.getAttribute("aria-label")||h).trim();
out.push({kind:"nav",url:h,title:lb,sub:h,kw:"页面 导航 page nav "+lb+" "+h})});
return out}
function actItems(){var out=[],r=document.documentElement;
if(window.tnAppearance&&window.tnAppearance.set){
var dark=r&&r.dataset&&r.dataset.theme==="dark";
out.push({kind:"act",actId:"theme-toggle",ic:dark?"sun":"moon",title:dark?"切换浅色模式":"切换深色模式",sub:dark?"当前深色":"当前浅色",kw:"主题 外观 深色 浅色 dark light theme mode",run:function(){window.tnAppearance.set(dark?"light":"dark")}});
out.push({kind:"act",actId:"theme-sys",ic:"auto",title:"外观跟随系统",sub:"自动匹配明暗",kw:"主题 外观 系统 system auto theme",run:function(){window.tnAppearance.set("system")}})}
if(window.tnChatStyle&&window.tnChatStyle.set){
var bub=r&&r.dataset&&r.dataset.chatStyle==="bubble";
out.push({kind:"act",actId:"chat-style",ic:"chat",title:bub?"切换整行对话样式":"切换气泡对话样式",sub:bub?"当前气泡靠右":"当前整行",kw:"对话 样式 气泡 整行 bubble row chat style",run:function(){window.tnChatStyle.set(bub?"row":"bubble")}})}
var ns=document.getElementById("ns-open");
if(ns)out.push({kind:"act",actId:"new-sess",ic:"plus",title:"新建会话",sub:"选择 AI 工具与项目",kw:"新建 开会话 new session create",run:function(){var b=document.getElementById("ns-open");if(b)b.click()}});
var sl=document.querySelector(".head #sleepbtn");
if(sl&&!sl.hidden&&!sl.disabled){var slTxt=(sl.textContent||sl.title||"").trim(),wake=slTxt.indexOf("唤醒")>=0;
out.push({kind:"act",actId:"sleep-cur",ic:wake?"sun":"moon",title:wake?"唤醒当前会话":"休眠当前会话",sub:"释放闲置终端内存",kw:"休眠 唤醒 内存 sleep wake",run:function(){var b=document.querySelector(".head #sleepbtn");if(b&&!b.disabled)b.click()}})}
if(typeof window.tnBrowser==="function")out.push({kind:"act",actId:"browser",ic:"web",title:"开关右侧浏览器",sub:"会话内置浏览器",kw:"浏览器 browser web",run:function(){window.tnBrowser()}});
if(typeof window.tnToc==="function")out.push({kind:"act",actId:"toc",ic:"toc",title:"展开 / 收起目录",sub:"当前讲解页目录",kw:"目录 toc outline",run:function(){window.tnToc()}});
var st=document.getElementById("tnSet");
if(st)out.push({kind:"act",actId:"settings",ic:"set",title:"打开设置",sub:"主题、快捷键与插件",kw:"设置 偏好 settings config",run:function(){var b=document.getElementById("tnSet");if(b)b.click()}});
return out}
function mergeRows(rows){var sess=[],docs=[],arts=localArts(),seen={};
arts.forEach(function(a){if(a.docKey)seen[a.docKey]=1});
(rows||[]).forEach(function(r){if(r.kind==="doc"){if(!seen[r.key])docs.push(r)}else{r.kind="sess";sess.push(r)}});
return sess.concat(actItems(),navItems(),arts,docs)}
function catOf(s){return s.kind==="art"||s.kind==="doc"?"doc":s.kind}
function pick(s){var rawQ=q?q.value.trim():"";saveRec(itemKey(s));shut();
if(s.kind==="msg"){
if(s.src==="park"){var pu="/parking?focus="+encodeURIComponent(s.park_id)+(rawQ?"&q="+encodeURIComponent(rawQ):"");
if(window.tnSide&&window.tnSide.link)window.tnSide.link(pu);else location.href=pu;return}
if(typeof window.P==="string"&&window.P===s.pane&&typeof window.tnChatSearchJump==="function"){window.tnChatSearchJump(s.bid,rawQ);return}
var mu="/s/"+encodeURIComponent(s.pane)+(s.bid?"?csid="+encodeURIComponent(s.bid)+(rawQ?"&csq="+encodeURIComponent(rawQ):""):"");
if(window.towerReminderNavigate)window.towerReminderNavigate(mu);else location.href=mu;return}
if(s.kind==="act"){if(s.run)s.run();return}
if(s.kind==="nav"){var hit=null;Array.prototype.forEach.call(document.querySelectorAll(".tn a[href]"),function(a){if(!hit&&a.getAttribute("href")===s.url)hit=a});
if(hit){hit.click();return}if(window.tnSide&&window.tnSide.link)window.tnSide.link(s.url);else location.href=s.url;return}
if(s.kind==="art"){if(window.tnArts&&window.tnArts.open)window.tnArts.open(s.artId);return}
if(s.kind==="doc"){if(wideDoc())window.tnDocPane.open(s.key,s.url,s.title);else location.href=s.reader_url||s.url;return}
if(document.activeElement&&document.activeElement.blur)document.activeElement.blur();  // 选了会话就是要去那边打字：别把光标还给打开面板前的搜索框
var u="/s/"+encodeURIComponent(s.pane);
if(window.towerReminderNavigate)window.towerReminderNavigate(u);else location.href=u}
function appendHi(el,str,toks){str=String(str||"");if(!toks.length||!str){el.textContent=str;return}
var low=str.toLowerCase(),pos=0;
while(pos<str.length){var best=-1,blen=0;
for(var i=0;i<toks.length;i++){var t=toks[i];if(!t)continue;var p=low.indexOf(t,pos);if(p>=0&&(best<0||p<best||(p===best&&t.length>blen))){best=p;blen=t.length}}
if(best<0){el.appendChild(document.createTextNode(str.slice(pos)));break}
if(best>pos)el.appendChild(document.createTextNode(str.slice(pos,best)));
var m=document.createElement("mark");m.className="tnp-hi";m.textContent=str.slice(best,best+blen);el.appendChild(m);pos=best+blen}}
function fields(s){if(s.kind==="doc")return[s.title,s.col,s.key,"讲解页 文档 doc"];
if(s.kind==="art")return[s.title,s.sub,"产物 文档 art"];
if(s.kind==="nav")return[s.title,s.sub,s.kw];
if(s.kind==="act")return[s.title,s.sub,s.kw];
return[s.id==null?"":"#"+s.id,s.title,s.company,s.status,"会话"]}
function matches(s,toks){if(!toks.length)return true;var fs=fields(s).map(function(v){return String(v||"").toLowerCase()});
return toks.every(function(tk){return fs.some(function(v){return v.indexOf(tk)>=0})})}
function paintTabs(toks){if(!tabs)return;var cnt={all:0,msg:toks.length?msgTotal:0,sess:0,act:0,nav:0,doc:0};
all.forEach(function(s){if(matches(s,toks)){cnt.all++;cnt[catOf(s)]++}});
if(toks.length)cnt.all+=msgTotal;
tabs.innerHTML="";
CATS.forEach(function(c){if(c[0]==="msg"&&msgOff)return;var b=document.createElement("button");b.type="button";b.className="tnp-tab";b.dataset.cat=c[0];
b.setAttribute("role","tab");b.setAttribute("aria-selected",cat===c[0]?"true":"false");
b.appendChild(document.createTextNode(c[1]));
var n=document.createElement("b");n.textContent=String(cnt[c[0]]);b.appendChild(n);tabs.appendChild(b)})}
function rowEl(s,i,toks){var li=document.createElement("li"),a=document.createElement("a"),main=document.createElement("span"),name=document.createElement("span"),co=document.createElement("span"),meta=document.createElement("span");
li.setAttribute("role","none");a.className="tnp-row"+(s.kind==="msg"?" is-msg":"");a.id="tnpOpt"+i;a.tabIndex=-1;
a.setAttribute("role","option");a.setAttribute("aria-selected",i===ix?"true":"false");
main.className="tnp-main"+(s.kind==="msg"?" is-msg":"");name.className="tnp-name";co.className="tnp-company";meta.className="tnp-meta";
if(s.kind==="msg"){var mico=document.createElement("span"),mhd=document.createElement("span"),snip=document.createElement("span");
mico.className="tnp-ico";mico.innerHTML=svgPath(s.src==="park"?IC.park:IC.search);
mhd.className="tnp-mhd";snip.className="tnp-snip";
var mlbl=(s.id==null?"":"#"+s.id+" ")+s.title;
a.href=s.src==="park"?"/parking?focus="+encodeURIComponent(s.park_id):"/s/"+encodeURIComponent(s.pane);
appendHi(name,mlbl,toks);mhd.appendChild(name);
if(s.src==="park"){var pt=document.createElement("span");pt.className="tnp-tag";pt.dataset.k="park";pt.textContent="已停放";mhd.appendChild(pt)}
else if(s.role){var rt=document.createElement("span");rt.className="tnp-tag";rt.dataset.k=s.role==="me"?"me":"ai";rt.textContent=s.role==="me"?"我":"助手";mhd.appendChild(rt)}
if(s.time){meta.textContent=s.time;mhd.appendChild(meta)}
appendHi(snip,s.snippet,toks);main.appendChild(mhd);main.appendChild(snip);
a.setAttribute("aria-label",(s.src==="park"?"已停放 ":"")+mlbl+" "+s.snippet);a.appendChild(mico);a.appendChild(main)}
else if(s.kind==="doc"||s.kind==="art"){var tag=document.createElement("span");tag.className="tnp-tag";tag.dataset.k=s.kind;tag.textContent=s.kind==="art"?"产物":"讲解页";
a.href=s.kind==="doc"?(s.reader_url||s.url):s.url;appendHi(name,s.title,toks);
var sub=s.kind==="doc"?(s.col?" · "+s.col:""):(s.sub?" · "+s.sub:"");if(sub)appendHi(co,sub,toks);
a.setAttribute("aria-label",tag.textContent+" "+s.title+sub);a.appendChild(tag);main.appendChild(name);if(sub)main.appendChild(co);a.appendChild(main)}
else if(s.kind==="act"||s.kind==="nav"){var ico=document.createElement("span");ico.className="tnp-ico";ico.innerHTML=svgPath(IC[s.ic||"page"]||IC.page);
a.href=s.kind==="nav"?s.url:"#";appendHi(name,s.title,toks);
if(s.sub)meta.textContent=s.sub;
a.setAttribute("aria-label",(s.kind==="act"?"操作 ":"页面 ")+s.title+(s.sub?" · "+s.sub:""));
a.appendChild(ico);main.appendChild(name);a.appendChild(main);if(s.sub)a.appendChild(meta)}
else{var dot=document.createElement("i");a.href="/s/"+encodeURIComponent(s.pane);a.title=s.status||"";
dot.className="tnp-dot";dot.style.background=s.color;dot.setAttribute("aria-hidden","true");
var lbl=(s.id==null?"":"#"+s.id+" ")+s.title,csub=" · "+(s.company||"未分公司");
appendHi(name,lbl,toks);appendHi(co,csub,toks);if(s.status)meta.textContent=s.status;
a.setAttribute("aria-label",lbl+csub+(s.status?" · "+s.status:""));
a.appendChild(dot);main.appendChild(name);main.appendChild(co);a.appendChild(main);if(s.status)a.appendChild(meta)}
a.addEventListener("click",function(e){e.preventDefault();pick(s)});li.appendChild(a);return li}
function paint(){var raw=q.value.trim(),toks=raw?raw.toLowerCase().split(/\s+/).filter(Boolean):[];
if(clr)clr.hidden=!raw;syncSubBar();paintTabs(toks);
if(cat==="msg"&&!toks.length){message("输入关键词搜索活跃与停放会话的聊天内容（空格分多词）");return}
if(cat==="msg"&&msgBusy&&!items.length){message("正在检索聊天内容…");return}
if(!items.length){message("没有匹配的结果");return}
list.innerHTML="";var shown=items.slice(0,CAP),lastG="";
shown.forEach(function(s,i){var g=s._grp||"";
if(g&&g!==lastG){var h=document.createElement("li");h.className="tnp-grp";h.setAttribute("role","presentation");
var lb=document.createElement("span");lb.textContent=g;h.appendChild(lb);
if(s._more){var mb=document.createElement("button");mb.type="button";mb.className="tnp-more";mb.textContent=s._more;
mb.addEventListener("click",function(ev){ev.stopPropagation();cat="msg";filter();scheduleMsg(true);q.focus()});h.appendChild(mb)}
list.appendChild(h);lastG=g}
list.appendChild(rowEl(s,i,toks))});
if(footR)footR.textContent=items.length+" 项";
q.setAttribute("aria-activedescendant","tnpOpt"+ix);var active=document.getElementById("tnpOpt"+ix);if(active)active.scrollIntoView({block:"nearest"})}
function grpLabel(s){return s.kind==="msg"?"聊天内容（活跃 + 停放）":s.kind==="sess"?"会话":s.kind==="act"?"快捷操作":s.kind==="nav"?"功能页面":"产物与讲解页"}
function filter(){var raw=q.value.trim(),toks=raw?raw.toLowerCase().split(/\s+/).filter(Boolean):[];
if(cat==="msg"){items=toks.length?msgHits.map(function(m){return Object.assign({},m,{_grp:"命中 "+msgTotal+" 条聊天记录"})}):[];ix=0;paint();return}
var rec=readRec(),recRank={};rec.forEach(function(k,i){recRank[k]=i});
var pool=all.filter(function(s){return (cat==="all"||catOf(s)===cat)&&matches(s,toks)});
if(!toks.length&&cat==="all"){var top=[],seen={},rest=[];
rec.forEach(function(k){if(top.length>=4)return;for(var i=0;i<pool.length;i++){if(itemKey(pool[i])===k){seen[k]=1;top.push(Object.assign({},pool[i],{_grp:"最近使用"}));break}}});
pool.forEach(function(s){if(!seen[itemKey(s)])rest.push(Object.assign({},s,{_grp:grpLabel(s)}))});
items=top.concat(rest)}
else{items=pool.map(function(s){return Object.assign({},s,{_grp:toks.length?"":grpLabel(s)})});
if(toks.length){var q0=toks[0];items.sort(function(a,b){var ta=String(a.title||"").toLowerCase(),tb=String(b.title||"").toLowerCase();
var sa=(ta.indexOf(q0)===0?0:ta.indexOf(q0)>=0?1:2)+(itemKey(a) in recRank?-.2:0);
var sb=(tb.indexOf(q0)===0?0:tb.indexOf(q0)>=0?1:2)+(itemKey(b) in recRank?-.2:0);return sa-sb});
if(cat==="all"&&msgHits.length){var moreTxt=msgTotal>5?"查看全部 "+msgTotal+" 条 →":"按活跃/停放筛选 →";
var msgBlock=msgHits.slice(0,5).map(function(m){return Object.assign({},m,{_grp:"聊天内容（活跃 + 停放）",_more:moreTxt})});
var head=items.slice(0,6),tail=items.slice(6).map(function(s){return Object.assign({},s,{_grp:"更多结果"})});
items=head.concat(msgBlock,tail)}}}
ix=0;paint()}
window.tnPalette=function(){if(EMB){parent.postMessage({type:"tn-palette"},location.origin);return}mk();if(open()){q.focus();return}
focus=document.activeElement;box.hidden=false;q.value="";cat="all";msgScope="all";msgRole="all";msgHits=[];msgTotal=0;msgBusy=false;msgLastKey="";all=[];items=[];ix=0;message("正在读取…");q.focus();var n=++ticket;
fetch("/palette/m",{credentials:"same-origin",cache:"no-store"}).then(function(r){if(!r.ok)throw Error();return r.json()}).then(function(rows){
if(n!==ticket||!open())return;all=mergeRows(rows);filter()}).catch(function(){if(n!==ticket||!open())return;
all=mergeRows([]);if(all.length){filter();if(footR)footR.textContent="会话暂不可用"}else message("无法读取索引，请关闭后重试")})};
addEventListener("keydown",function(e){if(e.isComposing||e.keyCode===229)return;
if(window.towerKeys?window.towerKeys.action(e)==='palette':(e.metaKey||e.ctrlKey)&&!e.altKey&&!e.shiftKey&&e.key.toLowerCase()==="p"){e.preventDefault();e.stopImmediatePropagation();window.tnPalette();return}
if(!open())return;var k=e.key;if(["Escape","ArrowUp","ArrowDown","Enter","Tab"].indexOf(k)<0)return;
e.preventDefault();e.stopImmediatePropagation();var lim=Math.min(items.length,CAP);
if(k==="Escape")shut();else if(k==="Tab"){var vis=CATS.filter(function(c){return !(c[0]==="msg"&&msgOff)});var ci=0;vis.forEach(function(c,idx){if(c[0]===cat)ci=idx});
cat=vis[(ci+(e.shiftKey?vis.length-1:1))%vis.length][0];filter();scheduleMsg();q.focus()}
else if(k==="Enter"){if(items[ix])pick(items[ix])}
else if(lim){ix=(ix+(k==="ArrowDown"?1:lim-1))%lim;paint()}},true);
addEventListener("message",function(e){if(e.origin!==location.origin||!e.data||e.data.type!=="tn-palette")return;
var trusted=[].some.call(document.querySelectorAll("iframe"),function(f){return e.source===f.contentWindow});if(trusted)window.tnPalette()})})()</script>"""
