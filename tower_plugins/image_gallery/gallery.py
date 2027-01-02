"""gallery.py — 把一个会话里的图片列成清单。

哪些图算数、链接长什么样，全由画气泡的那份代码说了算：只挑可能带图的消息画一遍，再从里面抄缩略图的链接，
所以画廊里的图和对话里看到的永远一致。只给链接，图片不落盘。"""
import html
import os
import re
import threading
import time
from pathlib import Path

import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.chat import mirror_branch, mirror_bubbles, mirror_history, mirror_img
from tower_app.features.web.chat.mirror_transcript_parse import _parse
from tower_app.features.web.core.mirror_transcript import _tail_lines

LOG_MAX_BYTES = 256 * 1024
MAX_READ_BYTES = 24 * 1024 * 1024  # 只往回看这么多：再早的在对话里往上翻
MAX_IMAGES = 600
KEEP = 16
HINT = re.compile(r"\.(?:png|jpe?g|webp|gif)(?![\w.])", re.I)
SHOT = re.compile(r'<a\b[^>]*\bclass="(?:[^"]* )?shot(?: [^"]*)?"[^>]*>\s*(?:<img\b[^>]*>)?')
ATTR = re.compile(r'\b(href|alt|data-cap)="([^"]*)"')
_LOCK = threading.Lock()
_CACHE = {}  # (记录文件, 窗口) -> (版本, 结果)；链接里带窗口号，换了窗口不能共用


def _log(step, detail):
    path = Path(os.getenv("TOWER_IMAGE_GALLERY_LOG", "").strip() or Path(__file__).resolve().parents[2] / ".local/image-gallery.log")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            path.replace(path.with_suffix(".log.1"))
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%F %T')} | {step} | {detail}\n")
    except OSError:
        pass


def _pane(pane_id):
    for _, rows in sess.sessions(stale_ok=True) or []:
        for row in rows or []:
            if row.get("id") == pane_id:
                return row
    return None


def _read(path):
    """-> (消息, 是否读全)。"""
    if mirror_history._apart(path):
        return sess._messages(path, 5000, False) or [], False  # 有的读法自己封了顶又不说，一律当没读全
    src = mirror_history._chain(path)
    if src is None:
        raise OSError("历史来源不可用")
    lines, whole = _tail_lines(src, min(max(mirror_history._size(src), sess.TAIL), MAX_READ_BYTES))
    return _parse(lines, False, whole, tools=False), whole


def _shots(m, pane):
    """一条消息 -> [(链接, 说明)]。"""
    imgs = m[4] if len(m) > 4 and m[4] else ()
    if m[0] not in ("me", "ai", "peer") or not imgs and not HINT.search(m[2] or ""):
        return "", []
    bid, page = mirror_bubbles._bubble(*m[:4], len(imgs), pane["id"], None,
                                       m[5] if len(m) > 5 and m[0] != "peer" and ai.apart(pane) else None,
                                       source_id=m[6].get("id") if len(m) > 6 and isinstance(m[6], dict) else None)
    out = []
    for tag in SHOT.findall(page):
        got = {k: html.unescape(v) for k, v in ATTR.findall(tag)}
        if got.get("href"):
            alt = got.get("alt", "")
            out.append((got["href"], got.get("data-cap") or ("" if alt == "截图" else alt)))
    return bid, out


def collect(items, pane):
    """-> 新的在前的图片清单；同一张图多次出现只留最近一次。"""
    out, seen, held = [], set(), []
    for m in reversed(items):
        bid, shots = _shots(m, pane)
        if shots and len(m) > 4 and m[4]:
            held.append((bid, m[4]))
        for src, cap in reversed(shots):
            if src in seen or len(out) >= MAX_IMAGES:
                continue
            seen.add(src)
            out.append({"id": bid, "src": src, "cap": cap, "who": "me" if m[0] == "me" else "ai", "t": sess._stamp(m[3])})
        if len(out) >= MAX_IMAGES:
            break
    for bid, imgs in reversed(held):  # 马上就要出缩略图：趁手上有就记住，免得每张图都把整份记录重读一遍；新的最后记，放不下时先忘旧的
        mirror_img.remember(mirror_img.url(pane["id"]), pane.get("sid"), bid, imgs)
    return out, len(out) >= MAX_IMAGES


def listing(pane_id):
    """-> {"ok", "items", "partial"}；partial = 更早的图没列进来。"""
    began = time.monotonic()
    try:
        pane = _pane(pane_id)
        path = sess.transcript_path(pane) if pane else None
        if not path:
            return {"ok": True, "items": [], "partial": False}
        st = os.stat(path) if isinstance(path, (str, os.PathLike)) and os.path.exists(path) else None
        version = (st.st_mtime_ns, st.st_size, mirror_branch.REVISION) if st else None
        with _LOCK:
            hit = _CACHE.get((str(path), pane_id))
        if hit and version and hit[0] == version:
            return hit[1]
        rows, whole = _read(path)
        items, cut = collect(rows, pane)
    except Exception as err:  # 读坏了只说这块不可用，不影响会话页
        _log("失败", f"pane={re.sub(r'[^0-9A-Za-z:_-]', '_', pane_id)[:64]} {type(err).__name__}")
        return {"ok": False, "error": "图片清单读不出来，请稍后再试"}
    got = {"ok": True, "items": items, "partial": cut or not whole}
    if version:
        with _LOCK:
            _CACHE.pop((str(path), pane_id), None)
            _CACHE[str(path), pane_id] = version, got
            while len(_CACHE) > KEEP:
                _CACHE.pop(next(iter(_CACHE)))
    _log("列出", f"pane={pane_id[:64]} 图片={len(items)} 读全={whole} 毫秒={int((time.monotonic() - began) * 1000)}")
    return got
