"""机器人实时快照：档案和在线、休眠的常驻会话对上号。列表顶上的机器人区和 /bots/m 用同一份算法。"""
import re
import threading
import time
import uuid
from urllib.parse import quote

import tower_app.features.web.chat.mirror_sessions as sessions
from tower_app.features.web.core.mirror_mask import mask
from tower_app.features.sessions.session_key import identity
from tower_app.features.web.core import mirror_icons as icons, mirror_plugins as plugins
import tower_app.features.web.home.mirror_hub as mirror_hub
import tower_app.features.web.home.mirror_priority as prio
from . import kids, store

_NUMBERED_RE = re.compile(r"^#(?:\d+[A-Za-z]?|[A-Za-z]+)(?![0-9A-Za-z])")
_RAW_PANE_RE = re.compile(r"^w[A-Za-z0-9]+:p[A-Za-z0-9]+$")
_STATE_LABEL = {
    "waiting": "等你处理",
    "running": "运行中",
    "online": "在线待命",
    "sleeping": "休眠中",
    "offline": "未启动",
}


# 由自己的功能起停的，这里不启动也不换工具
SELF_RUN = {"语音前台": "语音前台由语音功能自己启动，不用在这里开"}


def is_resident_pane(pane):
    """非 #编号、非子会话、非无名空窗格的独立常驻会话。"""
    if not isinstance(pane, dict):
        return False
    name = str(pane.get("name") or "").strip()
    pid = str(pane.get("id") or "").strip()
    if not name or _NUMBERED_RE.match(name):
        return False
    if pane.get("owner") and pane.get("owner") != pid:
        return False
    if (name == pid or _RAW_PANE_RE.match(name)) and not pane.get("sid") and not pane.get("sleeping"):
        return False
    return True


def _pane_state(pane, waits=0):
    if not pane:
        return "offline"
    if pane.get("sleeping"):
        return "sleeping"
    if pane.get("status") == "等确认" or waits:
        return "waiting"
    if pane.get("status") == "在跑" or pane.get("line") == "run":
        return "running"
    return "waiting" if pane.get("line") == "you" else "online"


def _waits(pane, item):
    """等用户几件：上一轮留下、现在正跑着的不算；弹着确认框的至少一件。"""
    if not pane or not item or pane.get("sleeping") or pane.get("status") == "在跑":
        return 0
    return max(len(item["mine"]), 1 if item["state"] == "blocked" else 0)


def _note(state, waits, pane, item):
    """大卡和悬停提示上的那句话：在等什么，或最近做了什么。"""
    if state == "offline":
        return "没启动，点一下启动"
    what = "、".join(kids.topic(a["raw"]) for a in item["mine"]) if waits else ""
    if waits:
        return f"等你 {waits} 件" + (f"：{what}" if what else "")
    said = mask(pane.get("sum") or "") or "没有新情况"
    return f"休眠中，{said}" if state == "sleeping" else said


def _can_send(pane):
    if not pane or pane.get("sleeping"):
        return False
    writable = pane.get("can_send") if pane.get("source") == "desktop" else not pane.get("readonly")
    return bool(pane.get("sid") and writable and not pane.get("identity_pending")
                and pane.get("status") in ("空闲", "做完", "在跑"))


