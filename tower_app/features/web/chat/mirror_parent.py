"""通用父子归属：只读消息库里的 agent_parents，和自动检测结果合并成一张图。
不 import tower_app；读侧只读，不建库、不建表、不写库。"""
import json
import os
from tower_app.features.web.core import fail_log, mirror_plugins
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import quote

TIMEOUT = 0.02
CACHE_TTL = 2.0
MAX_DEPTH = 64
_CACHE, _LOCK = {}, threading.Lock()
_ROOT_CACHE = {}
_ROOT_LOCK = threading.Lock()


def root_dir():
    """仓库根；结果按进程缓存，避免每轮 spawn git。git 失败回退到源码位置。"""
    here = Path(__file__).resolve()
    key = str(here.parent)
    with _ROOT_LOCK:
        if key in _ROOT_CACHE:
            return _ROOT_CACHE[key]
    base = here.parents[4]
    try:
        common = subprocess.run(["git", "rev-parse", "--git-common-dir"], cwd=base,
                                capture_output=True, text=True, timeout=5)
        if common.returncode == 0:
            base = (base / Path(common.stdout.strip())).resolve().parent
    except (OSError, subprocess.SubprocessError):
        pass
    with _ROOT_LOCK:
        _ROOT_CACHE[key] = base
    return base


def database_path():
    """与 tower_app.agent_message_store.database_path() 同口径；环境变量调用时读。"""
    override = os.environ.get("TOWER_AGENT_MESSAGES_DB")
    if override:
        return Path(override).expanduser()
    return root_dir() / ".local" / "agent-messages.sqlite3"


def _uri(path):
    """只读 URI；路径按 URI 规则编码，含空格、?、# 也不会被截断。"""
    return "file:" + quote(str(Path(path).resolve()), safe="/") + "?mode=ro"


def _query(path):
    """只读打开现存库；缺库/缺表/锁忙/损坏都返回 {}，绝不创建文件。"""
    if not Path(path).is_file():
        return {}
    try:
        db = sqlite3.connect(_uri(path), uri=True, timeout=TIMEOUT)
    except sqlite3.Error:
        return {}
    try:
        rows = db.execute("SELECT child_session,parent_session FROM agent_parents").fetchall()
        return {str(c): str(p) for c, p in rows if c and p}
    except sqlite3.Error:
        fail_log.note()
        return {}
    finally:
        db.close()


def load(path=None):
    """-> {child_session: parent_session}；失败一律空，不抛。"""
    try:
        target = Path(path) if path is not None else database_path()
    except OSError:
        return {}
    key = str(target)
    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and now - hit[0] < CACHE_TTL:
            return dict(hit[1])
    try:
        rows = _query(target)
    except Exception:  # noqa: BLE001 - 读侧任何异常都降级为「无登记」
        fail_log.note()
        rows = {}
    with _LOCK:
        _CACHE[key] = (time.monotonic(), dict(rows))
        while len(_CACHE) > 8:
            _CACHE.pop(next(iter(_CACHE)))
    return rows


def formal_task(sid):
    """这个 sid 是否是一条未关的正式台账任务线；台账读不到返回 None（调用方按「读不到」处理）。
    复用 mirror_docs_index 已有的台账读法，不另造读取层；路径按调用时环境变量取。"""
    if not sid:
        return None
    try:
        import tower_app.features.web.home.mirror_docs_index as dix
        rows = json.loads(dix.tasks_path().read_text(encoding="utf-8"))
    except Exception:   # noqa: BLE001 - 台账缺失/读坏：宁可按「查不到」放宽，不能吞掉正式任务完成
        fail_log.note()
        return None
    tasks = rows.get("tasks") if isinstance(rows, dict) else rows
    if not isinstance(tasks, list):
        return None
    return any(isinstance(t, dict) and str(t.get("session") or "") == str(sid)
               and str(t.get("id") or "").strip() and str(t.get("state") or "") != "closed"
               for t in tasks)


def clear_cache():
    mirror_plugins.ask("sessions.parent_cache_clear", safe=True)
    with _LOCK:
        _CACHE.clear()


def _acyclic(edges, base):
    """在已验证的 base 图上按顺序加边，成环/超深的边丢弃。"""
    final = dict(base)
    for child, parent in edges:
        if child in final:
            continue
        node, seen = parent, {child}
        while node in final and node not in seen and len(seen) <= MAX_DEPTH:
            seen.add(node)
            node = final[node]
        if node in seen or len(seen) > MAX_DEPTH:
            continue
        final[child] = parent
    return final


