"""mirror_chain_read.py — 分页段落链的读取层：跨段按字节窗口读、按段边界截断，
解析结果走 mirror_msgcache（键含链上各段 stat）；链坏了返回上次可显示快照，不清空整页。"""

TAIL = 2 * 1024 * 1024
TAIL_MAX = 16 * 1024 * 1024
_SNAPSHOT = {}  # 链尾路径 -> 上次成功解析的消息


def snapshot_get(chain):
    """上次有效快照（带 .ov 的 Ms）；链尾路径未知（None）时不读，避免串会话。"""
    from tower_app.features.web.chat.mirror_tools import Ms
    key = getattr(chain, 'path', None)
    hit = _SNAPSHOT.get(key) if key else None
    return hit if hit is not None else Ms()


def snapshot_put(chain, out):
    key = getattr(chain, 'path', None)
    if not key or not out:
        return  # 无键或空内容不缓存：空列表会覆盖掉可显示的历史
    if len(_SNAPSHOT) >= 64:
        _SNAPSHOT.clear()
    _SNAPSHOT[key] = out


def tail(chain, limit):
    """从链尾往前凑 limit 字节，跨段按段边界截断；whole 只在读到整条链首段开头时为真。"""
    segs = list(chain)
    chunks, left = [], limit
    for idx in range(len(segs) - 1, -1, -1):
        seg = segs[idx]
        if left <= 0 or not seg.path:
            break
        span = seg.end - seg.start
        take = min(left, span)
        chunks.insert(0, (idx, seg, seg.end - take, take == span))
        left -= take
    out = []
    for i, (_idx, seg, begin, aligned) in enumerate(chunks):
        try:
            with open(seg.path, "rb") as f:
                f.seek(begin)
                data = f.read(seg.end - begin)
        except OSError:
            return [], False
        lines = data.split(b"\n")
        if not aligned:
            lines = lines[1:]  # 截断处首行可能是半行
        if i + 1 < len(chunks) and lines and lines[-1] == b"":
            lines = lines[:-1]  # 段末换行不算空行，跨段不产生多余条目
        out += lines
    # whole 要求首块就是链首段（索引 0）本身、且从它的 start 起完整读到：只要首块是后面的段，
    # 前面就还有没读的历史，再多窗口也不算读到头（limit 恰好等于总长时 left==0，同样按这个判）
    whole = left >= 0 and bool(chunks) and chunks[0][0] == 0 and chunks[0][2] == segs[0].start
    return out, whole


_NOISE = ("agent", "tools", "done", "ans", "bg", "compact", "think", "peer")


def messages_for(path, limit=80, side=False):
    """路径 -> 链读结果；不是 Codex 分页段（claude/pi/opencode/canonical/普通文件）返回 None 交调用方走老路。"""
    import tower_app.features.web.core.mirror_transcript as tr
    chain = tr.chain(path)
    return None if chain is None else messages(chain, limit, side)


def last_for(path, tail=128 * 1024):
    """路径 -> 列表摘要用的最后一条真消息；不是段落链返回 None。链坏了优先上次快照，没有才只读链尾文件末尾。"""
    import tower_app.features.web.core.mirror_transcript as tr
    from tower_app.features.web.chat.mirror_transcript_parse import _parse
    chain = tr.chain(path)
    if chain is None:
        return None
    if chain.error:
        hit = [m for m in snapshot_get(chain) or [] if m[0] not in _NOISE and (m[2] or "x")]
        if hit:
            return hit[-1][2] or ""
        if not chain.path:
            return ""
        chain = chain.path  # 还没有快照：只读链尾这一个文件的末尾兜底，不碰祖先段
    try:
        out = [m for m in _parse(tr._tail_lines(chain, tail)[0], tools=False) if m[0] not in _NOISE]
    except OSError:
        return ""
    return (out[-1][2] or "[图片]") if out else ""


def messages(chain, limit=80, side=False):
    """段落链 -> 最近 limit 条消息；链解析失败但曾有可显示内容时返回上次快照，不返回空列表。"""
    from tower_app.features.web.chat.mirror_msgcache import get as cached
    if chain is None or not hasattr(chain, "error") or not hasattr(chain, "path"):
        return []
    if chain.error or not chain:
        return snapshot_get(chain)  # 链坏了：宁可给上次的页，也不清空
    try:
        out = cached(chain, (limit, side), lambda: _build(chain, limit, side)) or []
    except OSError:
        out = []
    if out:
        snapshot_put(chain, out)
        return out
    return snapshot_get(chain)


def _build(chain, limit, side):
    """同 mirror_sessions._messages_raw 的倍读策略：不够 limit 条就往前多读，到链头或 TAIL_MAX 为止。"""
    import tower_app.features.web.chat.mirror_tools as mirror_tools
    from tower_app.features.web.chat.mirror_transcript_parse import _parse

    window = TAIL
    while True:
        lines, whole = tail(chain, window)
        out = _parse(lines, side, whole)
        if len(out) >= limit or whole or window >= TAIL_MAX:
            return mirror_tools.Ms(out[-limit:], out.ov)
        window *= 2
