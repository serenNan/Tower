"""mirror_ui_rewind.py — 会话页 Esc：单按立即打断当前生成；400ms 双击窗口内第二下打开居中的 Rewind 浮层
（遮罩 + 居中卡片 + 右上关闭 + 可滚动历史列表 + 选中高亮），选一条 -> 回退上下文并把原话回填输入框（不自动发送）。
第二下只登记 open 意图、不重复打断；打断的异步没落定时等就绪再打开。Restore code 类仍然置灰不开放。
REW_JS 并进 mirror_sessions_ui.JS 的闭包（共用 f / t / P / note / poll / inFire / inHist / inC / inOpen / esBusy / LAST），接在 mirror_ui_esc 之后。
屏幕与历史文字一律 textContent。"""
from tower_app.features.web.chat.mirror_ui_branch import BRANCH_JS

REW_CSS = """.rwcut{display:none!important}.rwfold{padding:8px 12px;border-radius:10px;background:var(--sunk);color:var(--mute);font-size:13px;text-align:center}
.rwmask{position:fixed;inset:0;z-index:60;display:flex;align-items:center;justify-content:center;background:rgba(0,0,0,.55);padding:16px}
.rwmask[hidden]{display:none}
.rwcard{position:relative;width:min(560px,92vw);max-height:76vh;display:flex;flex-direction:column;padding:18px;background:var(--card);border:1px solid var(--line);border-radius:18px;box-shadow:0 20px 60px rgba(0,0,0,.35)}
.rwcard p{margin:0 28px 4px 0;font-weight:600}.rwcard small{display:block;color:var(--mute);margin-bottom:12px;padding-right:28px}
.rwclose{position:absolute;top:10px;right:10px;width:32px;height:32px;display:flex;align-items:center;justify-content:center;border:0;border-radius:999px;background:transparent;color:var(--mute);font:inherit;font-size:18px;cursor:pointer}
.rwclose:hover,.rwclose:focus-visible{background:var(--sunk);color:inherit;outline:none}
.rwlist{display:flex;flex-direction:column;gap:6px;overflow-y:auto;min-height:0;margin-bottom:10px;padding-right:2px}
.rwi{display:block;width:100%;text-align:left;padding:10px 12px;border:1px solid var(--line);border-radius:12px;background:transparent;color:inherit;font:inherit;cursor:pointer}
.rwi:hover,.rwi:focus-visible{background:var(--sel);outline:none}
.rwi.rwsel,.rwi.rwsel:hover{background:var(--sel);border-color:var(--mute);box-shadow:inset 3px 0 0 var(--mute)}
.rwi[disabled]{opacity:.5;cursor:default}
.rwi .tx{white-space:pre-wrap;overflow-wrap:anywhere;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.rwi .cd{display:block;margin:4px 0 0;color:var(--faint);font-size:12px}
.rwcard blockquote{margin:0 0 10px;padding:8px 12px;border-left:3px solid var(--line);color:var(--mute);white-space:pre-wrap;overflow-wrap:anywhere;max-height:30vh;overflow-y:auto}
.rwcard .row{display:flex;flex-direction:column;gap:8px}.rwcard .row .ab{margin:0;justify-content:center;text-align:center;border:1px solid var(--line);border-radius:999px}"""

