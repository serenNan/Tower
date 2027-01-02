"""mirror_palette.py — 快速跳转的只读索引（会话 + 最近讲解页）；复用实况、台账与栏目快照，不读对话/文档正文、不新增常驻缓存。"""
from tower_app.features.web.core import fail_log
import tower_app.features.coordination.ledger.task_id as ids
import os
import re
from urllib.parse import quote

import tower_app.features.web.home.mirror_docs_index as dix
import tower_app.features.web.chat.mirror_materials as materials
import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.core.mirror_mask import display

DOC_LIMIT = 60


def _recent(pane):
    """按转写文件的修改时间排序，读不到的排最后。"""
    path = sess.transcript_path(pane)
    try:
        return os.stat(path).st_mtime if path else 0
    except OSError:
        return 0


def _docs():
    """复用 mirror_materials.flat_files 已有快照取最近讲解页，不读文件内容、不另建缓存。"""
    from tower_app.features.web.core import mirror_plugins
    if not mirror_plugins.ask("docs.reader_url", "x", safe=True):
        return []
    try:
        cat = materials.flat_files()
    except Exception:
        fail_log.note()
        return []
    meta = getattr(cat, "metadata", None) or {}
    items = [d for d in meta.values() if isinstance(d, dict) and d.get("key") and d.get("url")]
    items.sort(key=lambda d: d.get("mt") or 0, reverse=True)
    out = []
    for d in items[:DOC_LIMIT]:
        key = d["key"]
        rurl = mirror_plugins.ask("docs.reader_url", key, default="", safe=True) or ""
        out.append(dict(kind="doc", key=key, title=display(d.get("title") or key),
                        col=display(d.get("col") or ""), url=d["url"],
                        reader_url=rurl))
    return out


def feed():
    """返回遮码后的在线会话与最近讲解页，最近活动在前；herdr 不可用返回 None。"""
    groups = sess.sessions()
    if groups is None:
        return None
    tasks = dix.by_pane()
    panes = sorted((p for _, ps in groups for p in ps), key=_recent, reverse=True)
    rows = []
    for p in panes:
        task = tasks.get(p["id"], {})
        number = re.match(r"^#([0-9]+|[A-Z]+)\s+", p["name"])
        title = task.get("title") or (p["name"][number.end():] if number else p["name"])
        rows.append(dict(id=task.get("id", ids.normalize(number[1]) if number else None), pane=p["id"],
                         title=display(title), company=display(task.get("company") or ""),
                         status=display(p.get("line_label") or p["status"]), color=p["color"]))
    rows.extend(_docs())
    return rows
