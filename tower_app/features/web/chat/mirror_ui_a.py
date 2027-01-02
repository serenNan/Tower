"""mirror_ui_a.py — 会话页「A 终端风」：● / › / ✓ 行首标记、去气泡和色块、每轮结论亮过程话暗、工具一行灰字、
轮末「用时 · 几点完成」、缩略图、终端式输入框 + 状态栏（桌面和手机一样）、整页拖入文件、来信点一下跳到对应会话。
CSS 追加在所有旧样式之后覆盖（旧规则留着不删，退回只需去掉 mirror_sessions_ui 末尾两行）；JS 并进主闭包（共用 $ / c / note / addFiles / hooks）。"""

CSS = r"""/*A*/
.chat{gap:8px}
.chat .b.ai{position:relative;align-self:stretch;padding:0 2px 0 22px}
.chat .b.ai::before,.chat .b.ai.t1::before{content:"●";position:absolute;left:5px;top:.8em;font-size:.6em;line-height:1;letter-spacing:0;font-weight:400;color:var(--fg)}
.chat .b.ai.t1{margin-top:0;padding-top:0;border-top:0}
.chat .b.ai.proc{color:var(--mute);font-size:.93em}.chat .b.ai.proc::before{content:"○";color:var(--faint)}
.chat .b.ai.proc>.in strong{color:inherit}
.chat .b.ai.img::before{content:none}
@media (max-width:600px){.chat .b.me .wm{order:3;flex-basis:100%;font-size:11.5px}}
.chat .b.ai>.in>p:first-child,.chat .b.ai>.in>p:first-child:not(.chat-sec-ask){background:none;border:0;border-radius:0;padding:0;font-weight:inherit}
.chat .b.ai.fin>.in>p:first-child:not(.chat-sec-ask){font-weight:600}
.chat .b.ai>.in .chat-sec-ok,.chat .b.ai>.in .chat-sec-ask{background:none;border:0;border-left:3px solid var(--sc);border-radius:0;padding:2px 0 2px 10px}
.chat .b.me{align-self:stretch;max-width:none;position:relative;display:flex;flex-wrap:wrap;align-items:baseline;gap:0 10px;margin-top:6px;padding:5px 12px 5px 26px;background:var(--sunk);border:0;border-radius:6px}
.chat .b.me::before{content:"›";position:absolute;left:10px;top:4px;font-weight:700;color:var(--run)}
.chat .b.me .in{order:1;flex:1 1 0;min-width:0}
.chat .b.me .wm{order:2;margin:0;font-weight:400;color:var(--faint);white-space:nowrap}
.chat .b.me .more{order:3;flex-basis:100%;width:fit-content}
.chat .b.peer{align-self:stretch;max-width:none;position:relative;padding:0 2px 0 22px;background:none;border:0;border-radius:0;color:var(--mute);font-size:.93em}
.chat .b.peer::before{content:"›";position:absolute;left:8px;top:0;font-weight:700;color:var(--wait)}
.chat .b.peer .who{display:inline-block;margin:0;color:var(--run);cursor:pointer}.chat .b.peer .who::after{content:" ↗";font-size:.85em}.chat .b.peer .who:hover{text-decoration:underline}
.chat .b.ans,.chat .b.bg,.chat .b.done{align-self:stretch;position:relative;padding:0 2px 0 22px;font-size:.9em}
.chat .b.ans::before,.chat .b.bg::before{position:absolute;left:6px;top:0}
.chat .b.ans::before{content:"✓";color:var(--run)}.chat .b.ans .q{color:var(--mute)}
.chat .b.bg{color:var(--mute)}.chat .b.bg::before{content:"⎿";color:var(--faint)}
.chat .b.bg.ok .bgt{color:var(--run)}.chat .b.bg.err{color:var(--old)}.chat .b.bg.err .bgt{font-weight:600}
.chat .b.done{margin-bottom:6px;padding-bottom:10px;border-bottom:1px solid var(--line);font-size:12px;color:var(--faint)}
.chat .b.cmpd{align-self:stretch;padding:0 2px;font-size:12.5px;font-weight:600;color:var(--wait);text-align:center}
.chat .b.thk{align-self:stretch;padding:0 2px;font-size:12.5px;color:var(--mute)}
.chat .b.thk .thkc{min-width:0}
.chat .b.thk .thksum{display:flex;align-items:center;gap:6px;width:100%;min-width:0;min-height:32px;padding:2px 6px 2px 2px;border:0;border-radius:6px;background:none;color:var(--mute);font:400 calc(var(--fz,15px)*.85)/1.4 var(--sans);text-align:left;cursor:pointer;user-select:none}
.chat .b.thk .thksum:active{background:var(--sunk)}
@media(hover:hover){.chat .b.thk .thksum:hover{background:color-mix(in srgb,var(--fg) 5%,transparent);color:var(--fg)}}
.chat .b.thk .thksum .chev{flex:none;width:7px;height:7px;border:solid currentColor;border-width:0 1.6px 1.6px 0;transform:rotate(-45deg);transition:transform .18s;margin:0 4px 0 2px}
.chat .b.thk .thkc.open>.thksum .chev{transform:rotate(45deg)}
.chat .b.thk .thkl{flex:none;font-weight:600;color:var(--mute)}
.chat .b.thk .thkn{flex:none;padding:0 6px;border-radius:999px;background:var(--sunk);color:var(--faint);font-size:11.5px;line-height:18px;font-variant-numeric:tabular-nums}
.chat .b.thk .thks{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;opacity:.82}
.chat .b.thk .thkb{display:none;margin:4px 0 2px 16px;padding:8px 12px;border-left:2px solid var(--line);background:var(--sunk);border-radius:6px;max-height:50vh;overflow-y:auto;line-height:1.55;color:var(--fg)}
.chat .b.thk .thkc.open>.thkb{display:block}
.chat .b.thk .thki+.thki{margin-top:8px;padding-top:8px;border-top:1px solid var(--line)}
.chat .b.thk .thkh{font-size:11.5px;font-weight:600;color:var(--faint);margin-bottom:3px;font-variant-numeric:tabular-nums}
.chat .b.thk .thkp{white-space:pre-wrap;overflow-wrap:anywhere}
@media (max-width:600px){.chat .b.thk .thksum{min-height:40px}}
.chat .b.tg{margin:0;padding:0 2px}
.chat>.b+.b.tg,.chat>.b.tg+.b{margin-top:-6px}
.tsum{font-size:13px;color:var(--faint)}.tsum .bad{color:var(--old);font-weight:600}
.chat .shots{gap:6px;margin-top:4px}.chat .shot{max-width:none;border-radius:8px}.chat .shot img{--mh:56px;max-width:none}
.mdl{display:none!important}
.say{align-items:center;gap:8px;margin:6px __COL__ 2px;padding:6px 0 2px;border:0;border-top:1px solid var(--line);border-radius:0;background:none;box-shadow:none}
.say::before{content:"❯";order:0;padding-left:2px;font:16px var(--mono);color:var(--faint)}
.say textarea{order:1;min-height:36px;padding:7px 0;font:16px/1.45 var(--mono);caret-shape:block}
.say .plus{order:2;width:36px;height:36px}.say .ctxr{order:3}.say button[type=submit]{order:4;width:36px;height:36px;margin:0}
.gitbar,#chg{display:none!important}
.stbar{display:block;margin:0 __COL__ calc(8px + env(safe-area-inset-bottom));font:calc(var(--fz)*.85) var(--mono);color:var(--mute)}.stbar[hidden]{display:none!important}
.stbar .pj{color:var(--wait)}.stbar .gt{color:var(--faint)}.stbar .br{color:var(--run)}.stbar .a{color:var(--add-fg)}.stbar .x{color:var(--del-fg)}
.dz{position:fixed;inset:6px;z-index:9999;display:grid;place-items:center;text-align:center;background:rgba(128,128,128,.26);backdrop-filter:blur(2px);-webkit-backdrop-filter:blur(2px);border:2px dashed var(--faint);border-radius:12px;pointer-events:none;font-size:17px;font-weight:600;color:var(--fg)}
.dz[hidden]{display:none}.dz small{display:block;margin-top:4px;color:var(--mute);font-size:13px}
@media (min-width:900px) and (orientation:landscape){
.say::before{font-size:calc(var(--fz)*1.05)}
.say textarea{font:calc(var(--fz)*1.05)/1.5 var(--mono);caret-shape:block}
}"""