REW_JS = BRANCH_JS + """
// ---- Esc：单按打断，双击窗口内第二下打开居中 Rewind 浮层 ----
var rwP=null,rwC=null,rwOn=false,rwSt={at:0,want:false},rw0=window.tnEsc,rwTries=0;
var RW_DBL=400,RW_WAIT=300,RW_MAX=10,RW_TYPED=15000;
// rwGen 每次 mount / 关浮层 / 切 pane 递增；rwStopP 是还没 settle 的 stop promise，rwBusy 是 pick/act 在途
var rwGen=0,rwStopP=null,rwBusy=false,rwPid="";
// rwTyped：本页**亲自打断成功**的那一刻（毫秒）。只做一件事——给后端的「在跑」门一个有限的宽限：
// 前端 LAST/f.dataset.canStop 靠 feed 刷新，比后端 pane.status 滞后，刚 stop 完就 open 会被 409 挡住。
var rwTyped=0;
var rwLAB={"Restore conversation":"还原对话（回到发这条之前）","Summarize from here":"从这条起压缩成摘要","Summarize up to here":"把这条之前压缩成摘要"};
// pid 显式传：切会话后迟到的请求仍打回原会话，不落到新 P 上
function rwApi(b,pid){pid=pid||P;return fetch("/s/"+encodeURIComponent(pid)+"/rewind",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":f.dataset.tok},body:JSON.stringify(b)})
.then(function(r){return r.text().then(function(x){return{ok:r.ok,x:x}})})}
function rwRunning(){if(!f)return false;if(f.dataset.codex==="1")return f.dataset.canStop==="1";return !!LAST&&LAST.status==="在跑"}
function rwHasFlight(){return typeof scHasFlight==="function"&&scHasFlight(P)}
function rwJustSent(){return typeof scJustSent==="function"&&scJustSent(P)}
function rwCanStop(){return rwRunning()||rwHasFlight()||rwJustSent()}
// 只认「本页刚打断过」的宽限窗口；不是给所有 409 开口子
function rwReady(){return !rwCanStop()||(rwTyped&&Date.now()-rwTyped<RW_TYPED)}
function rwClearDraft(){if(esBusy)return;var d=t.value;if(!d)return;if(typeof inHist==="function")inHist(function(h){h.push(d)});t.value="";inFire();note.textContent="输入框已清空，按 ↑ 取回"}
function rwEscStep(st,now,o){if(o.composing)return{st:{at:0,want:st.want},act:null};/* 输入法里的 Esc 打断双击序列 */if(o.repeat)return{st:st,act:null};
if(o.modal)return{st:{at:0,want:false},act:"close"};
if(!o.editing)return{st:st,act:null};
if(st.at&&now-st.at<=RW_DBL){if(o.hasDraft)return{st:{at:0,want:false},act:"clear"};return{st:{at:0,want:true},act:"open"}}
return{st:{at:now,want:false},act:o.canStop?"interrupt":"none"}}
function rwStop(){var p0=P;note.textContent="正在停止…";
return fetch("/s/"+encodeURIComponent(p0)+"/stop",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":f.dataset.tok},body:"{}"})
.then(function(r){return r.text().then(function(x){return r.status===202||r.ok?null:(x||"打断失败")})})
.catch(function(){return "网络不通"})}
function rwEl(tag,cls,txt){var e=document.createElement(tag);if(cls)e.className=cls;if(txt!=null)e.textContent=txt;return e}
function rwShut(cancel){var pid=rwPid;rwSt={at:0,want:false};rwTries=0;rwGen++;rwBusy=false;rwTyped=0;if(!rwOn)return;
rwOn=false;rwP.hidden=true;if(cancel)rwApi({op:"cancel"},pid||P).catch(function(){});rwFocus()}
function rwFocus(el){try{(el||t).focus()}catch(e){}}
function rwHead(h,s){rwC.textContent="";var x=rwEl("button","rwclose","×");x.type="button";x.setAttribute("aria-label","关闭");x.onclick=function(){rwShut(true)};rwC.appendChild(x);
rwC.appendChild(rwEl("p",0,h));rwC.appendChild(rwEl("small",0,s))}
function rwBack(box){var b=rwEl("button","ab sec","取消");b.type="button";b.style.cssText="width:100%;border:1px solid var(--line);border-radius:999px;justify-content:center";b.onclick=function(){rwShut(true)};box.appendChild(b)}
function rwFail(a){note.textContent=a.x;rwShut(true)}
function rwList(m){rwHead("回退到哪条消息之前",m.kind==="codex"?"仅回退对话，不恢复文件；现有草稿保留。":(m.up?"更早的请看终端。":"选一条：会话回到发它之前，它的原话放回输入框。"));
var l=rwEl("div","rwlist"),last=null;m.items.forEach(function(x){var b=rwEl("button","rwi"+(x.sel?" rwsel":""));b.type="button";b.dataset.id=x.id||"";
b.appendChild(rwEl("span","tx",x.cur?"（现在）":x.text));if(x.code)b.appendChild(rwEl("span","cd",x.code));
if(x.cur){b.disabled=true}else{b.onclick=function(){rwPick(x)};if(!last)last=b}l.appendChild(b)});
rwC.appendChild(l);rwBack(rwC);rwP.hidden=false;rwOn=true;if(last)rwFocus(last)}
function rwPick(x){if(rwBusy)return;var p0=P,g=rwGen;rwBusy=true;note.textContent="回退中…";
Array.prototype.forEach.call(rwC.querySelectorAll(".rwi"),function(b){b.disabled=true});
rwApi(x.id?{op:"pick",id:x.id}:{op:"pick",text:x.text},p0).then(function(a){if(p0!==P||g!==rwGen)return;
rwBusy=false;if(!a.ok)return rwFail(a);
var d=JSON.parse(a.x);note.textContent="";
if(d&&d.done)return rwDone(d,x);
rwAct(d,x)}).catch(function(){if(p0!==P||g!==rwGen)return;rwBusy=false;note.textContent="网络不通";rwShut(true)})}
function rwRestored(label){return label==="Restore conversation"||label==="No summary"}  // claude/codex 与 pi 的成功标志
// 剪裁只认**后端确认成功**（d.done && rwRestored(label)）：runtime 没回退成功就不动网页，绝不伪造。
// 定位用原始全文 d.text；列表项文本是截断过的，拿它匹配不到会把成功误报成"未定位"。
function rwDone(d,item){var ok=!!d.done&&rwRestored(d.label);var cut=ok?rwSnapshot(rwRows(),d.text):null;rwShut(false);
if(cut)rwRemember(cut);
if(!t.value&&d.text){t.value=d.text;t.setSelectionRange(t.value.length,t.value.length);inFire()}
note.textContent=d.text?"已回退，原话放回输入框":"已回退";
if(ok&&!cut)note.textContent+="；没在网页里定位到这条（可能还没加载到），请看会话确认";
poll();setTimeout(poll,1500)}
function rwAct(m,item){rwHead("回退到这条消息之前","对话会分叉；代码不动。");rwC.appendChild(rwEl("blockquote",0,m.text||(item&&item.text)||""));var row=rwEl("div","row");
m.opts.forEach(function(o){if(o.t==="Never mind")return;var b=rwEl("button","ab"+(o.ok?"":" sec"),o.ok?(rwLAB[o.t]||o.t):o.t+"（请到 Mac 上操作）");b.type="button";
if(!o.ok){b.disabled=true;b.title="请到 Mac 上操作"}else b.onclick=function(){if(rwBusy)return;var p0=P,g=rwGen;rwBusy=true;Array.prototype.forEach.call(row.children,function(c){c.disabled=true});note.textContent="处理中…";
rwApi({op:"act",n:o.n},p0).then(function(a){if(p0!==P||g!==rwGen)return;rwBusy=false;if(!a.ok)return rwFail(a);rwDone(JSON.parse(a.x),null)}).catch(function(){if(p0!==P||g!==rwGen)return;rwBusy=false;note.textContent="网络不通";rwShut(true)})};row.appendChild(b)});
rwBack(row);rwC.appendChild(row);var fb=row.querySelector("button:not([disabled])");if(fb)rwFocus(fb)}
// 后端说「还在跑/等确认」=就绪类 409（可能只是 feed 滞后），限次短暂重试；其它 409（树不在、草稿、
// 认不出屏…）都照原文报出来，绝不重试——重试那些不会有不同结果，还会把用户晾在"打开中"。
function rwBusyMsg(x){return /在跑|等确认|处理中/.test(x||"")}
function rwOpen(tries){if(esBusy)return;tries=tries||0;var p0=P,g=rwGen;note.textContent="打开 rewind…";
rwApi({op:"open"},p0).then(function(a){if(p0!==P||g!==rwGen)return;
if(!a.ok){if(rwBusyMsg(a.x)&&tries<RW_MAX){setTimeout(function(){if(p0===P&&g===rwGen)rwOpen(tries+1)},RW_WAIT);return}
note.textContent=a.x;return}
note.textContent="";rwPid=p0;rwList(JSON.parse(a.x))}).catch(function(){if(p0===P&&g===rwGen)note.textContent="网络不通"})}
function rwArm(){rwTries=0;rwWait()}
function rwWait(){if(!rwSt.want)return;var p0=P,g=rwGen;
if(rwReady()){rwSt.want=false;rwOpen();return}
if(rwTries++>=RW_MAX){rwSt.want=false;note.textContent="会话还在收尾，稍后再按 Esc";return}
setTimeout(function(){if(p0===P&&g===rwGen&&rwSt.want)rwWait()},RW_WAIT)}
function rwCtx(){return{composing:false,repeat:false,modal:rwOn,editing:!!(f&&t&&document.activeElement===t)&&!(inC&&!inC.hidden)&&!inOpen(),hasDraft:!!(t&&t.value),canStop:rwCanStop()}}
// 打断：保存 inflight；只有这条 stop 成功、且会话已不在跑，才允许打开浮层；失败一律不打开
function rwNotRunning(x){return /没在跑|不在跑|未在跑/.test(x||"")}
// err 为「没在跑」是好事：说明这条压根没跑起来（或已经停了），此时只去核实原文，绝不再发停止键。
function rwFinishStop(p0,g,err,snap){if(p0!==P||g!==rwGen)return err;
if(err&&!rwNotRunning(err)){rwSt={at:0,want:false};note.textContent=err;return err}
rwTyped=Date.now();if(typeof scClearSent==="function")scClearSent(p0);
note.textContent=err?"会话已停，正在核实原文":"已打断";poll();setTimeout(poll,1500);
// 取回只认按键那一刻传进来的这条（rwInterrupt 局部捕获）：snap 为空就不取回，绝不回落到当前消息。
// 「没在跑」多半是刚发出去还没起跑：等一下再只做核实（undo 带 claimed 不会再发任何键），绝不重复停止。
if(typeof esReclaim==="function"){if(err)setTimeout(function(){if(p0===P&&g===rwGen)esReclaim(snap||null)},RW_WAIT);else esReclaim(snap||null)}
if(rwSt.want){rwSt.want=false;rwOpen()}return null}
// 先取消还没提交的上传：这类请求根本没进终端，先停会话会误停上一个任务。
function rwInterrupt(snap){if(rwStopP)return rwStopP;var p0=P,g=rwGen;
if(typeof esSnap==="function")snap=snap===undefined?esSnap():snap;
if(typeof scCancelInflight==="function"){var fl=scCancelInflight(p0);
if(fl&&fl.kind==="cancelled"){rwSt={at:0,want:false};if(typeof esDrop==="function")esDrop(snap);  // 取消/失败都不留取回候选
note.textContent=fl.how==="restored"?"已取消发送，原文已放回输入框":"已取消发送";return Promise.resolve(null)}
if(fl&&fl.kind==="wait"){note.textContent="正在停止…";
rwStopP=Promise.resolve(fl.sent).then(function(ok){if(p0!==P||g!==rwGen)return null;
if(!ok){rwSt={at:0,want:false};if(typeof esDrop==="function")esDrop(snap);return null}
return rwStop().then(function(err){return rwFinishStop(p0,g,err,snap)})}).catch(function(){return "网络不通"})
.finally(function(){if(p0===P&&g===rwGen)rwStopP=null});return rwStopP}}
if(!rwCanStop()){rwSt={at:0,want:false};if(typeof esDrop==="function")esDrop(snap);  // 没在跑也没在飞也没刚发完：没有可停的任务
note.textContent="会话没在跑，没有可打断的任务";return Promise.resolve(null)}
rwStopP=rwStop().then(function(err){return rwFinishStop(p0,g,err,snap)}).catch(function(){return "网络不通"})
.finally(function(){if(p0===P&&g===rwGen)rwStopP=null});return rwStopP}
function rwOverlayOpen(){if(rwOn||(inC&&!inC.hidden)||inOpen())return true;
var b=document.body;if(b&&(b.classList.contains("sheet")||b.classList.contains("gsopen")||b.classList.contains("matopen")||b.classList.contains("dpo")||b.classList.contains("spm")))return true;
return !!(document.querySelector&&document.querySelector(".tk:not([hidden]),#stg:not([hidden]),#cfm:not([hidden]),.lb:not([hidden]),.pdpop:not([hidden]),#wl:not([hidden]),#docslist:not([hidden]),#rm-pop:not([hidden]),#rm-modal:not([hidden]),#tdMenu:not([hidden]),.mmbox:not([hidden]),.mdbox:not([hidden]),.tn-pomo-pop:not([hidden]),.tn-pomo-mask:not([hidden]),.lt-menu,.notify-menu,.qd,.qnav-open,.tbctx,details.menu[open],details.tn-perf[open],[role=dialog]:not([hidden]),[role=menu]:not([hidden])"))}
if(document.addEventListener)document.addEventListener("keydown",function(e){if(e.key==="Escape"){e._rwOv=rwOverlayOpen();if(e._rwOv)rwSt={at:0,want:false}}},true);
if(window.addEventListener)window.addEventListener("keydown",function(e){if(e.key!=="Escape"||e.defaultPrevented||e._rwOv||e.isComposing||e.keyCode===229||e.repeat)return;
var a=e.target;if(a&&(a.tagName==="INPUT"||a.tagName==="TEXTAREA"||a.tagName==="SELECT"||a.isContentEditable))return;
if(!f||!t||rwOverlayOpen())return;
var r=rwEscStep(rwSt,Date.now(),{composing:false,repeat:false,modal:rwOn,editing:true,hasDraft:false,canStop:rwCanStop()});rwSt=r.st;
if(r.act==="interrupt"&&rwInSide()){rwSt={at:0,want:false};e.preventDefault();top.tnSide.esc()}else if(r.act==="interrupt"){e.preventDefault();rwInterrupt()}else if(r.act==="open"&&rwSt.want){e.preventDefault();rwAfterStop()}});
// 第二下只登记意图；stop 还没 settle 就等它，settle 成功后再按就绪情况开
function rwAfterStop(){if(!rwSt.want)return;var p0=P,g=rwGen;if(rwStopP){rwStopP.then(function(err){if(err||p0!==P||g!==rwGen)return;if(!rwSt.want)return;if(rwReady()){rwSt.want=false;rwOpen()}else rwArm()});return}
if(rwReady()){rwSt.want=false;rwOpen();return}rwArm()}
// 点开小窗后光标常常还在输入框里：第一下 Esc 留给小窗（它们自己听 Esc 收起），不停会话。只列随手开关的小窗，讲解页、浏览器这些常开的面板不算
var RW_POP=".head .menu[open],.tn-pomo-pop,.notify-menu,.lt-menu,.tbctx,.qd,#docslist,#rm-pop,[role=menu]";
function rwSee(x){return x.checkVisibility?x.checkVisibility({visibilityProperty:true}):!!x.getClientRects().length}  // iOS 17.4 以前没有 checkVisibility
function rwPop(){return !!document.querySelectorAll&&Array.prototype.some.call(document.querySelectorAll(RW_POP),rwSee)}
// 管家、运营里嵌的对话又开在会话右边的格子里：这一下 Esc 只收格子，不停它
function rwInSide(){try{return parent!==self&&parent!==top&&!!top.tnSide&&parent.frameElement.classList.contains("sp-f")}catch(e){return false}}
window.tnEsc=function(e){var o=rwCtx();o.composing=!!(e.isComposing||e.keyCode===229);o.repeat=!!e.repeat;
if(!o.composing&&!o.repeat&&!o.modal&&rwPop()){rwSt={at:0,want:false};return true}
var r=rwEscStep(rwSt,Date.now(),o);rwSt=r.st;
if(!r.act)return rw0?rw0(e):false;
if(r.act==="close"){e.preventDefault();e.stopImmediatePropagation();rwShut(true);return true}
e.preventDefault();e.stopImmediatePropagation();
// 按键这一刻就快照要取回的那条（stops 回来前可能出新输出、又发一条，甚至被 scClearSent 清标记）
if(r.act==="interrupt"&&rwInSide()){rwSt={at:0,want:false};top.tnSide.esc()}else if(r.act==="interrupt")rwInterrupt();else if(r.act==="clear")rwClearDraft();else if(rwSt.want)rwAfterStop();
return true};
mounts.push(function(){if(!f||!t)return;if(rwOn&&rwPid)rwApi({op:"cancel"},rwPid).catch(function(){});
rwGen++;rwOn=false;rwPid="";rwSt={at:0,want:false};rwTries=0;rwStopP=null;rwBusy=false;
if(rwP&&rwP.parentNode)rwP.parentNode.removeChild(rwP);
rwP=rwEl("div","rwmask");rwP.id="rwp";rwP.hidden=true;rwC=rwEl("div","rwcard");rwP.appendChild(rwC);
rwP.addEventListener("click",function(e){if(e.target===rwP)rwShut(true)});
rwP.addEventListener("keydown",function(e){var k=e.key;
if(k==="Escape"){e.preventDefault();e.stopImmediatePropagation();rwShut(true);return}
if(k!=="ArrowUp"&&k!=="ArrowDown")return;
var bs=Array.prototype.filter.call(rwC.querySelectorAll(".rwi,button"),function(b){return!b.disabled}),i=bs.indexOf(document.activeElement);
if(!bs.length)return;e.preventDefault();var n=bs[(i+(k==="ArrowDown"?1:bs.length-1)+bs.length)%bs.length];
Array.prototype.forEach.call(rwC.querySelectorAll(".rwsel"),function(b){b.classList.remove("rwsel")});
if(n.classList.contains("rwi"))n.classList.add("rwsel");n.focus()});
f.parentNode.insertBefore(rwP,f.parentNode.firstChild)});"""
