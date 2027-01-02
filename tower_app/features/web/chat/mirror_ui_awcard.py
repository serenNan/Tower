"""「在等你」卡片本体（并进 mirror_ui_awbtn 的 JS，共用 c/f/t/P、awLatest/awRow/awRefresh 和待发列表）：
头一行「在等你 · N 件 / 全部按建议 / 收起」、「无需操作」条目置灰不计数、单条带推荐时的 ⌘↵ 快捷键。
只有最新一条回复的卡片出「全部按建议」。不再显示现状摘要那行灰字（合并卡和原橙卡都不出）。"""

from tower_app.features.web.core import mirror_ui_lineicon as lineicon

CARD_CSS = """.aw:has(>.awfold){flex-direction:row;align-items:center;gap:4px 8px}
.aw:has(>.awfold)>b{font-size:13.5px}
.aw .awall,.aw .awfold{flex:none;min-height:28px;padding:0 10px;border-radius:999px;font-size:13px;font-weight:650;cursor:pointer}
.aw .awall{border:1px solid var(--acc);background:none;color:var(--acc)}
.aw .awfold{padding:0 6px}
.aw.fold>.awall{display:none!important}
.aw .awaiting-items>li{padding:6px 0;border-top:1px solid var(--line)}.aw .awaiting-items>li:first-child{border-top:0}
.aw .awbtn-label{display:block}.aw .awnone{color:var(--faint)}
.aw .awbtn-controls{display:flex!important;flex-direction:row;flex-wrap:wrap;align-items:center;gap:6px 8px;margin:6px 0 0}
.aw .awbtn-controls button{min-height:34px;padding:0 14px;border:1px solid var(--line);border-radius:999px;background:var(--card);color:var(--fg);font-family:var(--sans);font-size:13.5px;font-weight:600;line-height:1.3;text-align:center;white-space:normal;max-width:100%}
.aw .awbtn-controls button::before{content:attr(data-k);color:inherit;white-space:pre;opacity:.7}
.aw .awbtn-controls button.rec{border-color:var(--acc);background:var(--acc);color:var(--acc-fg)}
.aw .awbtn-controls button.rec::before{content:attr(data-k);color:inherit}
.aw .awbtn-controls button.rec[data-hint]::after{content:attr(data-hint);margin-left:8px;font-size:12px;font-weight:500;opacity:.75}
.aw .awbtn-controls button:hover:not(:disabled){background:var(--sunk);color:var(--fg)}
.aw .awbtn-controls button.rec:hover:not(:disabled){background:var(--acc);color:var(--acc-fg);filter:brightness(.94)}
.aw .awbtn-controls button.awbtn-other{border-color:transparent;background:none;color:var(--mute);font-weight:500;padding-left:4px}
.aw .awbtn-controls button.awbtn-other::before{__PEN__;display:inline-block;margin-right:5px;vertical-align:-2px;opacity:1;color:var(--faint)}
.aw .awbtn-controls button.awbtn-undo{min-height:28px;padding:0 4px;border:0;background:none;color:var(--you)}
.aw .awbtn-controls button.awbtn-undo::before{content:"· ";color:var(--faint);opacity:1}
.aw .awbtn-controls .awbtn-status{font-size:13px;color:var(--mute)}
.aw .awbtn-controls .awbtn-status+.awbtn-undo{margin-left:-6px}
.aw .aw-head{display:flex;align-items:baseline;gap:8px;width:100%}
.aw .aw-head>.awbtn-label{flex:1;min-width:0}
.aw .aw-det-btn{flex:none;margin-left:auto;border:0;background:none;padding:2px 6px;border-radius:6px;font-family:var(--sans);font-size:12px;font-weight:550;line-height:1.4;color:var(--faint);cursor:pointer;white-space:nowrap}
.aw .aw-det-btn::before{content:"◂ ";font-size:11px;opacity:.85}
.aw .aw-det-btn[aria-expanded="true"]{color:var(--fg)}
.aw .aw-det-btn[aria-expanded="true"]::before{content:"▾ "}
.aw .aw-det-btn:hover{background:var(--sunk);color:var(--fg)}
.aw .aw-note{margin:6px 0 4px 2px;padding:6px 10px;border-left:2px solid var(--line);border-radius:0 8px 8px 0;background:color-mix(in srgb,var(--sunk) 65%,transparent);font-size:13px;line-height:1.5;color:var(--mute)}
.aw .aw-note[hidden]{display:none}
.aw .aw-nl+.aw-nl{margin-top:3px}
.b.ai>.in .kp{margin:8px 0 0;padding:10px 14px;border:1px solid var(--line);border-left:3px solid var(--run);border-radius:12px;background:var(--card);font-size:14px;line-height:1.55}
.b.ai>.in .kp>b{display:block;font-size:12.5px;font-weight:700;color:var(--run);margin-bottom:4px;letter-spacing:.02em}
.b.ai>.in .kp>ul{margin:0;padding-left:1.2em}.b.ai>.in .kp>ul>li{margin:2px 0}.b.ai>.in .kp>span{display:block}
.b.ai>.in .kp+.aw{margin-top:8px}
@media(max-width:600px),(pointer:coarse){.aw .awbtn-controls button,.aw .awall,.aw .awfold{min-height:40px}.aw .awbtn-controls button{padding:0 14px}.aw .awbtn-controls button.awbtn-other{padding-left:4px}.aw .awbtn-controls button.awbtn-undo{padding:0 8px}.aw .aw-det-btn{padding:6px 8px}}
/* 极简细框风 + 历史轮次置灰降噪 + 带说明的选项整行可点（全覆盖时隐藏重复按钮） */
.b.ai>.in .aw,#tpa>.aw{border:1px solid var(--line)!important;border-radius:12px!important;background:color-mix(in srgb,var(--card) 84%,transparent);padding:10px 14px}
.b.ai>.in .aw>b,#tpa>.aw>b{display:inline-flex;align-items:center;gap:7px;color:var(--fg);font-weight:600}
.b.ai>.in .aw>b::before,#tpa>.aw>b::before{content:"";width:7px;height:7px;border-radius:50%;background:var(--acc);flex:none}
.b.ai>.in .aw.aw-old{border-color:color-mix(in srgb,var(--line) 75%,transparent)!important;background:color-mix(in srgb,var(--sunk) 55%,transparent);opacity:.74}
.b.ai>.in .aw.aw-old>b{color:var(--mute);font-weight:500}
.b.ai>.in .aw.aw-old>b::before{background:var(--faint)}
.b.ai>.in .aw.aw-old .awfold{color:var(--mute)}
.b.ai>.in .aw.aw-old.fold{padding:7px 12px}
.aw .awbtn-controls button:not(.awbtn-other):not(.awbtn-undo){min-height:32px;border-radius:8px;padding:0 13px;font-size:13px;font-weight:550}
.aw .aw-note:has(.aw-nl-opt){margin:8px 0 6px;padding:0;border-left:0;border-radius:0;background:none;display:flex;flex-direction:column;gap:6px}
.aw .aw-nl-opt{padding:8px 12px;border:1px solid var(--line);border-radius:9px;background:color-mix(in srgb,var(--card) 75%,transparent);color:var(--fg);font-size:13px;line-height:1.45;cursor:pointer;transition:border-color .12s,background-color .12s}
.aw .aw-nl-opt[data-opt-k]::before{content:attr(data-opt-k) " ";font-weight:650;color:var(--mute)}
.aw .aw-nl-opt.rec{border-color:color-mix(in srgb,var(--acc) 60%,var(--line));background:color-mix(in srgb,var(--acc) 10%,transparent)}
.aw .aw-nl-opt.rec[data-opt-k]::before{color:var(--acc)}
.aw .aw-note-choices>.awbtn-controls>button:not(.awbtn-other):not(.awbtn-undo){display:none}
.aw .aw-note-choices>.awbtn-controls{margin-top:4px;justify-content:flex-end}
@media(hover:hover){.aw .aw-nl-opt:hover{border-color:color-mix(in srgb,var(--fg) 26%,var(--line));background:color-mix(in srgb,var(--fg) 5%,transparent)}.aw .aw-nl-opt.rec:hover{border-color:var(--acc);background:color-mix(in srgb,var(--acc) 15%,transparent)}}
.aw .aw-nl-opt:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
@media(max-width:600px),(pointer:coarse){.aw .awbtn-controls button:not(.awbtn-other):not(.awbtn-undo){min-height:40px;padding:0 14px}.aw .aw-nl-opt{min-height:40px;display:flex;align-items:center}}
""".replace("__PEN__", lineicon.css(lineicon.PEN, "14px"))

