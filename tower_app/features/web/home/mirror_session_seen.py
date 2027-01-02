"""mirror_session_seen.py — 会话列表「已看」快照：.local/session_seen.json，内容 {pane_id: transcript 修改时刻}。
打开会话时记一笔，列表据此判未读。路径调用时读 TOWER_SESSION_SEEN（测试隔离用），默认主仓库 .local/。
写入用独立 .lock 文件的 flock，读后整体重写、临时文件 + os.replace 原子替换；失败静默不影响页面。"""
import fcntl
import json
import os
from pathlib import Path

from tower_app.features.web.core import safe_save

KEEP = 5000


def path():
    override = os.environ.get("TOWER_SESSION_SEEN")
    if override:
        return Path(override)
    import tower_app.features.web.core.mirror_docs as docs
    return docs.main_repo() / ".local" / "session_seen.json"


def load():
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(v, (int, float))} if isinstance(d, dict) else {}


def _write(values):
    """不加锁落盘（调用方已在锁内）：临时文件 + os.replace 原子替换。"""
    safe_save.write(path(), json.dumps(values, ensure_ascii=False))


def save(values):
    """整份覆盖写；锁文件与数据文件分开，避免持有数据文件的句柄。"""
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_name(p.name + ".lock"), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        _write(values)


def _trim(values):
    """超过上限只留最新的 KEEP 条（按修改时刻倒序）。"""
    if len(values) <= KEEP:
        return values
    return dict(sorted(values.items(), key=lambda kv: -kv[1])[:KEEP])


def update(fn):
    """在锁内 load -> fn 改 -> 写回：先拿数据文件的锁再读，别的进程刚写的新值不会被我整份覆盖；返回改后的字典。
    fn(当前字典) 就地改或返回新字典都行，返回 None 表示按就地改的结果写。失败静默返回读到的值。"""
    p = path()
    before = {}
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p.with_name(p.name + ".lock"), "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            d = load()
            before = dict(d)
            got = fn(d)
            d = _trim(d if got is None else got)
            if d != before:
                _write(d)
            return d
    except OSError:
        return before


IDLE_ONLY = {"idle", "you", "old"}  # 停下来的三档才可能出未读；run（含 line_bg 的后台运行）transcript 一直在变，不能当未读


def unread(p, selected, seen_map, state=None):
    """停下、非当前选中且消息晚于已看值；没有消息时钟的来源沿用文件时间。
    首次见到的会话直接记进传进来的快照并视为已读（上线时不能全变未读），落盘由调用方批量做。
    状态按侧栏已算好的看板/线状态判：在跑和后台运行中都不算未读。"""
    mt = p.get("mt")
    if not isinstance(mt, (int, float)):
        return False
    marked = seen_map.get(p["id"])
    if not isinstance(marked, (int, float)):
        seen_map[p["id"]] = mt
        return False
    stopped = state in IDLE_ONLY if state is not None else p.get("status") != "在跑"
    return p["id"] != selected and stopped and p.get('message_mt', mt) > marked + 1e-6


def mark(pane_id, mt):
    """记下 pane 看到的最新修改时刻；同一时刻不重复落盘。"""
    if not pane_id or not isinstance(mt, (int, float)):
        return
    def advance(values):
        values[pane_id] = max(mt, values.get(pane_id, mt))
    update(advance)
