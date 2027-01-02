"""awaiting_items.py — 认 AWAITING 条目的编号、把写在一行里的几件拆开。纯文本处理；看板脚本、会话收尾钩子、手机提醒共用。"""
import re

CIRCLED = "①②③④⑤⑥⑦⑧⑨"
MARK = r"(?:[1-9](?:\.(?![0-9])|[、）)])|[①-⑨])"
PATTERN = r"(^|[\s；])(" + MARK + ")"
NUMBER = re.compile(PATTERN)
LINE = re.compile(r"^\s*" + MARK)


def split(text):
    """返回含原序号的至少两件；前缀、跳号、重复号、空项均回退原文。"""
    marks = list(NUMBER.finditer(text))
    if len(marks) < 2 or text[:marks[0].start()].strip():
        return []
    items = []
    for i, m in enumerate(marks):
        marker = m[2]
        n = CIRCLED.index(marker) + 1 if marker in CIRCLED else int(marker[0])
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        item = text[m.start(2):end].rstrip("； \t\r\n")
        if n != i + 1 or not item[len(marker):].strip():
            return []
        items.append(item)
    return items
