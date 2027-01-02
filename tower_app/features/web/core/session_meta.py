"""核心会话元信息：保存会话名字、标急（urgent/normal/later）和分组（work/personal 或自定义）。

两处存储谁是准（单一真源规则）：
- 总管派活（hub）插件开着时：以台账（`.local/tasks.json`）为准。页面与分类/待办优先读台账；
  台账所有写入口（`tasks.py add/set/close/reopen/renumber/close-line`、`/ledger/title`、`/ledger/tag`、`/sessions/tag`）
  都会把最新快照同步到 `session-meta.json`，关线时同步清掉对应 pane/sid。
- 总管派活（hub）插件关掉或移走时：以 `session-meta.json` 为准，展示最近一次同步的值；
  核心的改名、标急、换分组直接写入 `session-meta.json`。

数据存放在 `<主仓库>/.local/session-meta.json`（环境变量 `TOWER_SESSION_META_FILE` 可覆盖；只给了 `TOWER_TASKS_FILE` 时放在那份台账旁边）。
首次读取且文件不存在时，自动只读扫描现存 `.local/tasks.json` 把未关任务线的名字、标急、分组带过来。
测试环境下未设置 `TOWER_SESSION_META_FILE` 时禁止写入主仓库真实文件，触发写入会直接抛 RuntimeError。
"""
import json
import os
import sys
import threading
from pathlib import Path

from tower_app.features.web.core import fail_log, mirror_plugins as plugins, safe_save

_MAIN_REPO = Path(str(Path(__file__).resolve().parents[4]).split("/.claude/worktrees/")[0])
_DEFAULT_FILE = _MAIN_REPO / ".local" / "session-meta.json"

VALID_TAGS = frozenset(("urgent", "normal", "later"))
VALID_GROUPS = frozenset(("work", "personal"))
QUADRANT_TO_TAG = {"q1": "urgent", "q2": "normal", "q4": "later"}
PERSONAL_SPACES = frozenset(("w3J", "w3R", "w3N"))
BODY_MAX = 1024
NAME_MAX = 200

_LOCK = threading.Lock()
_CACHE = (None, None, {"migrated": False, "panes": {}, "sids": {}})  # (path, sig, data)


def _in_test_env():
    return "unittest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST"))


def path():
    override = os.environ.get("TOWER_SESSION_META_FILE")
    if override:
        return Path(override).expanduser()
    if os.environ.get("TOWER_TASKS_FILE"):  # 台账指到别处（预览快照、测试）时跟着走，别把那边的内容写进真文件
        return _legacy_tasks_path().with_name("session-meta.json")
    return _DEFAULT_FILE


def reset():
    global _CACHE
    with _LOCK:
        _CACHE = (None, None, {"migrated": False, "panes": {}, "sids": {}})


def _empty():
    return {"migrated": True, "panes": {}, "sids": {}}


def _legacy_tasks_path():
    override = os.environ.get("TOWER_TASKS_FILE")
    if override:
        return Path(override).expanduser()
    return _MAIN_REPO / ".local" / "tasks.json"


def _task_entry(task):
    """从一条未关台账记录抽出核心需要的 (name, tag, group)。"""
    entry = {}
    title = str(task.get("title") or "").strip()
    tid = str(task.get("id") or "").strip()
    if title:
        entry["name"] = f"#{tid} {title}" if tid else title
    tag = QUADRANT_TO_TAG.get(task.get("quadrant"))
    if tag:
        entry["tag"] = tag
    hub = task.get("hub")
    if isinstance(hub, str) and hub.strip():
        entry["group"] = hub.strip()
    elif task.get("space") in PERSONAL_SPACES:
        entry["group"] = "personal"
    elif task.get("space"):
        entry["group"] = "work"
    return entry


def _migrate_from_tasks():
    """首次建档时只读旧 tasks.json，把未关任务线的名字、标急、分组带进来。"""
    data = _empty()
    src = _legacy_tasks_path()
    if not src.is_file():
        return data
    try:
        raw = json.loads(src.read_text(encoding="utf-8"))
        tasks = raw.get("tasks", []) if isinstance(raw, dict) else []
    except (OSError, ValueError, TypeError):
        return data
    for task in tasks:
        if not isinstance(task, dict) or task.get("state") == "closed":
            continue
        entry = _task_entry(task)
        if not entry:
            continue
        pane = str(task.get("pane") or "").strip()
        sid = str(task.get("session") or "").strip()
        if pane:
            data["panes"][pane] = dict(entry)
        if sid:
            data["sids"][sid] = dict(entry)
    return data


