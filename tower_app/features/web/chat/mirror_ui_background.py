"""Claude 长命令提示小条；复用会话 feed、挂载和刷新机制。"""
import html

from tower_app.features.web.core import mirror_ui_lineicon as lineicon

CSS = """.bgrun{flex:none;display:flex;align-items:center;gap:8px;margin:4px __COL__;padding:6px 10px;border:1px solid var(--line);border-radius:10px;background:var(--sunk);font-size:12px}
.bgrun[hidden]{display:none}.bgrun::before{__CLOCK__;color:var(--mute)}.bgrun-text{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--mute)}
.bgrun-btn{flex:none;min-height:32px;padding:0 8px;border:1px solid var(--line);border-radius:8px;background:var(--card);font:inherit;white-space:nowrap}
.bgrun-btn:disabled{opacity:.5;cursor:default}
@media(pointer:coarse){.bgrun-btn{min-height:40px;padding:0 12px}}""".replace("__CLOCK__", lineicon.css(lineicon.CLOCK, "16px"))


def render(state):
    command = state["command"] if state else ""
    text = f'命令运行中 {state["elapsed"]}：{command}' if state else ""
    return (f'<div class="bgrun" id="bgrun" role="status"{"" if state else " hidden"}>'
            f'<span class="bgrun-text" id="bgrun-text" title="{html.escape(command)}">{html.escape(text)}</span>'
            '<button type="button" class="bgrun-btn" id="bgrun-btn" aria-keyshortcuts="Control+B">转后台（⌃B）</button></div>')


JS = """
// ---- 长命令：按钮和 Ctrl+B 共用动作，当前页不存在小条时不接管快捷键 ----
function bgSet(d){var row=$("bgrun"),txt=$("bgrun-text");if(!row||!txt)return;
row.hidden=!d;txt.textContent=d?"命令运行中 "+d.elapsed+"："+d.command:"";txt.title=d?d.command:""}
hooks.push(function(d){bgSet(d.bgrun)});
function bgSend(){var row=$("bgrun"),b=$("bgrun-btn"),form=$("say");if(!row||row.hidden||!b||b.disabled||!form)return;
var p0=P;b.disabled=true;note.textContent="发送中…";
fetch("/s/"+encodeURIComponent(p0)+"/background",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-Board-Token":form.dataset.tok},body:"{}"})
.then(function(r){return r.text()}).then(function(x){if(p0===P)note.textContent=x})
.catch(function(){if(p0===P)note.textContent="发送失败，网络不通"})
.then(function(){b.disabled=false;if(p0===P)poll()})}
function bgHint(){var button=$("bgrun-btn"),api=globalThis.towerKeys;if(!button||!api)return;
button.textContent='转后台（'+api.label('background')+'）';
if(api.changed('background'))button.removeAttribute('aria-keyshortcuts');else button.setAttribute('aria-keyshortcuts','Control+B')}
globalThis.addEventListener?.('tower-keys',bgHint);
mounts.push(function(){var b=$("bgrun-btn");if(b)b.addEventListener("click",bgSend);bgHint()});
document.addEventListener("keydown",function(e){var row=$("bgrun");
if(!row||row.hidden||(globalThis.towerKeys?globalThis.towerKeys.action(e)!=='background':!e.ctrlKey||e.metaKey||e.altKey||e.shiftKey||e.isComposing||e.keyCode===229||e.key.toLowerCase()!=="b"))return;
e.preventDefault();e.stopImmediatePropagation();if(!e.repeat)bgSend()},true);
"""
