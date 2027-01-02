"""mirror_links.py — 会话 <-> 台账任务线 <-> 讲解页的对应关系（给 mirror_sessions 用）。"""
import tower_app.features.coordination.ledger.task_id as ids
import json, os, re
from pathlib import Path
from urllib.parse import quote

import tower_app.features.web.home.stage_bar as stage_bar
import tower_app.features.web.core.mirror_docs as docs
import tower_app.features.web.chat.mirror_materials as materials


def _line(pane_id):
    """会话 -> 台账里 pane 对上、未关的任务线；没有返回 None。"""
    p = Path(os.environ.get("TOWER_TASKS_FILE") or docs.main_repo() / ".local" / "tasks.json")
    try:
        ts = json.loads(p.read_text(encoding="utf-8")).get("tasks", [])
    except (OSError, ValueError, AttributeError):
        return None
    return next((t for t in ts if t.get("pane") == pane_id and t.get("state") != "closed"), None)


def chat_url(real, groups=None):
    """讲解页真实路径 `<仓库>/.local/handoff/#N *.html` -> 该仓库第 N 号在跑线的对话页 /s/<pane>；对不上返回 None。"""
    m = re.match(r"#([0-9]+|[A-Z]+) ", os.path.basename(real))
    p = Path(os.environ.get("TOWER_TASKS_FILE") or docs.main_repo() / ".local" / "tasks.json")
    try:
        ts = json.loads(p.read_text(encoding="utf-8")).get("tasks", []) if m else []
    except (OSError, ValueError, AttributeError):
        return None
    here = os.path.dirname(os.path.realpath(real))
    cwd = {p["id"]: p.get("cwd") for _, ps in groups or [] for p in ps}
    for t in ts:
        task = materials.context_task(t, cwd.get(t.get("pane")))
        if (ids.matches(t, m.group(1)) and t.get("state") != "closed" and t.get("pane")
                and here in {os.path.realpath(d) for d in materials.task_dirs(task)}
                and stage_bar.doc_paths(task, [real])):
            return "/s/" + quote(t["pane"], safe="")
    return None

