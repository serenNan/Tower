"""Claude Code 的排队消息：队伍和退回都以会话记录为准。

按 ↑ 整批退回输入框，记录里每条写一行 popAll；队伍空着时同一个键翻出的是上一条已发的话，所以没有 popAll 就不算退回。"""
import json
import os

from tower_app.features.web.chat import mirror_draft, mirror_send_proof as proof

KEY = "up"
box = mirror_draft.input_text


def waiting(screen, path):
    """-> [(原文, 是否被截短)]，先发的在前；读不到记录返回 None。"""
    if not path or not os.path.exists(path):
        return None
    size = os.path.getsize(path)
    return [(text, False) for text in proof.waiting(path, size, str, None)[0]] if size else []


def mark(screen, path, items):
    return os.path.getsize(path)


def given(screen, path, items, at):
    """按键以后 -> (退回了哪几条的序号, 是不是每条都有了去向)。几条 popAll 可能分次写进来，没交代完就不算齐。"""
    left, back = list(range(len(items))), []
    with open(path, "rb") as f:
        f.seek(at)
        for line in f:
            if b'"queue-operation"' not in line or not line.endswith(b"\n"):
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            op, text = d.get("operation"), d.get("content") or ""
            if d.get("type") != "queue-operation" or op == "enqueue":
                continue
            one = next((i for i in left if op == "dequeue" or items[i][0] == text), None)
            if one is not None:
                left.remove(one)
                if op == "popAll":
                    back.append(one)
    return sorted(back), not left
