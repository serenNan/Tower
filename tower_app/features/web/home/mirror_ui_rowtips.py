"""mirror_ui_rowtips.py — 会话列表行上的两个轻交互：未读外观、空闲折叠的展开记忆。

- 未读：服务端给行加 .unread 与行尾 .uw 蓝点，样式见 mirror_sessions_ui 的 LIST_CSS。
- 空闲折叠：<details class="idlefold" data-key>，展开状态存 localStorage["tower.idleFold"]；列表轮询整段换 HTML 后按 key 还原；
  搜索框有输入时自动展开命中项（只展不改存）。
ROW_JS 并进 mirror_sessions_ui.JS 的闭包（共用 sl / P）。
"""

ROW_CSS = """.side a{position:relative}.side a.unread .nm{font-weight:600}
.side a .uw{position:absolute;left:24px;top:calc(50% + 4px);width:7px;height:7px;margin:0;border-radius:50%;background:var(--done);box-shadow:0 0 0 1.5px var(--side);pointer-events:none}
.side a:has(.row-bottom) .uw{top:calc(6px + .8em + 4px)}
.side .pr.sub>a .uw{left:calc(26px + 14px * var(--parent-depth,1))}
.side details.idlefold{margin:2px 0 0}
.side details.idlefold>summary{display:flex;align-items:center;gap:6px;min-height:34px;padding:6px 10px;border-radius:8px;color:var(--faint);font-size:12.5px;cursor:pointer;list-style:none}
.side details.idlefold>summary::-webkit-details-marker{display:none}
.side details.idlefold>summary:hover{background:color-mix(in srgb,var(--fg) 6%,transparent)}
.side details.idlefold>summary:focus-visible{outline:2px solid var(--acc);outline-offset:2px}
.side details.idlefold .ifn{flex:none}.side details.idlefold .ifn[data-of]::before{content:attr(data-of) " · "}
.side details.idlefold .dicos{display:flex;align-items:center;gap:2px;margin-left:auto}
.side details.idlefold .dot.dico{width:14px;height:14px;opacity:.75}
.side .sl-mark{display:inline-flex;align-items:center;padding:0 4px;background:none;color:var(--faint)}
.side .sl-mark.sl-sug-mark{color:var(--you)}
.side .pr.is-sleep-sug>a,.side .pr.is-sleeping>a{background:color-mix(in srgb,var(--fg) 4%,transparent);color:var(--faint)}
.side .pr.is-sleep-sug>a:hover,.side .pr.is-sleeping>a:hover{background:color-mix(in srgb,var(--fg) 7%,transparent)}
.side .pr.is-sleep-sug>a.sel,.side .pr.is-sleeping>a.sel{background:var(--sel);color:var(--mute)}
.side .pr.is-sleep-sug>a .nm,.side .pr.is-sleep-sug>a .row-no,.side .pr.is-sleeping>a .nm,.side .pr.is-sleeping>a .row-no{color:var(--faint)}
.side .pr.is-sleep-sug>a.sel .nm,.side .pr.is-sleep-sug>a.sel .row-no,.side .pr.is-sleeping>a.sel .nm,.side .pr.is-sleeping>a.sel .row-no{color:var(--mute)}
.side .pr.is-sleep-sug>a>.dot,.side .pr.is-sleeping>a>.dot{opacity:.65}
.side .sl-mark .sl-ico{width:12px;height:12px;fill:none;stroke:currentColor;stroke-width:1.9;stroke-linecap:round;stroke-linejoin:round}
.side details.idlefold .irest{flex:none;color:var(--faint);font-size:11.5px}
.side details.idlefold[open]>summary{color:var(--mute)}"""

ROW_JS = """
var idleOpen=null,idleSilent={},staleOpen={};  // staleOpen：「N 个旧会话」展开着没有，只记在这一页里
function idleStore(){if(idleOpen)return idleOpen;try{idleOpen=JSON.parse(localStorage.getItem("tower.idleFold")||"{}")||{}}catch(e){idleOpen={}}return idleOpen}
function idleSave(k,on){var m=idleStore();if(on)m[k]=1;else delete m[k];try{localStorage.setItem("tower.idleFold",JSON.stringify(m))}catch(e){}}
function idleSet(d,on){if(!d||d.open===on)return;idleSilent[d.dataset.key]=1;d.open=on}  // 程序设的展开不写回存档（轮询后还原）
function idleApply(){if(!sl)return;var m=idleStore();
Array.prototype.forEach.call(sl.querySelectorAll("details.idlefold"),function(d){
idleSet(d,!!m[d.dataset.key]||!!d.querySelector("a.sel"))});
Array.prototype.forEach.call(sl.querySelectorAll("details.stale"),function(d){if(staleOpen[d.dataset.hub]&&!d.open)d.open=true})}
if(sl){sl.addEventListener("toggle",function(e){var d=e.target;if(!d||!d.classList)return;if(d.classList.contains("stale"))staleOpen[d.dataset.hub]=d.open;if(!d.classList.contains("idlefold"))return;
if(idleSilent[d.dataset.key]){delete idleSilent[d.dataset.key];return}idleSave(d.dataset.key,!!d.open)},true);  // toggle 不冒泡，捕获阶段收；人手动点的才存档
sl.addEventListener("click",function(e){if(e.target.closest&&e.target.closest("[data-hub-tab]"))setTimeout(idleApply,0)});
}
if(sl&&window.MutationObserver)new MutationObserver(idleApply).observe(sl,{childList:true});  // 轮询整段换 HTML 后按 key 还原展开
idleApply();
"""
