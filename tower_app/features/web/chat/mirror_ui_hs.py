"""mirror_ui_hs.py — 会话页「话术卡片」（mirror_md._hs 渲染的 div.hs）：正文字体卡片 + 整段/分节复制按钮。
复制原文在 data-raw，点击事件委托在 document（长轮询换内容、换会话页都不用重新挂）。"""

HS_CSS = r""".hs{position:relative;margin:0 0 .8em;padding:2.1em 1em .7em;border:1px solid var(--line);border-radius:12px;background:var(--sunk);color:var(--fg);font-size:1em;line-height:1.65}
.hs-t{position:absolute;left:.8em;top:.5em;padding:0 .55em;border-radius:5px;background:var(--fg);color:var(--bg);font-size:.78em;font-weight:600;line-height:1.7}
.hs-l{overflow-wrap:anywhere}
.hs-h{display:flex;align-items:flex-start;gap:.6em;margin-top:.5em;font-weight:650}.hs-h span{flex:1;min-width:0;overflow-wrap:anywhere}
.hsb{flex:none;box-sizing:border-box;width:3.6em;height:1.9em;padding:0;border:1px solid var(--line);border-radius:7px;background:var(--bg);color:var(--mute);font:inherit;font-size:.8em;font-weight:500;text-align:center;cursor:pointer}
.hs-all{position:absolute;right:.6em;top:.4em}
.hsb.ok{color:var(--add-fg)}
.me .hs{background:rgba(127,120,100,.14);border-color:transparent}"""

HS_JS = r"""
if(!window.__tnHs){window.__tnHs=1;  // 委托挂 document：长轮询换消息 DOM、换会话页都不丢
function hsCopy(b,txt){txt=txt.replace(/\*\*|`/g,"");function ok(){b.textContent="✓";b.classList.add("ok");setTimeout(function(){b.textContent="复制";b.classList.remove("ok")},800)}
tnCopy(txt).then(ok,function(){b.textContent="请手动复制"})}
document.addEventListener("click",function(e){var b=e.target.closest&&e.target.closest(".hsb");if(!b)return;var h=b.closest(".hs-s")||b.closest(".hs");if(h)hsCopy(b,h.dataset.raw||"")})}
"""
