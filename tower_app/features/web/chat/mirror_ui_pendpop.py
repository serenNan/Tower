"""会话页悬浮小输入框：引用预览一行 + 批复输入 + 确认；回车确认、Esc/点外面取消。
选字引用、「在等你」回复、待发条目改批复共用这一个。并进 mirror_sessions_ui.JS 的闭包（共用 t/mounts）。
窄屏/触屏贴在可视区底部（软键盘上方），宽屏浮在锚点下方，放不下翻到上方。
「在等你」的回复浮层带 aw:{bid,n,head,text}：回车（或点 ↑）把这条批复立刻发出去，输入框草稿和附件原样留着；
Shift+回车不发送，仍旧把这条批复加入待发列表（和批注/引用一样显示成引用条，发时带「第几条」）。
写的时候会话又回了话、清单换了编号也照样发得出去：发的那一刻和引用那行都按最近一份清单重新认（见 mirror_ui_awfollow）。
批注/引用没有 aw，回车仍旧只加入待发列表。"""

POP_CSS = """.pdpop{position:fixed;z-index:80;box-sizing:border-box;padding:8px 8px 8px 12px;border:1px solid var(--line);border-radius:14px;background:var(--card);color:var(--fg);box-shadow:var(--sh)}
.pdpop[hidden]{display:none}
.pdq{margin:0 6px 6px 0;padding-left:8px;border-left:2px solid var(--faint);color:var(--mute);font-size:13px;line-height:1.5;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pdr{display:flex;align-items:center;gap:6px}
.pdin{flex:1;min-width:0;min-height:40px;padding:0;border:0;outline:0;background:none;color:var(--fg);font-size:16px}
.pdtip{margin:6px 6px 0 0;color:var(--old);font-size:12px;line-height:1.4}
.pdtip[hidden]{display:none}
.pdok{flex:none;display:grid;place-items:center;width:36px;height:36px;border:0;border-radius:50%;background:var(--acc);color:var(--acc-fg);font-size:18px;line-height:1}
.pdok:disabled{opacity:.3}
@media(pointer:coarse){.pdok{width:44px;height:44px}}"""

