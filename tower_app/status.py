#!/usr/bin/env python3
"""status.py — 给总管用:一眼看清"现在几个 agent 在跑",原样发 Telegram MarkdownV2。

用法:
    python3 status.py           完整清单
    python3 status.py --brief   只要计数 + 在干活的名字（≤3 行）
    加 --all 把 background 任务也算进来（默认只算 interactive/pane）
"""
import json, os, sys
from tower_app.sessions import sessions
from tower_app.tasks import sync

_MD2_SPECIAL = set(r"_*[]()~`>#+-=|{}.!")  # 官方文档 18 个保留字符,含反引号
MAX_SHOWN = 3  # 可见的活跃会话条数,其余折叠——见 SKILL.md「可见 ≤6 行」

TASKS_FILE = os.environ.get("TOWER_TASKS_FILE") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".local", "tasks.json")


def md2(text) -> str:
    """正文转义为 Telegram MarkdownV2 安全文本。"""
    return "".join(("\\" + c if c in _MD2_SPECIAL else c) for c in str(text))


def code(text) -> str:
    """包成行内 code:内部只需转义反引号和反斜杠,连字符/点原样。"""
    s = str(text).replace("\\", "\\\\").replace("`", "\\`")
    return f"`{s}`"


def _task_index():
    """{pane 或 session: id} 索引；文件缺失/损坏当空处理,跳过 closed。"""
    path = os.environ.get("TOWER_TASKS_FILE") or TASKS_FILE
    try:
        tasks = (json.load(open(path, encoding="utf-8")).get("tasks")) or []
    except Exception:
        tasks = []
    idx = {}
    for t in tasks:
        if t.get("state") != "closed":
            idx.update({k: t["id"] for k in (t.get("pane"), t.get("session")) if k})
    return idx


def _tag(idx, it, raw=False):
    """按 pane 优先、session 兜底查编号;查到返回 '#id '（raw=True 时不转义,给 quote() 用）。"""
    tid = idx.get(it["pane"]) or idx.get(it["session"])
    if not tid:
        return ""
    return f"#{tid} " if raw else md2(f"#{tid}") + " "


def _name(r):
    if r.get("name"):
        return r["name"]
    cwd = (r.get("cwd") or "").rstrip("/")
    return os.path.basename(cwd) if cwd else r.get("sessionId", "")[:8]


def _trim(activity, n=14):   # 名字+摘要控制在一行内,iPhone 一行约 20 个中文
    a = (activity or "").strip().replace("\n", " ")
    return a[:n] + ("…" if len(a) > n else "")


def classify(rows, include_bg=False):
    """按口径分三档: 等输入 / 运行中 / 空闲。排除总管自己。"""
    kinds = ("interactive", "pane", "background") if include_bg else ("interactive", "pane")
    waiting, busy, idle = [], [], []
    for r in rows:
        # 前缀匹配:调度台自己叫「总管」还是旧名「中央调度(台)」都排除,交接期新旧都认
        if r.get("kind") not in kinds or str(r.get("name") or "").startswith(("总管", "中央调度")):
            continue
        item = {"name": _name(r), "activity": r.get("activity") or "",
                "at": str(r.get("activityAt") or ""),
                "pane": r.get("pane") or "", "session": r.get("sessionId") or ""}
        state = r.get("state")
        bucket = waiting if state in ("blocked", "waiting") else \
            busy if state in ("busy", "working") else idle
        bucket.append(item)
    for bucket in (waiting, busy, idle):
        bucket.sort(key=lambda it: it["at"], reverse=True)
    return waiting, busy, idle


def quote(title, items):
    """expandable blockquote: 首行 **> ,每行 > ,末行追加 ||。"""
    lines = [f"**>{md2(title)}"] + [f">{md2(it)}" for it in items]
    lines[-1] += "||"
    return "\n".join(lines)


def count_line(waiting, busy, idle):
    """只报有意义的数:0 的那档不占位。"""
    parts = []
    if waiting:
        parts.append(f"🟡 要你管 {len(waiting)}")
    if busy:
        parts.append(f"🟢 在跑 {len(busy)}")
    return " · ".join(parts) or f"⚪ 全部空闲 {len(idle)} 个"


def _active(waiting, busy):
    return [("🟡", it) for it in waiting] + [("🟢", it) for it in busy]


def format_brief(waiting, busy, idle):
    idx = _task_index()
    lines = [count_line(waiting, busy, idle)]
    active = _active(waiting, busy)
    if active:
        lines.append("　".join(f"{icon} {_tag(idx, it)}{code(it['name'])}" for icon, it in active[:6]))
    return "\n".join(lines)


def format_full(waiting, busy, idle):
    idx = _task_index()
    active = _active(waiting, busy)
    lines = ["*" + count_line(waiting, busy, idle) + "*", ""]
    for icon, it in active[:MAX_SHOWN]:
        act = _trim(it["activity"])
        lines.append(f"{icon} {_tag(idx, it)}{code(it['name'])}" + (f" — {md2(act)}" if act else ""))
    rest = [f"{icon} {_tag(idx, it, raw=True)}{it['name']}" for icon, it in active[MAX_SHOWN:]] \
        + [f"⚪ {_tag(idx, it, raw=True)}{it['name']}" for it in idle]
    if rest:
        lines.append(quote(f"其余 {len(rest)} 个（展开）", rest))
    lines += ["", "👉 " + (f"*先回上面 🟡 的 {len(waiting)} 个*" if waiting
                           else "不用你管，继续跑")]
    return "\n".join(lines)


def main():
    sync()  # 读台账前先对账 herdr 实况,pane 已被手动关掉的任务自动 closed
    waiting, busy, idle = classify(sessions(), include_bg="--all" in sys.argv[1:])
    fmt = format_brief if "--brief" in sys.argv[1:] else format_full
    print(fmt(waiting, busy, idle))


if __name__ == "__main__":
    main()