CARD_JS = r"""
function awItems(card){var out=[];Array.from(card.children).forEach(function(x){
if(x.tagName==="OL"&&x.classList.contains("awaiting-items"))Array.from(x.children).forEach(function(li){if(li.tagName==="LI")out.push(li)});
else if(x.tagName==="SPAN"&&!x.classList.contains("awbtn-controls"))out.push(x)});return out}
function awLiveRows(card){return awItems(card).filter(function(r){return!r.classList.contains("awnone")&&!r.classList.contains("aw-answered")&&!r.classList.contains("aw-ticked")})}
function awRecRows(card){return awItems(card).filter(function(r){return!!r._awRec})}
function awMark(card){var rows=awItems(card),n=0;rows.forEach(function(r){var none=awNoAction(typeof awRowText==="function"?awRowText(r):r.textContent);r.classList[none?"add":"remove"]("awnone");if(!none)n++});card.dataset.awnone=n?"":"1"}
function awAll(e){if(e&&e.preventDefault)e.preventDefault();var b=awLatest(),ps=[];if(!b)return;
awCards(b).forEach(function(card){awRecRows(card).forEach(function(r){ps.push(r._awRec)})});  // 已选/已发的行没有 _awRec，不会被覆盖
ps.forEach(function(p){pdAddAw(p.bid,p.n,p.head,p.text,p.say)})}
function awCardHead(card,bubble){var b=card.querySelector("b");if(!b)return;var n=awLiveRows(card).length,txt=n?"在等你 · "+n+" 件":"没有要你拍的";if(b.textContent!==txt)b.textContent=txt;
var all=card.querySelector(".awall"),want=bubble&&awRecRows(card).length>=2;
if(want&&!all){all=awElement("button","awall","全部按建议");all.type="button";all.onclick=awAll;card.insertBefore(all,card.querySelector(".awfold"))}else if(!want&&all)all.remove()}
function awIsMac(){return typeof navigator!=="undefined"&&/Mac|iPhone|iPad/.test(navigator.platform||navigator.userAgent||"")}
function awSingle(){var b=awLatest(),rows=[];if(!b)return null;awCards(b).forEach(function(card){rows=rows.concat(awLiveRows(card))});return rows.length===1&&rows[0]._awRec||null}
function awHints(){var s=awSingle();if(s&&!matchMedia("(pointer:coarse)").matches)s.btn.dataset.hint=globalThis.towerKeys?.changed('accept')?globalThis.towerKeys.label('accept'):awIsMac()?"⌘↵":"Ctrl+↵"}
// 只在：主输入框有焦点且为空、待发列表和附件都空、卡片里只有一条待拍且带推荐项时，⌘↵（Windows/Linux 是 Ctrl+Enter）= 选推荐项并立即发送；其余情况不接管这个键
function awKey(e){if(e.repeat)return;
if(globalThis.towerKeys?globalThis.towerKeys.action(e)!=='accept':e.key!=="Enter"||e.isComposing||e.keyCode===229||e.altKey||e.shiftKey||(awIsMac()?!(e.metaKey&&!e.ctrlKey):!(e.ctrlKey&&!e.metaKey)))return;
if(!f||!t||document.activeElement!==t||t.value.trim()||(typeof atts!=="undefined"&&atts.length)||pdItems().length||(typeof ppOpen==="function"&&ppOpen())||f.dataset.canSend==="0")return;
var r=awSingle();if(!r)return;e.preventDefault();e.stopImmediatePropagation();
pdAddAw(r.bid,r.n,r.head,r.text,r.say);ready();f.requestSubmit()}
document.addEventListener("keydown",awKey,true);
globalThis.addEventListener?.('tower-keys',awHints);
"""
