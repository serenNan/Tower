"""agy 的排队消息：只在屏幕上看得到，每条一行「▸ 首行」，长的截短成「...」。

按 ↑ 整批退回输入框。队伍空着时 ↑ 翻出上一条已发的话，所以还要看对话区有没有多出这条「> 原文」。"""
import re

from tower_app.features.web.chat.mirror_queue_screen import back, squash
from tower_plugins.ai_agy.switch import ANSI, RULE, _plain

KEY = "up"
FOOT = re.compile(r"^\s*press (?:up|↑) to edit queued messages\b", re.I)
SEND_KEY = re.compile(r"\s*\((?:ctrl|alt)\+[a-z0-9] to send immediately\)\s*$", re.I)


def _edges(plain):
    """输入框上下两条横线；有后台任务时框下面还多一块任务列表，也带一条横线。"""
    rules = [i for i, ln in enumerate(plain) if RULE.match(ln)]
    for top, bottom in reversed(list(zip(rules, rules[1:]))):
        if top + 1 < bottom and plain[top + 1].lstrip().startswith(">"):
            return top, bottom
    return None


def _read(screen):
    raw = (screen or "").splitlines()
    plain = [ANSI.sub("", ln) for ln in raw]
    return raw, plain, _edges(plain)


def box(screen):
    raw, plain, edges = _read(screen)
    if not edges:
        return None
    lines = [_plain(ln).strip() for ln in raw[edges[0] + 1:edges[1]]]
    lines[0] = re.sub(r"^>\s?", "", lines[0])
    return "\n".join(ln for ln in lines if ln)


def waiting(screen, path):
    _, plain, edges = _read(screen)
    if not edges:
        return None
    if not any(FOOT.match(ln) for ln in plain[edges[1] + 1:]):
        return []
    out = []
    for line in reversed(plain[:edges[0]]):
        text = line.strip()
        if text.startswith("▸ ") and not text.startswith("▸ Thought for "):
            row = SEND_KEY.sub("", text[2:]).rstrip()
            out.append((row[:-3].rstrip(), True) if row.endswith("...") else (row, False))
        elif out or text:
            break
    return out[::-1] or None


def _taken(screen, items):
    """对话区里以第一条开头的「> 原文」有几条。"""
    _, plain, edges = _read(screen)
    first = squash(items[0][1].splitlines()[0])
    rows = [squash(ln.strip()[2:]) for ln in plain[:edges[0] if edges else 0] if ln.strip().startswith("> ")]
    return sum(1 for row in rows if row and (row.startswith(first) or first.startswith(row)))


def mark(screen, path, items):
    return _taken(screen, items)


def given(screen, path, items, at):
    if waiting(screen, path) != []:
        return None, False
    if _taken(screen, items) > at:
        return [], True
    got = back(box(screen) or "", [text for _, text in items])
    return got, got is not None
