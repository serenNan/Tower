"""mirror_ui_chat.py — 对话页前端的交互部分：左栏列表刷新、等确认卡片、乐观发送气泡。
EXT_JS 并进 mirror_sessions_ui.JS 的闭包（共用 c / P / down / poll / grow 等变量）；无外部资源。"""

import tower_app.features.web.chat.mirror_ui_queue_take as queue_take
from tower_app.features.web.chat.mirror_ui_send_store import STORE_JS
from tower_app.features.web.chat.mirror_ui_send_post import POST_JS
from tower_app.features.web.chat.mirror_ui_send_state import SEND_JS, SEND_CSS
from tower_app.features.web.chat.mirror_srcpill import SRC_JS

CSS_EXT = """.side h3.ask{color:var(--wait)}
.pend{opacity:.62}.pst{font-size:12px;color:var(--mute);text-align:right;margin-top:4px}.pend.err{opacity:1;background:var(--acc-soft);box-shadow:inset 0 0 0 1px var(--old)}
.pend.err .pst{color:var(--old)}.pend .in{white-space:pre-wrap}
.fixatt{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}.fixatt .retry{margin-left:0}.retry{margin-left:8px;min-height:30px;padding:0 12px;border:0;border-radius:999px;background:var(--old);color:var(--old-fg,#fff);font-size:13px;font-weight:600}
.appr:empty{display:none}"""