def _graph(explicit, detected, present):
    """先建显式图（explicit 已保证无环），再按 sid 顺序加 detected 边。"""
    explicit_edges = sorted((c, p) for c, p in explicit.items() if c in present and p in present)
    base = _acyclic(explicit_edges, {})  # 显式图先建好并验证，后续 detected 不会顶掉它
    loose = sorted((c, p) for c, p in (detected or {}).items()
                   if c not in explicit and c in present and p in present and c != p)
    return _acyclic(loose, base)


def _children_of(final, present):
    children = {}
    for child in sorted(final):
        children.setdefault(final[child], []).append(child)
    return children


def merge(explicit, detected, groups):
    """-> {"owner": {child_sid: parent_pane}, "children": {parent_sid: [child_sid]},
            "offline": {...}, "present": {...}, "ambiguous": bool}"""
    present, ambiguous = {}, False
    for _, ps in groups:
        for p in ps:
            sid = p.get("sid")
            if not sid:
                continue
            if sid in present and present[sid]["id"] != p["id"]:
                ambiguous = True
                continue
            present.setdefault(sid, p)
    offline = {c: p for c, p in explicit.items() if c not in present or p not in present}
    final = {} if ambiguous else _graph(explicit, detected, present)
    pane_of = {sid: p["id"] for sid, p in present.items()}
    return {"owner": {c: pane_of[p] for c, p in final.items()},
            "children": _children_of(final, present), "offline": offline,
            "present": present, "ambiguous": ambiguous, "final": final}


def root_hubs(parents, groups):
    """每个 child 继承链顶父的 hub；记忆化 + 访问集，与遍历顺序无关。"""
    hub = {p["sid"]: p.get("hub") for _, ps in groups for p in ps if p.get("sid")}
    memo = {}

    def resolve(sid, stack):
        if sid in memo:
            return memo[sid]
        if sid in stack or len(stack) > MAX_DEPTH:
            return hub.get(sid)
        parent = parents.get(sid)
        value = hub.get(sid) if parent is None or parent not in hub else resolve(parent, stack | {sid})
        memo[sid] = value
        return value

    return {sid: resolve(sid, frozenset()) for sid in parents}


def inherit_hubs(groups):
    """按最终 pane 图求根继承，支持无 SID 与多层关系。"""
    mirror_plugins.ask("sessions.inherit_hubs", groups, safe=True)


def _prune_codex_cards(groups, explicit, result):
    """按最终关系清掉旧父 codex 里已改挂/父离线/自环的卡片；原生 helper 与仍有效的保留。
    explicit 是整个图（显式登记），没登记的边一律不动。"""
    present = result["present"]
    final = result["final"]
    keep_by_pane = {}
    for child_sid, parent_sid in final.items():
        parent = present.get(parent_sid)
        if parent is not None:
            keep_by_pane.setdefault(parent["id"], set()).add(child_sid)
    for _, ps in groups:
        for p in ps:
            cards = p.get("codex")
            if not cards or not p.get("sid"):
                continue
            kept = [c for c in cards
                    if c.get("sid") not in explicit or c.get("sid") in keep_by_pane.get(p["id"], set())]
            if len(kept) != len(cards):
                p["codex"] = kept


def _card(present, sid):
    target = present[sid]
    return {"id": target["id"], "sid": sid, "agent": target.get("agent"),
            "name": target.get("name"), "status": target.get("status")}


def detected_edges(groups):
    """从自动识别结果（父的 codex 卡片 + owner）抽出 child->parent：兼容旧 Claude->Codex 链路。"""
    by_pane = {p["id"]: p.get("sid") for _, ps in groups for p in ps if p.get("id")}
    return {c["sid"]: p.get("sid") for _, ps in groups for p in ps
            for c in p.get("codex") or []
            if c.get("sid") and p.get("sid") and (not p.get("owner") or by_pane.get(p["owner"]) == p.get("sid"))}


def link(attach, panes, groups):
    """跑既有 Codex 归因、摘掉原生 helper 行，再把通用 owner 写回 pane；返回新的 groups。"""
    attached = attach(panes, groups) or set()
    groups = [(space, keep) for space, ps in groups if (keep := [p for p in ps if p["id"] not in attached])]
    return _apply(groups)


def _apply(groups, detected=None):
    """SID 显式、pane 显式与严格证明统一成 pane 图；只读登记。消息插件关闭时跳过显式登记。"""
    path = database_path()
    got = mirror_plugins.ask("sessions.parent_graph", groups, load(), path, detected, default=None, safe=True)
    return groups if got is None else got