def _normalize(raw):
    if not isinstance(raw, dict):
        return _empty()
    panes = raw.get("panes")
    sids = raw.get("sids")
    return {
        "migrated": bool(raw.get("migrated", True)),
        "panes": dict(panes) if isinstance(panes, dict) else {},
        "sids": dict(sids) if isinstance(sids, dict) else {},
    }


def _guard_real_write(target):
    """测试环境未设置 TOWER_SESSION_META_FILE 时，禁止写入主仓库真实 session-meta.json。"""
    if _in_test_env() and not os.environ.get("TOWER_SESSION_META_FILE"):
        if target.resolve() == _DEFAULT_FILE.resolve():
            raise RuntimeError("测试环境未设置 TOWER_SESSION_META_FILE，禁止写入主仓库 session-meta.json")


def _save_locked(target, data):
    global _CACHE
    _guard_real_write(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    safe_save.write(target, json.dumps(data, ensure_ascii=False, indent=1))
    try:
        st = target.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        sig = None
    _CACHE = (str(target), sig, data)


def load():
    """读取核心会话元信息（带 mtime 缓存）；首次无文件时自动从旧台账带入数据。"""
    global _CACHE
    target = path()
    key = str(target)
    try:
        st = target.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        sig = None
    with _LOCK:
        if _CACHE[0] == key and _CACHE[1] == sig and sig is not None:
            return _CACHE[2]
        if sig is None:
            if _in_test_env() and not os.environ.get("TOWER_SESSION_META_FILE") and target.resolve() == _DEFAULT_FILE.resolve():
                return _empty()
            data = _migrate_from_tasks()
            if data["panes"] or data["sids"]:
                try:
                    _save_locked(target, data)
                except OSError:
                    fail_log.note("迁移会话元信息")
            else:
                _CACHE = (key, None, data)
            return data
        try:
            data = _normalize(json.loads(target.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            data = _empty()
        _CACHE = (key, sig, data)
        return data


def get(pane_id="", sid=""):
    """-> {name?, tag?, group?}；优先 pane_id，其次 sid。"""
    data = load()
    pane_id = str(pane_id or "").strip()
    sid = str(sid or "").strip()
    if pane_id and pane_id in data["panes"] and isinstance(data["panes"][pane_id], dict):
        return dict(data["panes"][pane_id])
    if sid and sid in data["sids"] and isinstance(data["sids"][sid], dict):
        return dict(data["sids"][sid])
    return {}


def tag_of(pane_id="", sid=""):
    tag = get(pane_id, sid).get("tag")
    return tag if tag in VALID_TAGS else ""


def group_of(pane_id="", sid=""):
    group = get(pane_id, sid).get("group")
    return group if isinstance(group, str) and group.strip() else ""


def name_of(pane_id="", sid=""):
    name = get(pane_id, sid).get("name")
    return name if isinstance(name, str) and name.strip() else ""


def _read_for_write(target):
    try:
        return _normalize(json.loads(target.read_text(encoding="utf-8"))) if target.is_file() else _migrate_from_tasks()
    except (OSError, ValueError, TypeError):
        return _empty()


def update(pane_id="", *, sid="", name=None, tag=None, group=None):
    """更新一条会话的 name / tag / group（传 None 的字段不动）；原子落盘。"""
    pane_id = str(pane_id or "").strip()
    sid = str(sid or "").strip()
    if not pane_id and not sid:
        raise ValueError("缺少会话标识")
    if tag is not None and tag not in VALID_TAGS:
        raise ValueError("tag 只能是 urgent/normal/later")
    target = path()
    with _LOCK:
        data = _read_for_write(target)
        for bucket, key in ((data["panes"], pane_id), (data["sids"], sid)):
            if not key:
                continue
            row = dict(bucket.get(key)) if isinstance(bucket.get(key), dict) else {}
            if name is not None:
                if name.strip():
                    row["name"] = name.strip()
                else:
                    row.pop("name", None)
            if tag is not None:
                row["tag"] = tag
            if group is not None:
                if group.strip():
                    row["group"] = group.strip()
                else:
                    row.pop("group", None)
            bucket[key] = row
        _save_locked(target, data)
    return get(pane_id, sid)


def clear(pane_id="", sid=""):
    """关线或换窗时清掉对应 pane_id / sid 的名字、标急、分组。"""
    pane_id = str(pane_id or "").strip()
    sid = str(sid or "").strip()
    if not pane_id and not sid:
        return
    target = path()
    with _LOCK:
        if not target.is_file():
            return
        data = _read_for_write(target)
        changed = False
        if pane_id and pane_id in data["panes"]:
            data["panes"].pop(pane_id, None)
            changed = True
        if sid and sid in data["sids"]:
            data["sids"].pop(sid, None)
            changed = True
        if changed:
            _save_locked(target, data)


def sync_from_task(task):
    """台账写入后同步快照：已关闭则清除，否则整体覆写该 pane/sid 的条目（新线覆盖旧线）。"""
    if not isinstance(task, dict):
        return
    pane_id = str(task.get("pane") or "").strip()
    sid = str(task.get("session") or "").strip()
    if not pane_id and not sid:
        return
    if task.get("state") == "closed":
        clear(pane_id, sid)
        return
    entry = _task_entry(task)
    if not entry:
        return
    target = path()
    with _LOCK:
        data = _read_for_write(target)
        if pane_id:
            data["panes"][pane_id] = dict(entry)
        if sid:
            data["sids"][sid] = dict(entry)
        _save_locked(target, data)


def set_tag(pane_id, tag, *, sid=""):
    return update(pane_id, sid=sid, tag=tag)


def set_name(pane_id, name, *, sid=""):
    return update(pane_id, sid=sid, name=name)


def set_group(pane_id, group, *, sid=""):
    return update(pane_id, sid=sid, group=group)


def stamp():
    """元信息文件的修改时间串，用于长轮询唤醒。"""
    try:
        return str(path().stat().st_mtime_ns)
    except OSError:
        return "-"


def _err(code, error):
    return code, json.dumps({"ok": False, "error": error}, ensure_ascii=False)


def post_tag(body):
    """核心路由 `POST /sessions/tag`：写核心 session_meta；若总管派活插件开着且带 id/created，同步回台账保持两边一致。"""
    if not isinstance(body, dict):
        return _err(400, "body 必须是 JSON 对象")
    pane = body.get("pane")
    tag = body.get("tag")
    if not isinstance(pane, str) or not pane.strip():
        return _err(400, "缺少会话 pane")
    if not isinstance(tag, str) or tag not in VALID_TAGS:
        return _err(400, "tag 只能是 urgent/normal/later")
    tid = body.get("id", "")
    created = body.get("created", "")
    sid = body.get("sid", "")
    if not all(isinstance(v, str) for v in (tid, created, sid)):
        return _err(400, "id/created/sid 必须是字符串")
    if tid.strip():
        synced = plugins.ask("hub.sync_tag", {"id": tid, "pane": pane, "created": created, "tag": tag}, default=None)
        if synced is not None and synced[0] != 200:
            return synced
    set_tag(pane.strip(), tag, sid=sid.strip())
    return 200, json.dumps({"ok": True, "tag": tag}, ensure_ascii=False)


def post_meta(body):
    """核心路由 `POST /sessions/meta`：改名、标急、换分组统一入口；hub 关闭时仍可独立落盘。"""
    if not isinstance(body, dict):
        return _err(400, "body 必须是 JSON 对象")
    pane = body.get("pane")
    if not isinstance(pane, str) or not pane.strip():
        return _err(400, "缺少会话 pane")
    sid = body.get("sid", "")
    tid = body.get("id", "")
    created = body.get("created", "")
    if not all(isinstance(v, str) for v in (sid, tid, created)):
        return _err(400, "id/created/sid 必须是字符串")
    name = body.get("name")
    tag = body.get("tag")
    group = body.get("group")
    if name is None and tag is None and group is None:
        return _err(400, "至少提供一个要修改的字段（name/tag/group）")
    if name is not None:
        if not isinstance(name, str) or len(name.strip()) > NAME_MAX:
            return _err(400, f"名字必须是字符串且不超过 {NAME_MAX} 字")
    if tag is not None and (not isinstance(tag, str) or tag not in VALID_TAGS):
        return _err(400, "tag 只能是 urgent/normal/later")
    if group is not None and (not isinstance(group, str) or group.strip() not in VALID_GROUPS):
        return _err(400, "group 只能是 work/personal")
    if tid.strip() and plugins.has("hub.sync_title"):  # 台账里的线：归属和编号绑在一起，名字不能空
        if group is not None:
            return _err(409, "这条线的归属由台账定，不能在这里换")
        if name is not None and not name.strip():
            return _err(400, "名字不能为空")
    if tid.strip() and tag is not None:
        synced = plugins.ask("hub.sync_tag", {"id": tid, "pane": pane, "created": created, "tag": tag}, default=None)
        if synced is not None and synced[0] != 200:
            return synced
    if tid.strip() and name is not None and name.strip():
        synced = plugins.ask("hub.sync_title", {"id": tid, "pane": pane, "created": created, "title": name.strip()}, default=None)
        if synced is not None and synced[0] != 200:
            return synced
        name = f"#{tid.strip()} {name.strip()}"
    row = update(pane.strip(), sid=sid.strip(), name=name, tag=tag, group=group.strip() if group is not None else None)
    return 200, json.dumps({"ok": True, "meta": row}, ensure_ascii=False)
