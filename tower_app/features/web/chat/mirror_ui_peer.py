"""mirror_ui_peer.py — 别的 agent 用 msg.py say 直发过来的消息，在会话流里只占一行
（编号色块 + 会话名 + 首行摘要 + 时间），点一下展开全文，正文挂在色块下面的细线上；不画成「你」的气泡、也不铺开占版面。
显示方式由 mirror_bubbles.PEER_MSG_MODE 定（fold 折叠 / hide 不显示 / card 常开整卡），这里只管样式和点击。
外层类名 pline 换过一次（原来叫 pm）：开着没刷新的页面还留着旧样式，同名会新旧两套叠在一起。
点会话名或展开后的「去这个会话」沿用 A 风格已有的跳会话机制（mirror_ui_a 的 jumpTo），不展开这一行。"""
import re
import zlib

from tower_app.features.web.core import mirror_ui_lineicon as lineicon

TINTS = ("acc", "run", "wait", "old")  # 色块颜色取自主题变量，换主题跟着变


def letter(who):
    """色块里的字：「#B 登录页」取 B，没编号取名字第一个字。"""
    code = re.match(r"#(\w{1,3})", who.strip())
    return code[1].upper() if code else (who.strip() or "?")[0]


def tint(who):
    """同一个会话每次同色：有编号按编号算，改了标题也不变色。"""
    return zlib.crc32(letter(who).encode()) % len(TINTS)


CSS = (r"""/* 别的 agent 直发：默认折一行 */
.chat .b.peer.pline{align-self:stretch;max-width:none;margin-top:-2px;padding:0;border:0;border-radius:0;background:none;color:var(--fg);font-size:var(--fz-s)}
.chat .b.peer.pline+.b.peer.pline{margin-top:-6px}
.chat .b.peer.pline::before{content:none}
.chat .b.peer.pline .pmd{margin:0}
.chat .b.peer.pline summary,.chat .b.peer.pline .pmh{display:flex;align-items:center;gap:8px;min-width:0;height:34px;margin:0 -8px;padding:0 8px;border-radius:var(--r-sm)}
.chat .b.peer.pline summary{list-style:none;cursor:pointer;user-select:none;-webkit-user-select:none}
.chat .b.peer.pline summary::-webkit-details-marker{display:none}
.chat .b.peer.pline summary::after{__CHEV__;color:var(--faint);transition:transform .16s ease}
.chat .b.peer.pline .pmd[open]>summary::after{transform:rotate(90deg)}
.chat .b.peer.pline summary:hover{background:var(--sunk)}
.chat .b.peer.pline :focus-visible{outline:2px solid var(--acc);outline-offset:1px}
.chat .b.peer.pline .pa{flex:none;display:grid;place-items:center;width:22px;height:22px;border-radius:var(--r-sm);font:700 var(--fz-xs)/1 var(--sans);color:var(--pk);background:color-mix(in srgb,var(--pk) 16%,transparent)}
.chat .b.peer.pline .who{flex:0 1 auto;min-width:0;max-width:52%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font:600 var(--fz-s)/1.6 var(--sans);color:var(--fg)}
.chat .b.peer.pline .who::before,.chat .b.peer.pline .who::after{content:none}
.chat .b.peer.pline .who:hover{color:var(--acc);text-decoration:underline;text-underline-offset:3px}
.chat .b.peer.pline .pp{display:none}  /* 窗口号只给点击跳转用 */
.chat .b.peer.pline .ps{flex:1 1 0;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--mute)}
.chat .b.peer.pline .pt{flex:none;margin-left:auto;font-size:var(--fz-xs);color:var(--faint);font-variant-numeric:tabular-nums}
.chat .b.peer.pline .pmd[open] .ps{visibility:hidden}
.chat .b.peer.pline .pmd[open]{position:relative;padding-bottom:6px}
.chat .b.peer.pline .pmd[open]::before{content:"";position:absolute;left:10px;top:36px;bottom:6px;width:2px;border-radius:1px;background:color-mix(in srgb,var(--pk) 45%,transparent)}
.chat .b.peer.pline .in{margin:2px 0 0;padding:2px 0 2px 30px;border:0;color:var(--fg);font-size:var(--fz-s)}
.chat .b.peer.pline .go{display:inline-flex;align-items:center;gap:5px;max-width:none;height:32px;margin:8px 0 2px 30px;padding:0 12px;border:1px solid var(--line);border-radius:var(--r-sm);background:none;color:var(--mute);font-weight:400;cursor:pointer}
.chat .b.peer.pline .go::before{__GO__}
.chat .b.peer.pline .go:hover{color:var(--fg);background:var(--sunk);text-decoration:none}
body.emb .chat .b.peer.pline .go{display:none}  /* 嵌入页没有左栏，跳不了 */
/* 触屏：能点的都够 40 高，不留点过的灰底 */
@media (pointer:coarse){.chat .b.peer.pline summary{height:40px}.chat .b.peer.pline summary>.who{line-height:40px}.chat .b.peer.pline .pmd[open]::before{top:42px}.chat .b.peer.pline .go{height:40px}.chat .b.peer.pline summary:hover{background:none}}
@media (max-width:600px){.chat .b.peer.pline .pt{display:none}.chat .b.peer.pline .who{max-width:46%}.chat .b.peer.pline .go{max-width:none}}
""".replace("__CHEV__", lineicon.css(lineicon.CHEV, "16px")).replace("__GO__", lineicon.css(lineicon.GO, "14px"))
       + "".join(f".chat .b.peer.pline.c{i}{{--pk:var(--{name})}}" for i, name in enumerate(TINTS)))

JS = r"""
mounts.push(function(){if(!c||c.pmBound)return;c.pmBound=1;c.addEventListener("click",function(e){var w=e.target.closest&&e.target.closest(".peer.pline .who[data-from]");if(w)e.preventDefault()})});  // 点名字只跳会话，不顺手展开这一行
"""