POP_JS = r"""
// ---- 悬浮小输入框：pdOpen({quote,value,must,ph?,aw?,anchor:{left,top,right,bottom},onOk(reply)}) ----
var ppEl=null,ppCtx=null,ppRect=null,ppPrevEsc=window.tnEsc;
function ppOpen(){return !!ppEl&&!ppEl.hidden}
function ppMk(tag,cls){var x=document.createElement(tag);x.className=cls;return x}
function ppBuild(){var p=ppMk("div","pdpop"),r=ppMk("div","pdr"),i=ppMk("input","pdin"),b=ppMk("button","pdok");p.hidden=true;p.setAttribute("role","dialog");
i.type="text";i.setAttribute("enterkeyhint","done");i.setAttribute("autocomplete","off");b.type="button";b.setAttribute("aria-label","加入待发");b.textContent="↑";
p.appendChild(ppMk("div","pdq"));r.appendChild(i);r.appendChild(b);p.appendChild(r);document.body.appendChild(p);
i.addEventListener("keydown",ppKey);i.addEventListener("input",ppSync);b.addEventListener("click",ppOk);
p.addEventListener("mousedown",function(e){if(e.target!==i&&e.preventDefault)e.preventDefault()});return p}
function ppSync(){var i=ppEl.querySelector(".pdin"),o=ppCtx;ppEl.querySelector(".pdok").disabled=!!(o&&(o.must||o.aw)&&!i.value.trim());ppTip("")}
function ppShut(back){if(!ppEl)return;ppEl.hidden=true;ppCtx=null;
if(!back)return;if(matchMedia("(pointer:coarse)").matches){if(document.activeElement&&document.activeElement.blur)document.activeElement.blur()}else if(t)t.focus({preventScroll:true})}
function ppVal(){return ppEl.querySelector(".pdin").value.trim()}
function ppTip(txt){var x=ppEl.querySelector(".pdtip");if(!txt){if(x)x.hidden=true;return}
if(!x){x=ppMk("div","pdtip");ppEl.appendChild(x)}x.textContent=txt;x.hidden=false}
function ppBlocked(){return !!(f&&f.dataset.canSend==="0")||(typeof esBusy!=="undefined"&&!!esBusy)}
function ppFail(){return (f&&f.dataset.sendReason)||"发送没成功，批复还留着，可再按回车重试"}
// 只把这一条批复发出去：先当成本次待发内容，临时腾空输入框草稿和附件走同一条发送链路（带乐观气泡与身份保护），发完原样放回。
// 没发出去（身份/飞行保护拦下）就把临时条目撤掉、草稿放回，返回 false 让浮层留着批复
function ppAwNow(o){return typeof awNow==="function"?awNow(o.aw):o.aw}  // 清单可能已经换了编号：每次用到都按最近一份重新认
function ppAwOurs(a){var n=String(a.n);return function(x){return x.kind==="aw"&&x.bid===a.bid&&x.n===n}}
function ppAwSend(o,v){if(!o.aw||typeof pdAddAw!=="function")return false;var a=ppAwNow(o);return ppSolo(ppAwOurs(a),function(){pdAddAw(a.bid,a.n,a.head,a.text||o.quote,v)})}
function ppQuote(){var o=ppCtx,a=o.aw&&ppAwNow(o),x=ppEl.querySelector(".pdq"),q=((a&&a.gone?"（上一份清单）":"")+(a&&a.text||o.quote)).replace(/\s+/g," ").trim().slice(0,300);if(x.textContent!==q)x.textContent=q}
function ppSolo(same,add){if(typeof pdSet!=="function"||!f||!t)return false;  // same 认得出这一条，add 把它放进待发列表
var i,draft=t.value,files=typeof atts!=="undefined"?atts.slice():null,
rest=pdItems().filter(function(x){return !same(x)});  // 别的待发条目先挪开：按回车只发这一条
pdSet([]);add();
t.value="";if(files)atts.length=0;  // 附件先腾空：这次只发批复，附件不当成这次的内容
if(typeof ready==="function")ready();f.requestSubmit();
var sent=!pdItems().some(same);  // 真发出去时链路会 pdSent 把它删掉，还在就是没走成
pdSet(pdItems().filter(function(x){return !same(x)}).concat(rest));
t.value=draft;if(files)for(i=0;i<files.length;i++)atts.push(files[i]);
if(files&&typeof cards==="function")cards();  // 附件卡片重画：否则草稿附件为空但仍在，用户看不见（take 拿的是空数组，URL 没被回收）
if(typeof inFire==="function")inFire();else if(typeof ready==="function")ready();return sent}
function ppOk(){if(!ppCtx)return;var v=ppVal(),o=ppCtx;if((o.must||o.aw)&&!v)return;
if(o.aw){if(ppBlocked()){ppTip(ppFail());return}
if(!ppAwSend(o,v)){ppTip(ppFail());return}ppShut(true);return}
ppShut(true);o.onOk(v)}
function ppKey(e){if(e.key==="Escape"){e.preventDefault();e.stopPropagation();ppShut(true);return}
if(e.key!=="Enter"||e.isComposing||e.keyCode===229)return;
if(ppCtx&&ppCtx.aw){var v=ppVal();if(!v)return;e.preventDefault();e.stopPropagation();
if(e.shiftKey){e.preventDefault();e.stopPropagation();var o=ppCtx;ppShut(true);o.onOk(v);return}  // Shift+回车：不发送，仍旧加入待发列表（引用条，发时带「第几条」）
if(ppBlocked()){ppTip(ppFail());return}  // 发不出去就留在浮层里说清原因，批复不丢
if(!ppAwSend(ppCtx,v)){ppTip(ppFail());return}
ppShut(true);return}
if(e.shiftKey)return;
e.preventDefault();ppOk()}
function ppPlace(){var v=window.visualViewport,L=v?v.offsetLeft:0,T=v?v.offsetTop:0,W=v?v.width:window.innerWidth,H=v?v.height:window.innerHeight,r=ppRect;
ppEl.style.width=Math.min(420,W-16)+"px";var w=ppEl.offsetWidth,h=ppEl.offsetHeight,x,y;
if(W<=600||matchMedia("(pointer:coarse)").matches){x=L+(W-w)/2;y=T+H-h-8;
var tp=t&&t.getBoundingClientRect?t.getBoundingClientRect().top:0;  // 别压在输入框上：贴底前先退到输入框上方
if(tp&&y+h>tp-8&&tp-h-8>=T+8)y=tp-h-8}
else{x=Math.max(L+8,Math.min(r.left,L+W-w-8));y=r.bottom+8+h<=T+H-8?r.bottom+8:Math.max(T+8,r.top-8-h)}
ppEl.style.left=x+"px";ppEl.style.top=y+"px"}
function ppRe(){if(ppOpen())ppPlace()}
function ppWatch(){var v=window.visualViewport;if(v&&!v._pp){v._pp=1;v.addEventListener("resize",ppRe);v.addEventListener("scroll",ppRe)}}
function pdOpen(o){if(!ppEl||!ppEl.isConnected)ppEl=ppBuild();ppCtx=o;ppRect=o.anchor;
ppQuote();
var i=ppEl.querySelector(".pdin");i.value=o.value||"";
i.placeholder=o.ph||(o.aw?"写批复，回车直接发送；Shift+回车加入待发":(o.must?"写批复，例如：做":"补充一句（可不写）"));
ppEl.querySelector(".pdok").setAttribute("aria-label",o.aw?"发送":"加入待发");i.setAttribute("enterkeyhint",o.aw?"send":"done");ppTip("");
ppEl.hidden=false;ppSync();ppWatch();ppPlace();i.focus({preventScroll:true})}
document.addEventListener("pointerdown",function(e){if(ppOpen()&&!ppEl.contains(e.target))ppShut(false)});
window.addEventListener("resize",ppRe);
window.tnEsc=function(e){if(ppOpen()){if(e.preventDefault)e.preventDefault();if(e.stopImmediatePropagation)e.stopImmediatePropagation();ppShut(true);return true}return ppPrevEsc?ppPrevEsc(e):false};
mounts.push(function(){ppShut(false)});
hooks.push(function(){if(ppOpen()&&ppCtx.aw)ppQuote()});
"""
