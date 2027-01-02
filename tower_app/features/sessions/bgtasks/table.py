"""映射表：每个工具一行。没登记的工具一律「认不出」，返回 None，不当成没有后台任务。"""
import json
import os
import time
from collections import namedtuple
from datetime import datetime

from tower_app.features.sessions.bgtasks import agy, book as bk, claude, codex

# feed(账本, 一行记录, 时间)；marks：含这些字样的行才解析；tail：只读文件尾部多少字节，None = 读整份
Tool = namedtuple("Tool", "feed marks tail")
TOOLS = {
    "claude": Tool(claude.feed, claude.MARKS, None),  # 长命令的启动可能在几 MB 之前
    "codex": Tool(codex.feed, codex.MARKS, codex.TAIL),
    "agy": Tool(agy.feed, agy.MARKS, None),
}


def ts_of(row):
    try:
        return datetime.fromisoformat((row.get("timestamp") or row.get("created_at")).replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError, AttributeError):
        return None


def detect(rows):
    """按行自己的形状认是哪家的记录；都不像就按 claude。"""
    for row in rows:
        if isinstance(row.get("payload"), dict):
            return "codex"
        if isinstance(row.get("step_index"), int):
            return "agy"
    return "claude"


def from_rows(rows, runtime):
    """已经解析好的记录行 -> 账本。"""
    book = bk.fresh()
    for row in rows:
        feed_row(book, row, runtime)
    return book


def feed_row(book, row, runtime):
    TOOLS[runtime].feed(book, row, ts_of(row))


def feed(book, lines, names):
    """记录行（字节或文字）-> 更新账本；先在原文里筛字样，命中才解析。坏行跳过。"""
    tools = [TOOLS[n] for n in names]
    for line in lines:
        data = line.encode("utf-8", "replace") if isinstance(line, str) else line
        hit = [t for t in tools if any(m in data for m in t.marks)]
        if not hit:
            continue
        try:
            row = json.loads(data.decode("utf-8", "replace"))
        except ValueError:
            continue
        if isinstance(row, dict):
            for t in hit:
                t.feed(book, row, ts_of(row))


def seek_tail(f, tail):
    """跳到距文件尾 tail 字节处，并丢掉顶上那半行。"""
    size = f.seek(0, 2)
    if size <= tail:
        f.seek(0)
        return
    f.seek(size - tail)
    f.readline()


def scan(path, runtime):
    """整份读一遍 -> 账本；没登记的工具或读不到返回 None。看板另有增量缓存，这里给停放、接管这类一次性检查用。"""
    tool = TOOLS.get(runtime)
    if tool is None or not path:
        return None
    book = bk.fresh()
    try:
        with open(os.fspath(path), "rb") as f:
            if tool.tail is not None:
                seek_tail(f, tool.tail)
            feed(book, f, (runtime,))
    except (OSError, TypeError, ValueError):
        return None
    return book


def running(path, runtime, now=None):
    """-> (在跑的 [Task], 过期没消息的 [Task])；认不出或读不到返回 None。"""
    book = scan(path, runtime)
    return None if book is None else bk.running(book, time.time() if now is None else now)