def _build_card(profile, pane, item=None, exempt=None, daily=()):
    waits = _waits(pane, item)
    state = _pane_state(pane, waits)
    pid = pane["id"] if pane else ""
    pane = pane or {}
    icon_name = store.safe_icon(profile["icon"])
    name = profile["name"]
    return {
        **{k: profile[k] for k in ("id", "name", "hub", "group", "role", "boss", "focus", "avatar")},
        "tone": store.tone(profile),
        "icon": icon_name,
        "icon_path": icons.path(icon_name),
        "no_sleep_tip": None if exempt is None else name in exempt,
        "restart_daily": name in daily,
        "can_swap": state in ("online", "waiting") and not profile["boss"] and name not in SELF_RUN and name not in daily,
        "self_run": SELF_RUN.get(name, ""),
        "fixed_name": fixed_name(name, daily),
        "state": state,
        "state_label": _STATE_LABEL[state],
        "waits": waits,
        "note": _note(state, waits, pane, item),
        "pane": pid,
        "key": identity(pane) if pane.get("sid") else "",
        "url": f"/s/{quote(pid, safe='')}" if pid else "",
        "agent": pane.get("agent") or "",
        "can_send": _can_send(pane),
        "can_wake": state == "sleeping",
        "can_sleep": state in ("online", "waiting"),
    }


def fixed_name(name, daily=()):
    """别处按名字找它的，不许改名：返回原因，能改返回空串。"""
    if name in SELF_RUN:
        return "语音功能按这个名字找它，不能改名"
    if name in daily:
        return "它每天早上自动交接重启，按这个名字找它，不能改名"
    return "派活和关线按这个名字找它，不能改名" if name in mirror_hub.NAMES else ""


def find_panes(groups):
    """名字 -> 常驻窗口；同名的取最近有动静的那个，其余照常留在会话列表里。"""
    out = {}
    for _, panes in groups or ():
        for pane in panes:
            if is_resident_pane(pane):
                name = str(pane.get("name") or "").strip()
                if name not in out or (pane.get("mt") or 0) > (out[name].get("mt") or 0):
                    out[name] = pane
    return out


def cards(groups, items, full=True):
    """-> (机器人卡片, 档案)。没建过档案、但名字认得的常驻会话也算；items 是 mirror_priority.build 的结果按 id 索引。"""
    data = store.load()
    panes = find_panes(groups)
    exempt = plugins.ask("session.sleep_exempt_names", safe=True) if full else None  # 没开休眠插件是 None，页面就不给这个开关
    daily = (plugins.ask("resident.daily_names", default=(), safe=True) or ()) if full else ()
    bots = list(data["bots"].values())
    known = {b["name"] for b in bots}
    for name in panes:
        one = None if name in known else store.guess(name, data["gone"])
        if one and one["id"] not in data["bots"]:  # 编号还占着 = 用户把那个机器人改了名，不再认回来
            one["group"] = next(g["id"] for g in data["groups"] if g["hub"] == one["hub"])
            bots.append(one)
    return [_build_card(b, panes.get(b["name"]), items.get((panes.get(b["name"]) or {}).get("id")), exempt, daily) for b in bots], data


_FRESH_TTL = 2.0
_STALE_TTL = 30.0
_CACHE_LOCK = threading.Lock()
_CACHE = {"ts": 0.0, "data": None, "gen": 0}
_REVALIDATING = False


def invalidate_cache():
    """配置变更后立刻清空内存快照缓存并递增代际，防止在途旧计算回写污染。"""
    with _CACHE_LOCK:
        _CACHE["ts"] = 0.0
        _CACHE["data"] = None
        _CACHE["gen"] += 1


def _refresh_bg():
    global _REVALIDATING
    with _CACHE_LOCK:
        if _REVALIDATING:
            return
        _REVALIDATING = True
        gen = _CACHE["gen"]

    def _run():
        global _REVALIDATING
        try:
            data = _compute_snapshot(None)
            if data is not None:
                with _CACHE_LOCK:
                    if _CACHE["gen"] == gen:
                        _CACHE["ts"] = time.monotonic()
                        _CACHE["data"] = data
        except Exception as exc:  # 后台刷新没有人接异常：记下来，旧的那份先用着
            store.log_event(uuid.uuid4().hex[:8], "refresh", f"{type(exc).__name__}:{str(exc)[:120]}", ok=False)
        finally:
            with _CACHE_LOCK:
                _REVALIDATING = False

    threading.Thread(target=_run, daemon=True, name="bots-snapshot-swr").start()


