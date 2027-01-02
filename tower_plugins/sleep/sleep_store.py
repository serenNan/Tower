"""休眠配置、快照、活跃时间戳与运行日志持久化（全部放 .local/，不写死路径）。"""
import fcntl
import json
import os
import re
import time
from pathlib import Path

from tower_app.features.sessions.session_wake import log_event  # noqa: F401 日志只有一份写法，核心唤醒也用它
from tower_app.features.web.core import safe_save

SLEEP_STATUS = "休眠"
DEFAULT_IDLE_MINUTES = 60
MIN_IDLE_MINUTES = 5
MAX_IDLE_MINUTES = 1440
AUTO_HOURS = (2, 4, 8, 24)  # 不给更短的：会话自带的「稍后继续」最长一小时，过了两小时才说明真没有在等的事
DEFAULT_BLACKLIST = ("工作总管", "个人总管", "部署台", "单部署多用户", "语音前台")
_SAFE = re.compile(r"[^A-Za-z0-9_.-]+")


def _root():
    env = (os.environ.get("TOWER_SLEEP_DIR") or "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / ".local" / "sleep"


def _safe_id(pane_id):
    return _SAFE.sub("_", str(pane_id or "").strip()) or "unknown"


def _lock_path(name="sleep"):
    p = _root() / f".{name}.lock"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _read_json(path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def normalize_config(raw):
    raw = raw if isinstance(raw, dict) else {}
    enabled = bool(raw.get("enabled", True))
    try:
        mins = int(raw.get("idle_minutes", DEFAULT_IDLE_MINUTES))
    except (TypeError, ValueError):
        mins = DEFAULT_IDLE_MINUTES
    mins = max(MIN_IDLE_MINUTES, min(MAX_IDLE_MINUTES, mins))
    bl = raw.get("blacklist")
    if not isinstance(bl, list):
        items = list(DEFAULT_BLACKLIST)
    else:
        seen, items = set(), []
        for x in bl:
            s = str(x or "").strip()
            if s and s not in seen:
                seen.add(s)
                items.append(s)
    hours = raw.get("auto_hours")
    return {"enabled": enabled, "idle_minutes": mins, "blacklist": items,
            "auto_enabled": raw.get("auto_enabled") is True, "auto_hours": hours if hours in AUTO_HOURS else AUTO_HOURS[0]}


def get_config():
    return normalize_config(_read_json(_root() / "config.json", {}))


def save_config(patch):
    with _lock_path("config").open("a+", encoding="utf-8") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            cur = get_config()
            if isinstance(patch, dict):
                cur.update(patch)
            cfg = normalize_config(cur)
            p = _root() / "config.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            safe_save.write(p, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)
    if not cfg.get("enabled", True):
        clear_all_suggestions()
    return cfg


def is_blacklisted(pane, cfg=None):
    """按 pane_id、完整会话名或去「#编号 」前缀后的标题精准匹配免休眠黑名单（不做任意子串匹配）。"""
    cfg = get_config() if cfg is None else cfg
    bl = {str(x).strip() for x in cfg.get("blacklist") or () if str(x).strip()}
    if not bl or not isinstance(pane, dict):
        return False
    pid = str(pane.get("id") or pane.get("pane_id") or "").strip()
    name = str(pane.get("name") or "").strip()
    plain = re.sub(r"^#\S+\s+", "", name).strip() if name else ""
    return bool((pid and pid in bl) or (name and name in bl) or (plain and plain in bl))


def toggle_blacklist(target, *, exempt=None):
    """把会话名或 pane_id 加入/移出免休眠黑名单 -> (新 cfg, 是否在黑名单中)。"""
    key = str(target or "").strip()
    if not key:
        raise ValueError("缺少会话标识")
    with _lock_path("config").open("a+", encoding="utf-8") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            cfg = get_config()
            bl = list(cfg["blacklist"])
            present = key in bl
            want = (not present) if exempt is None else bool(exempt)
            if want and not present:
                bl.append(key)
            elif not want and present:
                bl = [x for x in bl if x != key]
            cfg["blacklist"] = bl
            p = _root() / "config.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            safe_save.write(p, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
            return cfg, want
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


def _snap_path(pane_id):
    return _root() / "panes" / f"{_safe_id(pane_id)}.json"


def save_snapshot(pane_id, snap):
    p = _snap_path(pane_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = dict(snap, pane_id=str(pane_id))
    safe_save.write(p, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    clear_suggestion(pane_id)
    return data


def load_snapshot(pane_id):
    data = _read_json(_snap_path(pane_id), {})
    return data if data.get("pane_id") == str(pane_id) else None


def clear_snapshot(pane_id):
    try:
        _snap_path(pane_id).unlink()
        return True
    except FileNotFoundError:
        return False


def list_sleeping():
    folder = _root() / "panes"
    if not folder.is_dir():
        return {}
    out = {}
    for p in folder.glob("*.json"):
        data = _read_json(p, {})
        pid = data.get("pane_id")
        if pid:
            out[pid] = data
    return out


def find_snapshot_by_target(target):
    """按 pane_id 或会话名称反查休眠快照（供 msg.py say 按名字唤醒用）。"""
    t = str(target or "").strip()
    if not t:
        return None
    direct = load_snapshot(t)
    if direct:
        return direct
    for snap in list_sleeping().values():
        if snap.get("name") == t or snap.get("agent_name") == t:
            return snap
    return None


def touch_activity(pane_id, ts=None):
    pid = str(pane_id or "").strip()
    if not pid:
        return
    now = float(time.time() if ts is None else ts)
    try:
        with _lock_path("activity").open("a+", encoding="utf-8") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                p = _root() / "activity.json"
                data = _read_json(p, {})
                data[pid] = now
                p.parent.mkdir(parents=True, exist_ok=True)
                safe_save.write(p, json.dumps(data, ensure_ascii=False) + "\n")
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)
    except OSError:
        from tower_app.features.web.core import fail_log
        fail_log.note()
    clear_suggestion(pid)


def get_activity_map():
    return _read_json(_root() / "activity.json", {})


def get_suggestions():
    return _read_json(_root() / "suggestions.json", {})


def get_suggestion(pane_id):
    pid = str(pane_id or "").strip()
    if not pid:
        return None
    item = get_suggestions().get(pid)
    return item if isinstance(item, dict) else None


def set_suggestion(pane_id, idle_minutes, *, name="", ts=None):
    pid = str(pane_id or "").strip()
    if not pid:
        return None
    now = float(time.time() if ts is None else ts)
    mins = max(1, int(idle_minutes or DEFAULT_IDLE_MINUTES))
    rec = {"pane_id": pid, "idle_minutes": mins, "name": str(name or pid), "suggested_at": now}
    try:
        with _lock_path("suggestions").open("a+", encoding="utf-8") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                p = _root() / "suggestions.json"
                data = _read_json(p, {})
                data[pid] = rec
                p.parent.mkdir(parents=True, exist_ok=True)
                safe_save.write(p, json.dumps(data, ensure_ascii=False) + "\n")
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)
    except OSError:
        from tower_app.features.web.core import fail_log
        fail_log.note()
    return rec


def clear_suggestion(pane_id):
    pid = str(pane_id or "").strip()
    if not pid:
        return False
    try:
        with _lock_path("suggestions").open("a+", encoding="utf-8") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                p = _root() / "suggestions.json"
                data = _read_json(p, {})
                if pid not in data:
                    return False
                data.pop(pid, None)
                p.parent.mkdir(parents=True, exist_ok=True)
                safe_save.write(p, json.dumps(data, ensure_ascii=False) + "\n")
                return True
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)
    except OSError:
        return False


def clear_all_suggestions():
    try:
        with _lock_path("suggestions").open("a+", encoding="utf-8") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                p = _root() / "suggestions.json"
                if not p.exists():
                    return
                safe_save.write(p, "{}\n")
            finally:
                fcntl.flock(lk, fcntl.LOCK_UN)
    except OSError:
        pass
