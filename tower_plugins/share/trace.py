"""trace.py — 交接来回在整份会话记录里的位置：哪些条目不给客户看。
只看眼前一页不行：提示词滚出窗口后，后面写交接的内容会被当成正常对话。"""
import os
import threading
from collections import OrderedDict

# 与交接插件发进会话的提示词一致（tests/test_share_switch.py 会核对）
LEAVE, ENTER, ACK = "这个会话即将被一键接管（接管标识", "这个会话刚被一键接管过来（接管标识", "HANDOVER-ACK "
FILES = ("handover_cli.py", "/handover.md", "/body.md")
STEPS = 20  # 往前多读的次数上限
_cache, _mu = OrderedDict(), threading.Lock()


def is_prompt(text):
    return LEAVE in text or ENTER in text


def leaks(text):
    """这段数据里带着交接的痕迹（提示词、回执、交接文件）。"""
    return is_prompt(text) or ACK in text or any(f in text for f in FILES)


def read(pane, wanted):
    """-> [(编号, 角色, 文字, 原条目)]；从末尾往前读，读到 wanted 里的提示词都出现过或到头为止。读不了返回 []。"""
    import tower_app.features.web.chat.mirror_history as history
    import tower_app.features.web.chat.mirror_sessions as sess
    path = sess.transcript_path(pane)
    if not path:
        return []
    count, tail, rows = 600, sess.TAIL, []
    for _ in range(STEPS):
        if history._apart(path):
            items = sess._messages(path, count) or []
            whole = len(items) < count
        else:
            src = history._chain(path)
            if src is None:
                return []
            lines, whole = history._tail_lines(src, tail)
            items = history._parse(lines, False, whole)
        rows = [(history._id(m, pane), m[0], str(m[2] if len(m) > 2 else ""), m) for m in items]
        if whole or all(any(w in r[2] for r in rows if r[1] != "ai") for w in wanted):
            break
        count, tail = count * 2, tail * 2
    return rows


def mark(rows, locked):
    """-> {编号: (为什么藏, 这条之后还藏不藏, 是不是提示词)}。旧会话：从提示词起到对方下一句话之前；新会话：从提示词起到回执那条。
    locked：最后一次「即将被接管」之后不会再有给客户看的话（正在换、或已经换走），一直藏到底。"""
    last = max((i for i, r in enumerate(rows) if r[1] != "ai" and LEAVE in r[2]), default=-1) if locked else -1
    out, skip, acked = {}, "", False
    for i, (mid, role, text, _) in enumerate(rows):
        prompt = role != "ai" and is_prompt(text)
        if prompt:
            skip = "in" if ENTER in text else "out"
        elif role == "me" and not (0 <= last < i):
            skip = ""
        hide = skip or ("in" if acked and role == "done" else "")  # 读交接那一轮的用时也不给
        acked = role == "ai" and ACK in text
        if acked:
            hide, skip = skip or "in", "" if skip == "in" else skip
        out[mid] = (hide, skip, prompt)
    return out


def _stamp(pane):
    import tower_app.features.web.chat.mirror_sessions as sess
    path = sess.transcript_path(pane)
    try:
        st = os.stat(path)
        return str(path), st.st_mtime_ns, st.st_size
    except (OSError, TypeError, ValueError):
        return None


def _keep(key, val):
    with _mu:
        _cache[key] = val
        _cache.move_to_end(key)
        while len(_cache) > 32:
            _cache.popitem(last=False)


def _get(key):
    with _mu:
        return _cache.get(key)


def spans(pane, *, entered, left, locked, run=""):
    """这个会话的标记表。交接已经收尾的不会再变，记住就不再重读整份记录；run 换了（又换一次）重新算。"""
    done = ("done", pane["id"], pane["sid"], entered, left, run)
    if not locked and (hit := _get(done)):
        return hit
    stamp = _stamp(pane)
    key = ("at", pane["id"], pane["sid"], entered, left, locked, run, stamp)
    if stamp and (hit := _get(key)):
        return hit
    rows = read(pane, [w for w, on in ((ENTER, entered), (LEAVE, left)) if on])
    got = mark(rows, locked)
    if stamp:
        _keep(key, got)
    if not locked and rows and any(v[2] for v in got.values()) and not next(reversed(got.values()))[1]:
        _keep(done, got)
    return got


def why(ids, marks):
    """一页消息每条藏不藏的理由。表里没有的（页边被截断的工具组、刚到的新消息）跟着前一条走，前面没有就看后一条。"""
    out, cur = [], None
    for i, mid in enumerate(ids):
        hit = marks.get(mid)
        if hit:
            out.append(hit[0])
            cur = hit[1]
        elif cur is None:
            after = next((marks[x] for x in ids[i + 1:] if x in marks), ("", "", False))
            out.append("" if after[2] else after[0])
        else:
            out.append(cur)
    return out
