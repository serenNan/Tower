"""会话源历史按需翻页：默认尾窗可小，历史可达范围不设固定封顶。"""
import os
import tower_app.features.sessions.ai as ai
from tower_app.features.web.core.mirror_mask import display
from tower_app.features.web.core.mirror_transcript import _tail_lines
from tower_app.features.web.chat.mirror_question_marks import item_id as _id, turn_marks as marks_of
from tower_app.features.web.chat.mirror_transcript_parse import _parse, _parse_objs
import tower_app.features.web.chat.mirror_question_index as mirror_question_index
import tower_app.features.web.chat.mirror_branch as mirror_branch

_QCACHE = {}
_QMAX_BATCH = 240
_Q_TEXT_MAX = 120
_Q_RECENT = 20  # 左侧提问目录只列最近 20 轮


def _apart(path):
    """不是逐行 JSON 的普通文件，要用它自己的读法。"""
    return bool(ai.owner(path))


def _chain(path):
    """Codex 分页段 → 段落链（翻页要跨段）；其他 runtime / 非 codex 返回原路径。
    出错链是空 list（假值），不能 `or path`：那会退回读整份叶子文件，把父段分叉后的尾巴当历史。"""
    from tower_app.features.web.core.mirror_transcript import chain as transcript_chain
    got = transcript_chain(path)
    if got is None:
        return path
    return got if (not got.error and got) else None  # None = 不可翻页（fail closed，调用方报错）


def _size(src):
    """源的字节总长（段落链按各段区间相加），翻页窗口涨到这里就没有更早的内容了。"""
    if isinstance(src, str):
        try:
            import os
            return max(1, os.path.getsize(src))
        except OSError:
            return 1
    return max(1, sum(seg.end - seg.start for seg in src))


def _q_summary(text):
    s = " ".join(display(text or "").split())
    return s[:_Q_TEXT_MAX] + "…" if len(s) > _Q_TEXT_MAX else s


def questions(path, pane):
    """最近 20 轮用户提问目录和总问数（只含 id/text/t/shots/mark，不渲染气泡 HTML），供左侧刻度条和提问目录跳转。

    ``mark`` 是这一问的轮次语义（``aw`` = 有据地回了上一张在等你卡），空串是普通问；
    只列最近 20 轮，未加载的历史也能从索引知道哪条带标记；点击一律回本人原文，不带回答 id。
    """
    import tower_app.features.web.chat.mirror_sessions as sess
    if not path:
        return {"questions": []}
    cache_key = None
    try:
        if isinstance(path, str) and not _apart(path):
            st = os.stat(path)
            cache_key = (path, pane.get("agent") or "", st.st_mtime_ns, st.st_size, mirror_branch.REVISION)
            hit = _QCACHE.get(cache_key)
            if hit is not None:
                return {"questions": hit[0], "total": hit[1]}
        if _apart(path):
            items = sess._messages(path, 5000, False) or []
        else:
            src = _chain(path)
            if src is None:
                return {"questions": []}
            if isinstance(src, str) and pane.get("agent") == "claude":
                items = _parse_objs(mirror_question_index.rows(src), tools=False)
            else:
                lines, whole = _tail_lines(src, max(_size(src), sess.TAIL))
                items = _parse(lines, False, whole, tools=False)
    except (OSError, TypeError, ValueError):
        return {"questions": []}
    out = []
    for m in items:
        if m[0] != "me":
            continue
        out.append({
            "id": _id(m, pane),
            "text": _q_summary(m[2] if len(m) > 2 else ""),
            "t": sess._stamp(m[3] if len(m) > 3 else ""),
            "shots": len(m[4]) if len(m) > 4 and m[4] else 0,
            "mark": "",
        })
    total, out = len(out), out[-_Q_RECENT:]
    # 只给最近 20 轮算轮次语义：跳过更早的条目，不为已经列不上的历史反复渲染正文
    me_at = [i for i, m in enumerate(items) if m[0] == "me"]
    # 最早可见的追问也要读到它上一轮 AI 给出的选项。
    start = me_at[-_Q_RECENT - 1] + 1 if len(me_at) > _Q_RECENT else 0
    marks = marks_of(items, pane, start)
    for q in out:
        q["mark"] = (marks.get(q["id"]) or {}).get("mark", "")  # 只标「这一问有据地回了上一张在等你卡」，点击一律回本人原文
    if cache_key is not None:
        if len(_QCACHE) >= 128:
            _QCACHE.clear()
        _QCACHE[cache_key] = (out, total)
    return {"questions": out, "total": total}


def page(path, pane, anchor, before=True, size=80, side=False, base=None, until=None):
    import tower_app.features.web.chat.mirror_sessions as sess
    tail, count = sess.TAIL, 600
    src = None
    steps = 20  # 硬上限：窗口最多扩 20 次，定位不到就必须返回（翻页循环不许无界）
    want = max(size, _QMAX_BATCH) if (before and until) else size
    while steps > 0:
        try:
            if _apart(path):
                items = sess._messages(path, count, side) or []
                whole = len(items) < count
            else:
                src = _chain(path)
                if src is None:
                    return {"msgs": [], "error": "历史来源暂不可用，已保留已显示内容", "reload": True}
                lines, whole = _tail_lines(src, tail)
                items = _parse(lines, side, whole)
        except (OSError, TypeError):
            return {"msgs": [], "error": "历史来源不可读，请重试", "reload": True}
        ids = [_id(m, pane) for m in items]
        if whole or (anchor in ids and (not before or (until in ids if until else ids.index(anchor) >= size) or (until and ids.index(anchor) >= want))):
            break
        steps -= 1
        total = _size(src) if src is not None else 0
        tail = min(tail * 2, total) if total > tail else tail * 2  # 涨到源总长就到底（whole 随之为真）；量不到就照旧翻倍
        count *= 2
    else:
        return {"msgs": [], "error": "历史定位已变化，请刷新", "reload": True}
    if anchor not in ids:
        return {"msgs": [], "error": "历史定位已变化，请刷新", "reload": True}
    i = ids.index(anchor)
    if before and until:
        if until in ids and ids.index(until) < i:
            lo = max(0, max(i - _QMAX_BATCH, ids.index(until) - 2))
        else:
            lo = max(0, i - _QMAX_BATCH)
    else:
        lo = max(0, i - size) if before else (i if items[i][0] == "tools" else i + 1)
    hi = i if before else min(len(items), lo + size)
    bubbles = sess._bubbles(items[lo:hi], pane, not side or bool(base), base, not before)
    msgs = [{"id": bid, "html": markup} for bid, markup in bubbles]
    return {"msgs": msgs, "order": [m["id"] for m in msgs],
            **({"more": lo > 0 or not whole} if before else {"more_after": hi < len(items)})}
