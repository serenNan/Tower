"""会话列表顶上的机器人区：重点大卡、按分组排的头像、没启动的折叠。一个机器人都没有时整块不出现。

只出 HTML；选中、分组收起这些每台设备自己的状态由 side_ui 的脚本补，列表刷新后也由它恢复。"""
import html

from tower_app.features.web.core import mirror_icons as icons
from . import avatars, faces, memo_ui, mention, peers, side_ui, snapshot


def _esc(text):
    return html.escape(str(text), quote=True)


def _face(bot, style):
    state = {"running": " s-run", "sleeping": " s-slp", "offline": " s-off"}.get(bot["state"], "")
    mark = f'<i class="n">{bot["waits"]}</i>' if bot["waits"] else ""
    use, art = avatars.html(bot, style, bot["state"])
    return f'<span class="bt-av k-{use} t-{bot["tone"]}{state}">{art}{mark}</span>'


def _label(name):
    """四个字以上从中间断开，头像下面排两行；带空格的、英文名按词断。"""
    cut = len(name) // 2
    return _esc(name) if len(name) < 4 or name.isascii() or " " in name else f"{_esc(name[:cut])}<wbr>{_esc(name[cut:])}"


def _open(bot, cls, body):
    """点开：在线、休眠的是会话链接；没启动的是启动按钮。"""
    tip = _esc(f'{bot["name"]}：{bot["state_label"]}，{bot["note"]}')
    attrs = f'class="{cls}" data-bot="{_esc(bot["id"])}" data-bh="{bot["hub"]}" title="{tip}" aria-label="{tip}"'
    if bot["url"]:
        return f'<a {attrs} data-pid="{_esc(bot["pane"])}" href="{_esc(bot["url"])}">{body}</a>'
    return f'<button type="button" {attrs} data-bt-start>{body}</button>'


def _boss(bot, style):
    return _open(bot, "bt-big", f'{_face(bot, style)}<b class="nm">{_esc(bot["name"])}</b><small>{_esc(bot["note"])}</small>')


def _small(bot, style):
    return _open(bot, "bt-f", f'{_face(bot, style)}<span class="nm">{_label(bot["name"])}</span>')


def _section(key, name, bots, style, hub="", tools="", empty=""):
    """hub 为空的那块（没启动）两边都有，条数按当前页签露一个。"""
    waits = sum(bool(b["waits"]) for b in bots)
    badge = f'<span class="bt-w">{waits} 个等你</span>' if waits else ""
    split = {h: sum(b["hub"] == h for b in bots) for h in ("work", "personal")}
    count = f"<em>{len(bots)}</em>" if hub else f'<em class="c-all">{len(bots)}</em>' + "".join(f'<em class="c-{h}">{n}</em>' for h, n in split.items())
    where = f'data-bh="{hub}"' if hub else " ".join(f'data-{h}="{n}"' for h, n in split.items())
    body = f'<div class="bt-grid">{"".join(_small(b, style) for b in bots)}</div>' if bots else empty
    return (f'<section class="bt-g{"" if hub else " bt-off"}" data-g="{_esc(key)}" {where}><div class="bt-gh">'
            f'<button type="button" data-bt-fold aria-expanded="true">{icons.svg("chevron-down")}<span>{_esc(name)}</span>{count}{badge}</button>{tools}</div>{body}</section>')


def side(groups, items):
    """-> {html, panes: 已经放进机器人区、任务列表里不再列的窗口, waiting: 有事等用户的归属}。"""
    bots, data = snapshot.cards(groups, items, full=False)
    out = {"html": "", "panes": {b["pane"] for b in bots if b["pane"]}, "waiting": {b["hub"] for b in bots if b["waits"]}}
    broken = '<p class="bt-hint">机器人设置读不出来，先按默认显示；修好前改动不会保存</p>' if data["broken"] else ""
    own = [g for g in data["groups"] if g["id"] not in ("work", "personal")]  # 用户自己建的组空着也留着，好往里放
    if not bots and not own:
        out["html"] = broken
        return out
    big = [b for b in bots if b["focus"]]
    rest = [b for b in bots if not b["focus"] and b["state"] != "offline"]
    off = [b for b in bots if not b["focus"] and b["state"] == "offline"]
    parts, count = [], {"work": 0, "personal": 0}
    for g in data["groups"]:
        mine = [b for b in rest if b["group"] == g["id"]]
        if not mine and g not in own:
            continue
        count[g["hub"]] += 2 if g in own else 1  # 只有一组自带的就不显示组名；自己建的总要能管理
        tools = f'<button type="button" class="bt-gm" data-bt-group="{_esc(g["id"])}" aria-label="管理分组 {_esc(g["name"])}">{icons.svg("ellipsis")}</button>'
        parts.append(_section(g["id"], g["name"], mine, data["style"], g["hub"], tools, '<p class="bt-hint">空分组。点机器人名字旁的箭头，选「移到分组」</p>'))
    none = " ".join(h for h in count if not count[h] and all(b["hub"] != h for b in bots))
    out["html"] = (f'<div class="bots" data-live="{int(data["motion"])}" data-all="{sum(count.values())}" data-work="{count["work"]}" data-personal="{count["personal"]}" data-none="{none}">{broken}'
                   + (f'<div class="bt-duo">{"".join(_boss(b, data["style"]) for b in big)}</div>' if big else "") + "".join(parts) + (_section("off", "没启动", off, data["style"]) if off else "")
                   + '</div><div class="bt-tasks">任务会话</div>')
    return out


def chat_css():
    return mention.CSS + side_ui.CSS + peers.CSS + faces.CSS


def chat_js():
    return memo_ui.ask_js() + mention.JS + side_ui.js() + peers.JS + faces.JS