JS = r"""
// ---- A 风格：每轮最后一条 AI 回复是结论（亮），之前的是过程话（暗）----
function turns(){if(!c)return;var ai=[];function fin(){ai.forEach(function(e,i){e.classList.toggle("fin",i===ai.length-1);e.classList.toggle("proc",i<ai.length-1)});ai=[]}
[].forEach.call(c.children,function(e){var k=e.classList;if(k.contains("me")||k.contains("peer")||k.contains("done"))fin();
else if(k.contains("ai")){var img=!e.querySelector(".in>:not(.shots)");k.toggle("img",img);if(!img)ai.push(e)}});fin()}  // 纯图片（截图、工具返回的图）不算文字回复，不画圆点
// ---- 状态栏：项目 git:(分支*) +N -M。只看不点：就在输入框下面，点了会误开改动面板 ----
function stSpan(cls,txt){var s=document.createElement("span");s.className=cls;s.textContent=txt;return s}
function stSet(d){var b=$("stbar");if(!b||!("session_git" in d))return;var g=d.session_git;b.hidden=!g;b.textContent="";if(!g)return;
function sp(){b.appendChild(document.createTextNode(" "))}
b.appendChild(stSpan("pj",g.project||""));sp();b.appendChild(stSpan("gt","git:("));b.appendChild(stSpan("br",g.branch+(g.dirty?"*":"")));b.appendChild(stSpan("gt",")"));
if(g.add||g.del){sp();b.appendChild(stSpan("a","+"+(g.add||0)));sp();b.appendChild(stSpan("x","-"+(g.del||0)))}
if(g.push>0){sp();b.appendChild(stSpan("a","\u2191"+g.push))}if(g.behind>0){sp();b.appendChild(stSpan("x","\u2193"+g.behind))}}
hooks.push(stSet);
// 切会话的首包不带 Git（算它要等一会儿）：先摆上这个会话上次的那行，新的到了再改。不然每切一次，输入框都要被晚到的这行顶上去一下
var GITM={};try{GITM=JSON.parse(localStorage.getItem("tn-gitrow"))}catch(e){}if(!GITM||typeof GITM!=="object"||Array.isArray(GITM))GITM={};
hooks.push(function(d){if(!P||!("session_git" in d)||JSON.stringify(GITM[P])===JSON.stringify(d.session_git))return;delete GITM[P];GITM[P]=d.session_git;var k=Object.keys(GITM);if(k.length>40)delete GITM[k[0]];try{localStorage.setItem("tn-gitrow",JSON.stringify(GITM))}catch(e){}});
mounts.push(function(){if(P in GITM)stSet({session_git:GITM[P]})});
// ---- 整页拖入文件：拖到会话页任何位置都收，整页盖灰层提示个数和类型（拖动中浏览器拿不到文件名）----
var dzN=0;
function dzHas(e){var t=e.dataTransfer&&e.dataTransfer.types,fm=$("say");return !!t&&[].indexOf.call(t,"Files")>=0&&!!fm&&(fm.dataset.codex!=="1"||fm.dataset.canAttach==="1")}
function dzEl(){var z=$("dz");if(!z){z=document.createElement("div");z.id="dz";z.className="dz";z.hidden=true;document.body.appendChild(z)}return z}
function dzText(e){var it=[].filter.call(e.dataTransfer.items||[],function(i){return i.kind==="file"}),ty=it.map(function(i){return /^image\//.test(i.type)?"图片":i.type==="application/pdf"?"PDF":"文件"});
ty=ty.filter(function(x,i){return ty.indexOf(x)===i});return"松开添加 "+(it.length||1)+" 个文件"+(ty.length?"（"+ty.join(" · ")+"）":"")}
function dzOff(){dzN=0;var z=$("dz");if(z)z.hidden=true}
document.addEventListener("dragenter",function(e){if(!dzHas(e))return;dzN++;var z=dzEl();if(z){z.textContent=dzText(e);z.hidden=false}});
document.addEventListener("dragover",function(e){if(dzHas(e))e.preventDefault()});
document.addEventListener("dragleave",function(e){if(!dzHas(e))return;if(--dzN<=0)dzOff()});
document.addEventListener("drop",function(e){if(!dzHas(e))return;e.preventDefault();dzOff();if(e.dataTransfer.files.length)dropped(e.dataTransfer)});
// ---- 别的会话来信：点「来自 xxx」跳到对应会话（新消息取来信自己的 .pp 按真实 pane 找 a[data-pid] / .subw[data-sub]，同名不串；旧消息没 pane 仍按左栏会话名对，先全名，再 #编号，再包含）----
function jumpName(a){var n=a.querySelector(".nm");return n?n.textContent.trim():""}
function jumpPane(p,name){var as=[].slice.call(document.querySelectorAll("#sidelist a[data-pid]")),subs=[].slice.call(document.querySelectorAll("#sidelist .subw[data-sub]")),
hit=as.filter(function(a){return a.dataset.pid===p})[0]||subs.filter(function(a){return a.dataset.sub===p})[0];
if(hit)hit.click();else if(note)note.textContent="找不到会话「"+(name||p)+"」（"+p+"，可能已关）"}
function jumpTo(name){var as=[].slice.call(document.querySelectorAll("#sidelist a[data-pid]")),n=name.trim(),m=/^#\w+/.exec(n),
hit=as.filter(function(a){return jumpName(a)===n})[0]||(m&&as.filter(function(a){return jumpName(a).indexOf(m[0]+" ")===0})[0])||as.filter(function(a){var x=jumpName(a);return x.length>1&&(x.indexOf(n)>=0||n.indexOf(x)>=0)})[0];
if(hit)hit.click();else if(note)note.textContent="找不到会话「"+n+"」（可能已关）"}
mounts.push(function(){if(c)c.addEventListener("click",function(e){var w=e.target.closest&&e.target.closest(".peer .who[data-from]");if(!w)return;
var box=w.closest?w.closest(".peer"):null,pp=box&&box.querySelector?box.querySelector(".pp"):null,pane=pp?pp.textContent.trim():"";
if(pane)jumpPane(pane,w.dataset.from);else jumpTo(w.dataset.from)})});
"""
