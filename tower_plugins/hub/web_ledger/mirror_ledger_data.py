"""mirror_ledger_data.py — 台账页的只读数据层。

台账真源：`$TOWER_TASKS_FILE`（预览时指向隔离副本）或主仓库 `.local/tasks.json`。
这里只用 `json` 读文件，不调 `tasks.py` 的 CLI / `sync()`：`sync()` 会按 herdr 实况把 pane
消失的线关掉，是写操作，列页面绝不能触发它。读失败返回 `{"ok": False, "error": ...}`，不抛。
"""
import json
import os
from pathlib import Path

import tower_app.features.coordination.ledger.task_id as ids

DEFAULT_REPO = Path(__file__).resolve().parents[3]


def tasks_file():
    return Path(os.environ.get("TOWER_TASKS_FILE") or DEFAULT_REPO / ".local" / "tasks.json")


def load():
    """-> {"ok": True, "tasks": [...]} 或 {"ok": False, "error": "可读原因"}。"""
    path = tasks_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"ok": False, "error": f"台账文件不存在：{path}", "tasks": [], "path": str(path)}
    except OSError as exc:
        return {"ok": False, "error": f"台账读不了：{exc}", "tasks": [], "path": str(path)}
    except (ValueError, UnicodeError) as exc:
        return {"ok": False, "error": f"台账不是合法 JSON：{exc}", "tasks": [], "path": str(path)}
    tasks = data.get("tasks") if isinstance(data, dict) else None
    if not isinstance(tasks, list):
        return {"ok": False, "error": "台账结构不对：缺 tasks 列表", "tasks": [], "path": str(path)}
    return {"ok": True, "tasks": tasks, "error": "", "path": str(path)}


def _sort_key(task):
    try:
        key = ids.sort_key(task.get("id"))
    except ValueError:  # 台账里出现非法编号：排到最后，不因一条坏数据整页报错
        key = (2, 0, "")
    return key


def note_of(task):
    """任务说明：problem（做什么/完成标准/范围）优先；旧记录没填就用 brief；都没有就空串。"""
    for name in ("problem", "brief"):
        value = task.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


SOURCE_LABEL = {"customer": "客户", "idea-hub": "个人总管", "work-hub": "工作总管", "issue-desk": "问题台"}
# 旧登记值直接写中文名时的兼容（历史台账/手写记录），识别到就归到现行显示名
SOURCE_ALIASES = {"想法总管": "个人总管"}


def source_label(value):
    """枚举转中文；没登记/不认识一律空串（不按 hub、渠道、pane 反推历史来源）。"""
    key = value if isinstance(value, str) else ""
    if key in SOURCE_ALIASES:
        return SOURCE_ALIASES[key]
    return SOURCE_LABEL.get(key, "")


def open_source(row):
    """开线来源一行文字：两值相同不重复；客户提出但非客户开线时写明两方；都没登记就空串。"""
    opened, requested = row.get("opened_by") or "", row.get("requested_by") or ""
    if not opened and not requested:
        return ""
    if not opened:  # 开线方没登记就只能写提出方，绝不补猜开线方
        return "客户提出 · 开线方未登记" if requested == "客户" else f"{requested}提出"
    if not requested or requested == opened:
        return opened
    if requested == "客户":
        return f"客户提出 · {opened}开线"
    return f"{requested}提出 · {opened}开线"


def rows(tasks=None):
    """未关闭在前（按编号自然序），已关闭在后；每行带页面要用的字段。"""
    if tasks is None:
        got = load()
        if not got["ok"]:
            return []
        tasks = got["tasks"]
    live, closed = [], []
    for task in tasks:
        if not isinstance(task, dict):
            continue
        (closed if task.get("state") == "closed" else live).append(task)
    out = []
    for task in sorted(live, key=_sort_key) + sorted(closed, key=_sort_key):
        out.append({"id": task.get("id"), "title": task.get("title") or "", "note": note_of(task),
                    "state": task.get("state") or "", "awaiting": task.get("awaiting") or "",
                    "pane": task.get("pane") or "", "created": task.get("created") or "",
                    "hub": ids.hub_of(task), "updated": task.get("updated") or "",
                    "opened_by": source_label(task.get("opened_by")),
                    "requested_by": source_label(task.get("requested_by"))})
    return out


_titles = [None, {}]


def title_map():
    """pane -> 未关任务的 {id,title,pane,created}，给会话页/侧栏叠显示标题用。

    只读文件、按 (路径, mtime, size) 缓存：会话页每 2 秒轮询一次，不能每轮重解析整份台账。"""
    path = tasks_file()
    try:
        st = path.stat()
    except OSError:
        return {}
    sig = (str(path), st.st_mtime_ns, st.st_size)
    if _titles[0] == sig:
        return _titles[1]
    got = load()
    out = {}
    for task in got["tasks"] if got["ok"] else ():
        if isinstance(task, dict) and task.get("state") != "closed" and task.get("pane"):
            out[str(task["pane"])] = {"id": task.get("id"), "title": task.get("title") or "",
                                     "pane": task["pane"], "created": task.get("created") or ""}
    _titles[:] = [sig, out]
    return out


_live = [None, {}]


def live_names():
    """pane -> 台账标题（未关的线），给会话显示名叠加用。

    按 (路径, mtime, size) 缓存：sessions() 每 2 秒一轮、每次请求都要，不能每轮重解析台账。"""
    path = tasks_file()
    try:
        st = path.stat()
    except OSError:
        return _live[1]
    sig = (str(path), st.st_mtime_ns, st.st_size)
    if _live[0] == sig:
        return _live[1]
    got = load()
    out = {}
    for task in got["tasks"] if got["ok"] else ():
        if isinstance(task, dict) and task.get("state") != "closed" and task.get("pane"):
            out[str(task["pane"])] = {"id": task.get("id"), "title": (task.get("title") or "").strip(),
                                      "pane": task["pane"], "created": task.get("created") or ""}
    _live[:] = [sig, out]
    return out
