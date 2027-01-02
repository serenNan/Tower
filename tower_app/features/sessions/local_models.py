"""本机模型代理声明的模型表：窗口大小、思考档位、显示名，几家 AI 工具共用。"""
import json
import os
from functools import lru_cache
from pathlib import Path


def stat(path):
    try:
        s = path.stat()
        return s.st_mtime_ns, s.st_size, s.st_ino
    except OSError:
        return None


@lru_cache(maxsize=128)
def read(path, sig):
    """JSON 文件 -> dict，按 sig 缓存；读不到、不是对象给 {}。"""
    try:
        d = json.loads(path.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def table():
    """由 mirror_workbuddy_quota.refresh_models 只读落盘；没有缓存就返回空表，不联网。"""
    path = Path(os.path.expanduser(os.environ.get("TOWER_MAGPIE_MODELS")
                                   or (os.environ.get("XDG_CACHE_HOME") or "~/.cache") + "/opencode/magpie-models.json"))
    doc = read(path, stat(path))
    rows = doc.get("data") if isinstance(doc.get("data"), list) else []
    return {r["id"]: r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str)}
