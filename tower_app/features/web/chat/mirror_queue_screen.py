"""mirror_queue_screen.py — 只能从屏幕上看排队消息的工具（agy、Pi）共用的比对。"""
import re

MORE = re.compile(r"[↑↓] \d+ more")
FOLDED = re.compile(r"\[(?:Image|Pasted text) #?\d+|\[paste #\d+")
TAIL = 40


def squash(text):
    return "".join((text or "").split())


def back(box, texts):
    """输入框里是队伍末尾的哪几条 -> 序号；对不上返回 None。前面几条可能刚被读走，所以逐段比。"""
    have = squash(box)
    if not have:
        return None
    for i in range(len(texts)):
        if squash("\n".join(texts[i:])) == have:
            return list(range(i, len(texts)))
    whole = squash("\n".join(texts))
    lines = [ln for ln in box.splitlines() if ln.strip() and not MORE.search(ln)]
    shown = squash("\n".join(lines))
    if MORE.search(box) and len(shown) >= TAIL and shown in whole:
        return list(range(len(texts)))  # 太高只露出一段
    if FOLDED.search(box):
        parts = [squash(p) for p in re.split(r"\[[^\[\]\n]*#\d+[^\]\n]*\]", box)]
        if any(parts) and all(p in whole for p in parts):
            return list(range(len(texts)))
    return None
