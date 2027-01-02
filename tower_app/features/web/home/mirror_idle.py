"""mirror_idle.py — 会话列表「空闲 N」折叠的服务端部分：挑出该收的行、出 details 片段。

只收「侧栏算下来是空闲灰档、没卡住、没置顶、没选中、没未读、不是子会话」的行；带折叠子会话的父行留在正文，
否则子会话的提醒会被一起藏掉。判定按 hub 分组收，页签过滤照常作用于整个折叠。
不看 status：真实数据里停下的会话多半写「做完」，台账根 pane 又常年标「空闲」却可能正在等你或在跑。
"""
import html

from tower_app.features.web.home.mirror_ui_hub import HUBS

ICON_MAX = 3  # 摘要里最多显示几个运行时小图标
MIN_FOLD = 2  # 同一页签空闲行少于这个数就不折叠
KNOWN = {"claude", "codex", "opencode", "pi", "agy"}
SLEEP_SVG = ('<svg class="sl-ico" viewBox="0 0 24 24" aria-hidden="true">'
             '<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>')


def pick(rows, states, selected, pins, unread_ids, parents=()):
    """rows 是本组已决定显示的行（子会话已被折叠掉的）-> 该收进「空闲 N」的那些：状态是空闲灰档、没卡住。"""
    pins = set(pins)
    parents = set(parents)
    return [p for p in rows if states.get(p["id"]) == "idle" and p["id"] != selected and p["id"] not in pins
            and p["id"] not in unread_ids and p["id"] not in parents and not p.get("nested") and not p.get("stuck")]


def _kind(p):
    agent = str(p.get("agent") or "")
    return agent if agent in KNOWN else "generic"


def fold(rows, key, render, *, label="空闲", cls="idlefold", open_by_default=False):
    """rows 收成一个默认收起的折叠；key 是 localStorage 里记展开状态用的稳定键，render 出一行 HTML。"""
    if not rows:
        return ""
    icons = "".join(f'<i class="dot dico" data-k="{_kind(p)}" aria-hidden="true"></i>' for p in rows[:ICON_MAX])
    rest = f'<span class="irest">+{len(rows) - ICON_MAX}</span>' if len(rows) > ICON_MAX else ""
    count = len(rows)
    sub = str(rows[0].get("hub") or "work")
    hub, name = html.escape(sub, quote=True), dict(HUBS).get(sub, "")
    # 归属放属性里、由样式画出来：搜索按行内文字找，写进正文的话搜「工作」会把整个折叠翻出来
    tag, say = (f' data-of="{name}"', f"{name}，") if name else ("", "")
    opened = " open" if open_by_default else ""
    return (f'<details class="{html.escape(cls, quote=True)}" data-key="{html.escape(str(key), quote=True)}" data-hub="{hub}"{opened}>'
            f'<summary aria-label="{say}{html.escape(label)} {count} 个会话"><span class="ifn"{tag}>{html.escape(label)} {count}</span>'
            f'<span class="dicos">{icons}</span>{rest}</summary>'
            + "".join(render(p) for p in rows) + '</details>')


def by_hub(rows):
    """同一组里的行按归属页签分桶（保持出现顺序），页签过滤才能整折叠一起藏。"""
    out = {}
    for p in rows:
        out.setdefault(p.get("hub", "work"), []).append(p)
    return out.items()