EXT_JS = """
var sl=$("sidelist"),lastSide="",ap=null,apDone=null,apOwn={},note=null,f=null,t=null;
function filt(){hubFilter()}
function mark(){if(!sl)return;Array.prototype.forEach.call(sl.querySelectorAll("a"),function(a){a.classList.toggle("sel",a.dataset.pid===P)});Array.prototype.forEach.call(sl.querySelectorAll(".subw"),function(w){var on=w.dataset.sub===P;w.classList.toggle("subsel",on);if(on)w.setAttribute("aria-current","true");else if(w.removeAttribute)w.removeAttribute("aria-current")})}
var sideSeen="";
function sideSync(){var t=sl&&sl.querySelector("a.sel,.subw.subsel"),a=t?(t.closest?t.closest("a[data-pid]")||t:t):null;if(!a||sideSeen===P)return;sideSeen=P;sideReveal(a)}  // 每个会话只放行一次：执行者行要等 feed 里的新左栏才有，到了再补
hooks.push(function(d){if(d.side==null||d.side===lastSide||Date.now()<pdU)return;lastSide=d.side;if(sl){sideSet(d.side);sideSync()}});
function choose(n){pick({n:n})}
function pick(body){Array.prototype.forEach.call(ap.querySelectorAll("button,textarea"),function(b){b.disabled=true});note.textContent="发送中…";var p0=P,k0=ap.dataset.k,a0=JSON.parse(k0||"{}");
if(a0.approval_token)body=Object.assign({},body,{approval_token:a0.approval_token});
fetch("/s/"+encodeURIComponent(P)+"/choose",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":ap.dataset.tok},
body:JSON.stringify(body)}).then(function(r){return r.text().then(function(x){return[r.ok,x]})}).then(function(a){if(a[0]&&apOwn.k===p0+"|"+(a0.id||a0.q))apOwn={};if(p0!==P)return;note.textContent=a[1];
if(a[0]&&(a0.approval_token||a0.review||body.multi||body.answers)){apDone={pane:p0,key:k0,id:a0.id,approval_token:a0.approval_token};appr(null)}else ap.dataset.k="";poll();setTimeout(poll,1500)})
.catch(function(){note.textContent="发送失败，网络不通";ap.dataset.k="";poll()})}
hooks.push(function(d){var k=d.appr?JSON.stringify(d.appr):"",same=apDone&&(apDone.approval_token?d.appr&&d.appr.approval_token===apDone.approval_token:apDone.key===k||(apDone.id&&d.appr&&apDone.id===d.appr.id));if(apDone&&apDone.pane===P&&same){appr(null);return}apDone=null;appr(d.appr)});
function norm(s){return s.replace(/\\s+/g," ").trim().slice(0,200)}
function swap(m){return false}  // pending仅由带身份/cursor的完整内容关联收口
function mine(){return Array.prototype.map.call(c.querySelectorAll(".me:not(.pend)"),function(x){return x.dataset.id})}
function dedupe(b,old){if(b._sc)return;if(b._es&&b._es.b!==b)return;var o=c.querySelectorAll(".me:not(.pend)");for(var i=0;i<o.length;i++)if(o[i].dataset.raw===b.dataset.raw&&old.indexOf(o[i].dataset.id)<0&&(!o[i]._es||o[i]._es===b._es)){esMove(b,o[i]);b.remove();return}}
function dk(){return scDraftKey(P)}
function ready(){if(f)f.querySelector("button[type=submit]").disabled=esBusy||f.dataset.canSend==="0"||(!t.value.trim()&&!atts.length&&!(typeof pdCount==="function"&&pdCount()))}
var growH=0,growBase=0;
// 量高度要先收回一行再长高，对话会被顶上去、最新一句被挡住：原本在底部附近的（口径同本页收新消息）贴到底，翻历史的原地不动。
// 清空时（刚发送）不插手，免得打断滚到自己那条。
function grow(){if(!t||!t.value||!c)return growFit();
var top=c.scrollTop,g=c.scrollHeight-top-c.clientHeight;growFit();
var to=g<=(c.closest?.('html.mac-session-float')?1:80)?c.scrollHeight-c.clientHeight:top;if(Math.abs(c.scrollTop-to)>=1)c.scrollTop=to}
function growFit(){if(!t)return;if(!growBase)growBase=Math.max(44,t.clientHeight||44);
var mobile=typeof matchMedia==="function"&&matchMedia("(max-width:600px),(pointer:coarse) and (max-width:899px)").matches;
var explicitBreak=mobile&&t.value.includes("\\n");
if(!explicitBreak&&t.form&&t.form.classList.contains("multi")){t.form.classList.remove("multi");t.style.height="";growH=0}
if(!t.value){if(growH){t.style.height="";growH=0}ready();return}
if(mobile&&t.form){if(growH){t.style.height="";growH=0}
if(explicitBreak||t.scrollHeight>t.clientHeight+1){t.form.classList.add("multi");growH=t.scrollHeight;t.style.height=growH+"px"}
ready();return}
if(!growH){var sh=t.scrollHeight;if(sh>t.clientHeight&&sh>growBase){t.style.height=sh+"px";growH=sh}}else{t.style.height="auto";var nh=t.scrollHeight;if(nh<=growBase){t.style.height="";growH=0}else{t.style.height=nh+"px";growH=nh}}ready()}
function cxUnknown(p,set){try{var k="mirror-send-unknown:"+p;if(set!==undefined){set?sessionStorage.setItem(k,"1"):sessionStorage.removeItem(k)}return !!sessionStorage.getItem(k)}catch(e){return false}}
var cxUnknownText="发送结果未知，可能已送达，请查看会话，勿直接重发";
function cxSendState(d){if(!f||f.dataset.codex!=="1")return;
if(d.can_send!==undefined)f.dataset.canSend=d.can_send===true?"1":"0";
if(d.can_stop!==undefined)f.dataset.canStop=d.can_stop===true?"1":"0";
if(d.can_attach!==undefined)f.dataset.canAttach=d.can_attach===true?"1":"0";
if(d.send_mode!==undefined)f.dataset.sendMode=d.send_mode||"";
if(d.send_reason!==undefined)f.dataset.sendReason=d.send_reason||"";
var plus=$("plus");if(plus)plus.hidden=plus.disabled=f.dataset.canAttach!=="1";
if(t)t.placeholder=f.dataset.sendMode==="append"?"追加给这个会话…（回车发送，Shift+回车换行）":"回复这个会话…（回车发送，Shift+回车换行）";
if(note)note.textContent=cxUnknown(P)?cxUnknownText:f.dataset.canSend==="0"?(f.dataset.sendReason||"暂时不能发送"):"";ready()}
hooks.push(cxSendState);
function sendText(v,it){if(f&&f.dataset.canSend==="0"){note.textContent=f.dataset.sendReason||"暂时不能发送";return Promise.resolve(false)}if(esBusy){note.textContent="正在确认打断，请稍后发送";return Promise.resolve(false)}var record=scReserve(v,it);if(!record)return Promise.resolve(false);if(f&&f.dataset.codex==="1")cxUnknown(P,false);var h=c.querySelector(".hint");if(h)h.remove();
if(typeof inH!=="undefined"){delete inH[P];inHi=-1}
var b=document.createElement("div");b.className="b me pend";b._sc=record;b.dataset.sendId=record.id;b.dataset.raw=norm(v);b.innerHTML='<div class="in"></div><div class="pst"></div>';
srcFill(b.firstChild,v);if(it.length){var pf=document.createElement("div");pf.className="pf";pf.textContent="附件："+it.map(function(a){return a.f.name}).join("、");b.insertBefore(pf,b.lastChild);if(!v)b.firstChild.remove()}
c.appendChild(b);down(true);post(b,v,it);b._sent.scProtected=true;return b._sent}
function apMark(on){var m=$("main");if(m&&m.classList)m.classList.toggle("appr-on",on)}  // 样式认这个类名让位，不用 :has() 去找
mounts.push(function(){ap=$("appr");apMark(false);note=$("saymsg");f=$("say");t=$("txt");mark();sideSync();lastSide="";if(!f)return;
cxSendState({});
try{t.value=sessionStorage.getItem(dk())||""}catch(e){scWarn("当前草稿读取失败，请先复制输入内容，暂停无保护发送")}growH=0;growBase=0;grow();
t.addEventListener("input",function(){grow();try{t.value?sessionStorage.setItem(dk(),t.value):sessionStorage.removeItem(dk())}catch(e){scWarn("草稿存储失败；输入保留，请先复制，暂停发送")}});
if(!matchMedia("(min-width:600px)").matches)t.placeholder="回复这个会话…";
// 首次/切会话聚焦统一走 BF_JS，触屏、选区和其他编辑控件使用同一套保护。
if(/[?&]focus=1/.test(location.search)){try{history.replaceState(null,"",location.pathname)}catch(e){}}
t.addEventListener("keydown",function(e){if(e.key!=="Enter"||e.shiftKey||e.isComposing||e.keyCode===229)return;e.preventDefault();ready();f.requestSubmit()});
f.addEventListener("submit",function(e){e.preventDefault();if(f.dataset.canSend==="0"){note.textContent=f.dataset.sendReason||"暂时不能发送";return}
if(typeof window.tnHubTargetSubmit==="function"&&(t.value.trim()||atts.length)&&window.tnHubTargetSubmit(t.value,atts.slice(),function(){take();t.value="";try{sessionStorage.removeItem(dk())}catch(x){}grow();if(typeof historyEditFinish==="function")historyEditFinish(false)}))return;
var pd=typeof pdPick==="function"?pdPick():[],v=pd.length?pdCompose(pd,t.value):t.value;if(!v.trim()&&!atts.length)return;
var topic=scTopic();if(topic){if(topic.identity!==scIdentity()){note.textContent="助手已切换，请返回重新打开";return}
if(topic.reference&&!v.startsWith(topic.reference+"\\n"))v=topic.reference+"\\n"+v}
var it=atts.slice(),sent=sendText(v,it);
if(!sent.scProtected)return;if(pd.length)pdSent(pd);take();t.value="";try{sessionStorage.removeItem(dk())}catch(x){scWarn("新草稿存储异常；发送原文仍在待确认卡")};grow();if(typeof historyEditFinish==='function')historyEditFinish(false)});scFeed({})});"""

CSS_EXT += SEND_CSS + queue_take.CSS
EXT_JS = STORE_JS + POST_JS + EXT_JS + SEND_JS + queue_take.JS + SRC_JS  # SRC_JS：乐观气泡 srcFill 就在发送链路里，跟着 EXT_JS 走
