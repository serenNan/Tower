"""mirror_pins.py — 会话页的「置顶」：存服务端一个 JSON 数组（pane id，按置顶先后），手机和 iPad 共用。
路径 TOWER_MIRROR_PINS（调用时读），缺省 .local/mirror-pins.json；pane 没了的置顶读取时由调用方按在世会话过滤，写入时顺手清掉。"""
import json, os, threading
from pathlib import Path

from tower_app.features.web.core import safe_save
import tower_app.features.web.core.mirror_docs as docs

_lock = threading.Lock()


def path():
    return Path(os.environ.get("TOWER_MIRROR_PINS") or docs.main_repo() / ".local" / "mirror-pins.json")


def load():
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [x for x in d if isinstance(x, str)] if isinstance(d, list) else []


def stamp():
    """修改时间串，并进长轮询 token：别的设备置顶了，这边的列表也跟着刷新。"""
    try:
        return str(path().stat().st_mtime_ns)
    except OSError:
        return "-"


def _save(cur):
    safe_save.write(path(), json.dumps(cur, ensure_ascii=False))


def update(pid, on, live):
    """置顶 / 取消置顶 pid；同时丢掉已不在 live（在世 pane id 集合）里的旧置顶 -> 新列表。新置顶排最后，取消置顶即从顺序里移除。"""
    with _lock:
        cur = [p for p in load() if p in live and p != pid] + ([pid] if on else [])
        _save(cur)
        return cur


def reorder(order, live):
    """拖动排序：order 必须正好是当前（在世的）置顶集合的一个排列，不许增删 -> 新列表；否则 None。"""
    with _lock:
        cur = [p for p in load() if p in live]
        if len(order) != len(set(order)) or set(order) != set(cur):
            return None
        _save(order)
        return order


def replace(old, new, live=None):
    """原地换 pane：把置顶顺序里的 old 换成 new，位次不变；new 已在列表里则只去重。

    一键接管要保住「这条线排第几」：先删再加会把置顶顺序打乱，所以按原索引替换。
    old 没被置顶就什么都不做（返回当前列表），不顺手替用户置顶一条新线。
    live 给了才清理已不在世的旧置顶（与 update/reorder 同一口径）。
    """
    with _lock:
        cur = [p for p in load() if live is None or p in live]
        if new in cur and old in cur:
            cur = [p for p in cur if p != old]  # new 已经置顶：只把重复的 old 去掉，位次仍归 new
        elif old in cur:
            cur = [new if p == old else p for p in cur]
        _save(cur)
        return cur
