"""line_bg.py — 会话里还没结束的后台任务数：看板颜色、通知、整线状态都用它。

怎么认启动和结束不在这里，在 sessions/bgtasks 的映射表（每个工具一行）；这里只管增量缓存和计数。
监视与后台指令一样计入 shells（线仍蓝），另单列 monitors；shell_since 只按真实后台指令算，监视不参与提醒计时。
Claude、Antigravity 的记录只增不改，按上次读到的位置接着读；Codex 只读尾部定长片段，按文件版本缓存。
"""
import os
import time

import tower_app.features.web.core.mirror_follow as follow
from tower_app.features.sessions.bgtasks import book as bk, claude, codex, table

STALE = claude.AGENT_TTL
CODEX_CAP = codex.TTL
TAIL = codex.TAIL
CODEX_HEAD, CODEX_RUN = codex.HEAD, codex.RUN
CACHE_MAX = 512
_cache = {}  # 只增不改的记录：路径 -> mirror_follow.Rec
_codex_cache = {}  # Codex 路径 -> (文件签名, 账本)


def _counts(book, now):
    live, _ = bk.running(book, now)
    out = {"agents": 0, "shells": 0, "monitors": 0, "shell_since": None, "agent_since": None, "last": None}  # last：最近一次启动，不含监视
    for t in live:
        if t.kind == "monitor":
            out["shells"] += 1  # 监视也占一条后台任务，线继续蓝
            out["monitors"] += 1
            continue
        key, since = ("shells", "shell_since") if t.kind == "command" else ("agents", "agent_since")
        out[key] += 1
        out["last"] = max(t.ts, out["last"] or t.ts)
        if out[since] is None or t.ts < out[since]:
            out[since] = t.ts
    return out


def parse(lines, now):
    """行序列 -> 未结束任务计数。各工具的行形状不同，逐行自认；生成器一路流式读，不提前探一遍。"""
    book = bk.fresh()
    table.feed(book, lines, table.TOOLS)
    return _counts(book, now)


def _follow_scan(path, runtime):
    """整份记录的账本；记录长大只读新增那段（发现快照每 2 秒扫一遍所有会话，整份重读会拖住左栏）。"""
    try:
        rec = follow.advance(path, _cache.get(path), bk.fresh, lambda book, rows: table.feed(book, rows, (runtime,)))
    except (OSError, TypeError, ValueError):
        return None
    if len(_cache) > CACHE_MAX:
        _cache.clear()
    _cache[path] = rec
    return rec.view


def _claude_scan(path):
    return _follow_scan(path, "claude")


def _codex_scan(path):
    """签名没变直接复用，变了重读尾部（原文件可能被截断重写后变大，不能沿用旧账本）。"""
    try:
        signature = follow.signature(os.stat(path))
    except (OSError, TypeError, ValueError):
        return None
    hit = _codex_cache.get(path)
    if hit and hit[0] == signature:
        return hit[1]
    book = table.scan(path, "codex")
    if book is None:
        return None
    if len(_codex_cache) > CACHE_MAX:
        _codex_cache.clear()
    _codex_cache[path] = signature, book
    return book


def pending(pane, now=None):
    """pane -> parse() 同款计数；映射表里没有的工具或读不到返回 {}（pi、OpenCode 暂无可信信号）。"""
    agent = pane.get("agent")
    if agent not in table.TOOLS:
        return {}
    from tower_app.features.web.core.mirror_transcript import transcript_path
    path = transcript_path(pane)
    book = _codex_scan(path) if agent == "codex" else _follow_scan(path, agent)
    return {} if book is None else _counts(book, now if now is not None else time.time())
