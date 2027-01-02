"""聊天里的「后台命令完成」小字：把一段记录里后台命令的结束，变成插在原位置的 {"type": ROW} 行。

Claude 自己会发完成通知，聊天直接画那条，不走这里。定时提醒和子代理在页面上另有位置，不重复。
"""
import re

from tower_app.features.sessions.bgtasks import book as bk, codex, table

ROW = "tower_bg"
LABEL = 80
CD = re.compile(r"^cd \S+ ?(?:&&|;) ?")  # 开头的切目录每条都一样，不占地方
TURN_END = ("task_complete", "turn_aborted")


def _label(text):
    text = CD.sub("", " ".join(text.split()))
    return text[:LABEL] + "…" if len(text) > LABEL else text


def _row(task, began, state, code, row):
    ts = table.ts_of(row)
    secs = ts - began if ts is not None and began is not None and ts >= began else None
    return {"type": ROW, "state": state, "label": _label(task.label), "code": code, "secs": secs,
            "timestamp": row.get("timestamp") or row.get("created_at") or ""}


def insert(rows):
    """记录行 -> 插好结束行的新列表；不归这里管的记录原样返回同一个列表。

    Codex 稍长的命令都会先转后台再等结果，同一回合里等到的不算；回合收了尾还在跑的，结束时才值得说。"""
    runtime = table.detect(rows)
    if runtime == "claude":
        return rows
    book, out, kept, began = dict(bk.fresh(), log=[]), [], set(), {}  # began：最早那次启动，账本里的时间会被轮询刷新
    for row in rows:
        out.append(row)
        table.feed_row(book, row, runtime)
        turn_end = runtime == "codex" and (row.get("payload") or {}).get("type") in TURN_END
        if turn_end:
            codex.settle(book)
        for task, state, code in book["log"]:
            if task.kind == "command" and (runtime != "codex" or task.id in kept):
                out.append(_row(task, began.get(task.id), state, code, row))
            kept.discard(task.id)
            began.pop(task.id, None)
        book["log"].clear()
        for tid, task in book["open"].items():
            began.setdefault(tid, task.ts)
        if turn_end:
            kept.update(book["open"])
    return out
