"""ui_modal.py — 会话页顶栏「分享」按钮与分享管理弹窗的样式（脚本见 ui_modal_js）。
按钮只在有主站令牌且会话 ID 已就绪时渲染；弹窗由脚本点击时挂到 body，沿用会话页 CSS 变量，明暗两套自动适配。
会话页 CSP 允许内联脚本/样式且 connect-src 'self'，这里照其他顶栏按钮的做法内联，不引任何外部资源。"""
import html

from .ui_modal_js import JS

E = html.escape

ICON = ('<svg class="shico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 15V4M8 8l4-4 4 4M5 12v6.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V12"/></svg>')

CSS = """.shico{width:19px;height:19px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.shproxy{display:none;gap:10px;align-items:center}.shproxy .shico{width:18px;height:18px;flex:none}
@media (max-width:600px){:where(html:not(.mac-browser-open)){.head.hm .sharebtn{display:none!important}.head.hm .shproxy{display:flex}}}
.sh-ov{position:fixed;inset:0;z-index:62;display:flex;align-items:center;justify-content:center;padding:16px;background:rgba(0,0,0,.45);pointer-events:auto}
.sh-ov [hidden]{display:none!important}
.sh-box{width:min(560px,100%);max-height:calc(100dvh - 32px);overflow:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;padding:14px 16px 16px;border:1px solid var(--line);border-radius:14px;background:var(--bg);color:var(--fg);box-shadow:0 12px 40px #0003;box-sizing:border-box;font-size:14px;line-height:1.5}
.sh-hd{display:flex;align-items:center;justify-content:space-between;margin-bottom:10px}.sh-hd h3{margin:0;font:600 16px/1.4 var(--sans)}
.sh-x{width:32px;height:32px;border:0;border-radius:8px;background:none;color:var(--mute);font-size:22px;line-height:1}.sh-x:hover{background:var(--sunk)}
.sh-net{display:flex;align-items:flex-start;gap:8px;padding:8px 10px;border-radius:10px;background:var(--sunk);font-size:13px;overflow-wrap:anywhere}
.sh-net small{display:block;color:var(--mute);font-size:12px}.sh-net.bad{background:var(--acc-soft);color:var(--old)}.sh-net.bad small{color:var(--old);opacity:.85}
.sh-dot{flex:none;width:9px;height:9px;margin-top:5px;border-radius:50%;background:var(--run)}.sh-net.bad .sh-dot{background:var(--old)}
.sh-msg{min-height:0;margin:8px 0 0;font-size:13px;color:var(--old);overflow-wrap:anywhere}.sh-msg:empty{display:none}.sh-msg[data-ok="1"]{color:var(--run)}
.sh-lb{margin:14px 0 6px;font-size:12px;font-weight:600;color:var(--mute)}.sh-lb.warn{color:var(--wait)}
.sh-made{margin-top:10px;padding:10px 12px;border:1px solid var(--run);border-radius:10px;background:var(--sunk)}
.sh-made small{display:block;margin:2px 0 8px;color:var(--mute);font-size:12px}
.sh-copy{display:flex;gap:8px}.sh-copy input{flex:1;min-width:0;height:36px;padding:0 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font:12.5px var(--mono)}
.sh-card{margin-top:8px;padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card)}
.sh-card.q{border-color:var(--wait);background:var(--waitbg)}
.sh-ct{display:flex;align-items:center;justify-content:space-between;gap:8px}.sh-ct b{min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.sh-ct small{color:var(--faint);flex:none}
.sh-st{flex:none;font-size:12px;color:var(--run)}.sh-st[data-s="已暂停"]{color:var(--wait)}.sh-st[data-s="已过期"]{color:var(--old)}
.sh-bgs{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}.sh-bg{padding:1px 8px;border-radius:10px;background:var(--sunk);color:var(--mute);font-size:12px}.sh-bg.w{background:var(--acc-soft);color:var(--old)}
.sh-br{display:flex;flex-direction:column;gap:3px;margin-top:10px;padding-top:8px;border-top:1px solid var(--line)}.sh-br small{color:var(--mute);font-size:12px;overflow-wrap:anywhere}
.sh-qt{margin:6px 0 0;white-space:pre-wrap;overflow-wrap:anywhere;max-height:12em;overflow:auto}
.sh-seg{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}.sh-seg .sh-b.on{border-color:var(--fg);background:var(--fg);color:var(--bg);font-weight:600;opacity:1}
.sh-acts{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:8px;margin-top:10px}
.sh-b{min-height:34px;padding:0 14px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--fg);font:inherit;font-size:13px;cursor:pointer}
.sh-b.pri{border-color:var(--fg);background:var(--fg);color:var(--bg);font-weight:600}.sh-b.dng{color:var(--old)}.sh-b:disabled{opacity:.45;cursor:default}
.sh-sl{margin-top:8px;color:var(--mute);font-size:12px;font-weight:600}.sh-pan{margin-top:10px;padding:10px 12px;border-radius:10px;background:var(--sunk)}.sh-pan .sh-sl{margin-top:0}.sh-pan .sh-sl.sh-gap{margin-top:10px}.sh-pan .sh-opt{margin-top:8px}a.sh-b{display:inline-flex;align-items:center;text-decoration:none}.sh-pan small{display:block;margin-top:8px;color:var(--mute);font-size:12px}.sh-b.cur{background:var(--sunk);font-weight:600}.sh-b:not(:disabled):not(.pri):not(.on):hover{background:var(--sunk)}
.sh-new{margin-top:14px;border-top:1px solid var(--line);padding-top:10px}.sh-new>summary{cursor:pointer;font-weight:600;list-style:none}.sh-new>summary::-webkit-details-marker{display:none}
.sh-new>summary::before{content:"＋ ";color:var(--mute)}.sh-new[open]>summary::before{content:"－ "}
.sh-ed{margin-top:8px}.sh-ed:empty{display:none}
.sh-perm{display:flex;flex-direction:column;gap:6px}.sh-perm .sh-lb:first-child{margin-top:8px}
.sh-sub{display:flex;flex-direction:column;gap:6px;margin:2px 0 0 14px;padding-left:10px;border-left:2px solid var(--line)}.sh-sub .sh-lb{margin:2px 0}
.sh-opt{display:flex;align-items:flex-start;gap:8px;min-height:32px;cursor:pointer}.sh-opt input{flex:none;margin:4px 0 0;accent-color:var(--acc)}
.sh-opt span{display:flex;flex-direction:column}.sh-opt small,.sh-fld small{color:var(--mute);font-size:12px}
.sh-fld{display:flex;flex-direction:column;gap:3px;font-size:13px;color:var(--mute);min-width:0}
.sh-fld input,.sh-fld select{height:36px;padding:0 10px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font:inherit;min-width:0}
.sh-two{display:grid;grid-template-columns:1fr 1fr;gap:10px}
@media (max-width:520px){.sh-b{min-height:40px}.sh-card>.sh-acts{gap:6px}.sh-card>.sh-acts>.sh-b{padding:0 8px}.sh-ov{align-items:flex-end;padding:0}.sh-box{border-radius:14px 14px 0 0;max-height:92dvh;padding-bottom:calc(16px + env(safe-area-inset-bottom))}.sh-two{grid-template-columns:1fr}}"""


def button(pane_id):
    """顶栏图标按钮；pane_id 为空不渲染。点击由脚本接管（document 级委托，切会话后照常可用）。"""
    pane = str(pane_id or "")
    if not pane:
        return ""
    return (f'<button type="button" class="pill ico sharebtn" data-share-pane="{E(pane)}" title="分享这个会话" '
            f'aria-label="分享这个会话">{ICON}</button>')


def menu_item(pane_id):
    """窄屏「···」菜单里的同名入口（窄屏顶栏不放这枚图标）。"""
    pane = str(pane_id or "")
    if not pane:
        return ""
    return f'<button type="button" class="mi shproxy" data-share-pane="{E(pane)}">{ICON}<span class="mt">分享会话</span></button>'
