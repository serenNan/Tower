"""mirror_docs_index.py — 会话列表要的台账读取，和「这条线最新讲解页」的 /f/ 链接。
找法复用 mirror_materials：优先自身 worktree，再回主仓库；匹配「#编号 」开头、修改时间不早于台账 created 的最新 .html
（编号会复用，旧线的同号页靠时间排除）；链接只落在 mirror_docs.roots() 允许的栏目里，不在里面就没有入口。"""
import json, os, time
from pathlib import Path

import tower_app.features.web.core.mirror_docs as docs
import tower_app.features.web.chat.mirror_materials as materials

TTL = 5
_cache = {}  # (id, repo, created) -> (取到的时刻, url)


def tasks_path():
    return Path(os.environ.get("TOWER_TASKS_FILE") or docs.main_repo() / ".local" / "tasks.json")


def by_pane():
    """台账里未关、有 pane 的任务线 -> {pane_id: task}；总管派活插件关闭或读不到返回 {}。"""
    from tower_app.features.web.core import mirror_plugins as plugins
    return plugins.ask("hub.by_pane", tasks_path(), default={}, safe=True) or {}


def doc_url(task, now=None, files=None):
    """任务线 -> 最新讲解页的 /f/<栏目>/<文件名> 链接；没有返回 None。5 秒内复用上次结果。"""
    key, now = (task.get("id"), task.get("repo"), task.get("created")), now or time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < TTL:
        return hit[1]
    try:
        ds = materials.for_task(task, files)
        d = max(ds, key=lambda d: d["mt"])["url"] if ds else None
    except OSError:
        d = None
    url = d
    _cache[key] = (now, url)
    return url
