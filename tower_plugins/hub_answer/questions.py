"""questions.py — 一个总管名下，哪些会话正等用户拍板、问的是什么。
正文取会话最后一条回复里的 AWAITING；正弹着选择题的取确认框。只读，不碰终端。"""
import hashlib
import os
import re
import threading
import time

import board_status
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.web.core.mirror_approve as appr
from tower_app.features.web.chat import awaiting_done, awaiting_items, mirror_awaiting
from tower_app.features.web.chat import mirror_send_receipts as receipt
from tower_app.features.web.core.mirror_mask import mask
from tower_plugins.bots import snapshot, store
from tower_plugins.hub_answer import refs

BUSY = "在跑"
_MARK = re.compile(r"^\s*(?:\d{1,2}[.、)）](?!\d)|[①-⑨])")  # 公用的只认一位数，这里清单可能超过九件
CARD_TTL = 8
TODO = "你做"  # 让用户自己去办的事，没有答案可送
_texts = {}  # 会话记录 -> (修改时刻, 大小, 最后一条回复)
_cards = {}  # 会话 -> (会话号, 读屏时刻, 弹着的框)
_answered = {}  # (会话号, 这一轮, 条目键)：刚答过，对方还没来得及开跑
_lock = threading.Lock()


def boss_hub(pane):
    """这个会话是总管就给它的归属（work / personal），不是给空串。"""
    name = str(pane.get("name") or "").strip()
    data = store.load()
    bot = next((b for b in data["bots"].values() if b["name"] == name), None) or store.guess(name, data["gone"])
    return bot["hub"] if bot and bot["boss"] else ""


def _sha(*parts):
    return hashlib.sha1("\0".join(parts).encode()).hexdigest()[:12]


def last_reply(pane):
    """最后一条回复的原文；记录文件没变就用上次读的。"""
    path = sess.transcript_path(pane)
    if not path:
        return ""
    try:
        stat = os.stat(path)
        sig = stat.st_mtime_ns, stat.st_size
    except OSError:
        sig = None  # 不是普通文件的会话记录：每次现读
    hit = _texts.get(str(path))
    if sig and hit and hit[0] == sig:
        return hit[1]
    said = sess.messages(path)
    if said is None:  # 这一下没读出来：不记，下次再读
        return ""
    text = said[-1][2] if said and said[-1][0] == "ai" else ""  # 最后一句是用户说的：已经回过它了
    if len(_texts) > 200:
        _texts.clear()
    if sig:
        _texts[str(path)] = sig, text
    return text


def _number(item):
    """原文写的编号；没写给 0。"""
    mark = (_MARK.match(item) or [""])[0].strip()
    return 0 if not mark else awaiting_items.CIRCLED.index(mark) + 1 if mark in awaiting_items.CIRCLED else int(re.match(r"\d+", mark)[0])


def _entries(text):
    """AWAITING 块 -> [(条目, [缩进说明])]；比条目缩得更深的行都是上一条的说明，写了编号的也是。"""
    lines = text.splitlines()
    at = next((i for i in range(len(lines) - 1, -1, -1) if board_status.AWAIT_RE.fullmatch(lines[i])), None)
    if at is None:
        return []
    first = board_status.AWAIT_RE.fullmatch(lines[at])[1].strip()
    out, edge = [(x, []) for x in (awaiting_items.split(first) or [first])] if first else [], 0
    for line in lines[at + 1:]:
        depth = len(line) - len(line.lstrip())
        edge = edge if out else depth
        if board_status.ITEM_RE.fullmatch(line) and depth <= edge:
            out.append((line.strip(), []))
        elif out and depth > edge and board_status.NOTE_RE.match(line):
            out[-1][1].append(mirror_awaiting.NOTE_BULLET.sub("", line.strip()))
        else:
            break
    return out


def _body(text):
    """AWAITING 前面的正文。"""
    lines = text.splitlines()
    at = next((i for i in range(len(lines) - 1, -1, -1) if board_status.AWAIT_RE.fullmatch(lines[i])), len(lines))
    return "\n".join(lines[:at])