def snapshot(groups=None, force=False):
    if groups is not None:
        return _compute_snapshot(groups)
    now = time.monotonic()
    with _CACHE_LOCK:
        data = _CACHE["data"]
        age = now - _CACHE["ts"] if data is not None else _STALE_TTL + 1
        gen = _CACHE["gen"]
    if not force:
        if data is not None and age < _FRESH_TTL:
            return data
        if data is not None and age < _STALE_TTL:
            _refresh_bg()
            return data
    data = _compute_snapshot(None)
    if data is not None:
        with _CACHE_LOCK:
            if _CACHE["gen"] == gen:
                _CACHE["ts"] = time.monotonic()
                _CACHE["data"] = data
    return data


def _compute_snapshot(groups=None):
    if groups is None:
        groups = sessions.sessions()
        if groups is None:
            return None
        sessions._enrich(groups)

    items = prio.build(groups, time.time())
    by_id = {it["id"]: it for it in items}
    bots, data = cards(groups, by_id)
    live = {p["id"]: [mask(str(p.get("name") or p["id"])), _pane_state(p, _waits(p, by_id.get(p["id"])))] for _, panes in groups for p in panes}
    return {"bots": bots, "live": live, "groups": data["groups"], "broken": data["broken"], "tasks": _build_tasks(groups, items, {b["pane"] for b in bots if b["pane"]})}


def _build_tasks(groups, items, bot_panes):
    """提取非机器人的任务会话，按归属隔离（work/personal）与紧急度+等待时长排序。"""
    by_id = {p["id"]: p for _, panes in groups for p in panes}
    out = []
    for it in items:
        pid = it["id"]
        if pid in bot_panes:
            continue
        pane = by_id.get(pid) or {}
        if pane.get("owner") and pane.get("owner") != pid:
            continue
        raw_name = str(pane.get("name") or "").strip()
        if (not raw_name or raw_name == pid or _RAW_PANE_RE.match(raw_name)) and not pane.get("sid") and not pane.get("sleeping"):
            continue
        hub = pane.get("hub")
        if hub not in ("work", "personal"):
            continue
        sleeping = bool(pane.get("sleeping"))
        urgent = bool(it.get("q1") or pane.get("line_tag") == "urgent")
        tier = it.get("tier", 4)
        waiting = (tier <= 1) and not sleeping
        running = (it.get("state") == "working" or tier == 3) and not sleeping
        wait_min = int(round(it["wait"])) if isinstance(it.get("wait"), (int, float)) else 0
        if sleeping:
            st, st_label = "sleeping", "休眠"
        elif it.get("state") == "blocked":
            st, st_label = "blocked", "等你点选"
        elif waiting:
            st, st_label = "waiting", "等你拍"
        elif running:
            st, st_label = "running", "运行中"
        else:
            st, st_label = "idle", "空闲"
        summary = it.get("aw") if waiting and it.get("aw") else (it.get("sum") or "")
        out.append({
            "id": pid,
            "name": mask(it.get("name") or pane.get("name") or pid),
            "hub": hub,
            "urgent": urgent,
            "waiting": waiting,
            "state": st,
            "state_label": st_label,
            "wait_min": wait_min,
            "wait_text": prio.fmt_age(wait_min) if waiting and wait_min > 0 else "",
            "summary": mask(summary),
            "ago": it.get("ago") or "",
            "url": f"/s/{quote(pid, safe='')}",
            "mt": it.get("mt") or 0,
            "can_send": _can_send(pane),
            **kids.extra(pane, it),
            "_rank": (0 if (urgent and waiting) else 1 if it.get("state") == "blocked" else 2 if waiting else 3 if running else 4 if not sleeping else 5),
        })
    out.sort(key=lambda t: (t["_rank"], -t["wait_min"] if t["waiting"] else 0, -t["mt"], t["name"]))
    for t in out:
        t.pop("_rank", None)
    return out