def _waiting(pane, todo=False, links=False, include_other=False):
    text = last_reply(pane)
    turn, done, asks, parts = _sha(text), awaiting_done.marks(pane.get("sid")), [], []
    for at, (item, notes) in enumerate(_entries(text), 1):
        words = _MARK.sub("", item, count=1).strip()
        key = awaiting_done.key(item)
        if (not words or words.lower() in mirror_awaiting.NONE or words.startswith(TODO) and not todo or mirror_awaiting.NOACT.match(words)
                or (not include_other and mirror_awaiting.is_other(item)) or key in done or (pane.get("sid"), turn, key) in _answered or any(a["key"] == key for a in asks)):
            continue
        asks.append({"key": key, "n": _number(item) or at, "text": mask(words), "notes": [mask(x) for x in notes], **({"todo": True} if words.startswith(TODO) else {})})
        parts.append((item, notes))
    if links:
        _attach(asks, parts, _body(text), pane)
    return turn, asks


def _attach(asks, parts, body, pane):
    """附件认不出来只是少几张小卡，问题照样要列。"""
    try:
        refs.attach(asks, parts, body, pane)
    except Exception as exc:  # noqa: BLE001
        print(f"[hub-answer] 附件没认出来：{pane['id']} {type(exc).__name__}: {str(exc)[:120]}", flush=True)


def _card(pane, fresh):
    """读框要抓一次屏：列问题时几秒内用同一份，送答案前一定现读。"""
    hit = _cards.get(pane["id"])
    if not fresh and hit and hit[0] == pane.get("sid") and 0 <= time.monotonic() - hit[1] < CARD_TTL:
        return hit[2]
    card = appr.card(pane)
    if len(_cards) > 100:
        _cards.clear()
    _cards[pane["id"]] = pane.get("sid"), time.monotonic(), card
    return card


def _blocked(pane, fresh):
    """弹着的框。只有一道单选的提问能在这里答，其余（权限确认、多选、一次几道）要看着原会话答。"""
    card = _card(pane, fresh)
    if not card:
        return "", []
    opts = [{"n": o["n"], "t": o["t"], "d": o.get("d", "")} for o in card["opts"] if not o.get("type")]
    key = _sha(str(card.get("id") or ""), card["q"], *[o["t"] for o in opts])
    plain = bool(card.get("id") and opts and not card.get("multi") and not card.get("review") and len(card.get("qs") or ()) < 2)
    if (pane.get("sid"), key, key) in _answered:
        return key, []
    return key, [{"key": key, "n": 1, "text": card["q"] or "弹着一个确认框", "notes": [], "opts": opts if plain else [],
                  "id": card.get("id"),
                  "free": bool(plain and card.get("free")), "visit": not plain}]


def read(pane, fresh=False, todo=False, links=False, include_other=False):
    """-> 这条会话现在问的一组；没在问给 None。fresh：要送答案了，弹着的框现读。
    todo：连「你做」的也带上（标 todo），给能回「做完了」的地方用。
    include_other：连「等指令/等别的会话完成」等等待态条目也一并带上。
    links：每条问题带上能点开的讲解页、文件、图片、网址（refs，正文里的在最后一条的 also）；送答案时不用。"""
    if not pane.get("sid") or pane.get("sleeping") or pane.get("readonly") or pane.get("status") == BUSY:
        return None
    blocked = pane.get("status") == appr.BLOCKED
    turn, asks = _blocked(pane, fresh) if blocked else _waiting(pane, todo, links, include_other)
    if links and blocked and asks:
        _attach(asks, [("", [])], _body(last_reply(pane)), pane)
    if not asks:
        return None
    return {"pane": pane["id"], "name": mask(str(pane.get("name") or pane["id"])), "identity": receipt.identity(pane),
            "blocked": blocked, "turn": turn, "asks": asks}


def listing(hub):
    """这个归属下正等用户的会话，先后次序同会话列表；读不到会话列表给 None。"""
    data = snapshot.snapshot()
    groups = sess.sessions(stale_ok=True) if data else None
    if groups is None:
        return None
    panes = {p["id"]: p for _, ps in groups for p in ps}
    rows = [read(panes[t["id"]], todo=True, links=True, include_other=True) for t in data["tasks"]
            if t["hub"] == hub and t.get("state") not in ("sleeping", "running") and t["id"] in panes]
    return [r for r in rows if r]


def claim(pane, turn, keys):
    """占住这几件，免得两台设备同时答；有一件已被占就一件都不占。"""
    marks = [(pane.get("sid"), turn, k) for k in keys]
    with _lock:
        if any(m in _answered for m in marks):
            return False
        while len(_answered) > 300:
            _answered.pop(next(iter(_answered)))
        _answered.update(dict.fromkeys(marks, True))
    return True


def release(pane, turn, keys):
    with _lock:
        for k in keys:
            _answered.pop((pane.get("sid"), turn, k), None)
