"""status v2 契约：身份与分组同源、错误码、taken_at、git_calls、Server-Timing。

路由形状不变（GET /s/<pane>/gitchanges），旧前端读不到新字段时按现状退化显示。"""
import json
import os
import re
import time
import threading
from urllib.parse import parse_qs, unquote

from tower_plugins.git_changes import mirror_git, mirror_git_changes as gc

from tower_app.features.web.core import fail_log
import tower_plugins.git_changes.mirror_git_own as own
import tower_plugins.git_changes.mirror_git_resolve as resolve
import tower_plugins.git_changes.mirror_git_snapshot as snap
import tower_plugins.git_changes.mirror_git_upstream as up
import tower_app.features.web.chat.mirror_sessions as sess
from tower_plugins.git_changes.mirror_git_payload import envelope, limit, missing, timing_header
from tower_app.features.web.core.mirror_session_id import URL_RE
from tower_app.features.web.core.mirror_transcript import transcript_path

JSON_TYPE = "application/json"
BUDGET_MS = 3000
RX = re.compile(rf"^/s/({URL_RE})/gitchanges(?:/(staged|unstaged|untracked|merged)/(?P<path>.+?))?$")


def match(path):
    m = RX.match(path.split("?", 1)[0])
    if not m:
        return None
    return unquote(m.group(1)), m.group(2), (unquote(m.group(3)), None) if m.group(3) else None


def match_wt(path):
    """/s/<pane>/gitwt -> (pane id, None) | None；只用于手选开关。"""
    m = re.fullmatch(rf"/s/({URL_RE})/gitwt", path.split("?", 1)[0])
    return (unquote(m.group(1)), None) if m else None


def wt_param(query):
    """从 query 取 wt（已由解析层校验）；空 / 缺失 -> None，不参与拼命令。"""
    value = (parse_qs(query or "").get("wt") or [""])[0]
    return value or None


def _cwd(pid):
    try:
        pane = next((p for _, ps in sess.sessions(stale_ok=True) or [] for p in ps if p["id"] == pid), None)
        return mirror_git._cwd(transcript_path(pane)) if pane else None
    except Exception:
        fail_log.note()
        return None


def _panes():
    """本次请求共用的一份 pane 快照：核父子登记、算 shared 都用它，不再重复发现。"""
    try:
        return [p for _, ps in sess.sessions(stale_ok=True) or [] for p in ps]
    except Exception:
        fail_log.note()
        return []


def _pane(pid, panes=None):
    rows = panes if panes is not None else _panes()
    return next((p for p in rows if p["id"] == pid), None)


def worktree(pid, wt=None, panes=None):
    """改动与历史共用的一份解析（选项 / 当前选中 / 来源 / 分支）；读不了就 cwd 为空。"""
    return resolve.block(_pane(pid, panes), wt, panes)


def save_pick(pid, value):
    """POST /s/<pane>/gitwt 的唯一写入口：先按白名单校验，再原子写；GET 永不走这里。"""
    return resolve.save(_pane(pid), value)


def _shared(cwd, pid="", rows=None):
    """同 realpath worktree 上有几个会话在用（含自己）；不联网。"""
    panes = []
    try:
        known = rows if rows is not None else _panes()
        real = os.path.realpath(cwd)
        for p in known:
            try:
                c = mirror_git._cwd(transcript_path(p))
            except Exception:
                fail_log.note()
                continue
            if c and os.path.realpath(c) == real:
                panes.append(p["id"])
    except (OSError, ValueError):
        return {"n": 1 if pid else 0, "panes": [pid] if pid else []}
    if pid and pid not in panes:
        panes.append(pid)
    return {"n": len(panes), "panes": panes}


def _get(pid, group, target, wt=None, block=None, panes=None):
    """-> (状态码, 正文, content-type, 额外响应头)。错误与空组分开，不伪装 clean。"""
    started = time.perf_counter()
    rows = panes if panes is not None else _panes()
    block = block if block is not None else worktree(pid or "", wt, rows)
    cwd = block.get("cwd")
    if not cwd:
        body = missing(pid or "", started, BUDGET_MS, block)
        return 200, json.dumps(body), JSON_TYPE, {"Server-Timing": timing_header(body)}
    if group is None:
        listed, meta = snap.get(cwd, gc.list_changes, blocking=False)
        if listed is None:  # 排队满且无旧快照：明确 busy，不假装成功
            body = {**missing(pid or "", started, BUDGET_MS), "error": "Git 正忙，请稍后刷新",
                    "error_code": "busy", "state": "error", "cache": {"hit": False, "stale": True}}
            body["worktree"] = block.get("worktree")
            return 200, json.dumps(body), JSON_TYPE, {"Server-Timing": timing_header(body)}
        root = listed.get("root") or cwd
        up.attach(listed, root)
        body = envelope(listed, meta, cwd, _shared(root, pid or "", rows), BUDGET_MS)
        body["worktree"] = block.get("worktree")
        body["own"] = own.block(_pane(pid, rows), body)
        if meta.get("took_ms", 0) > BUDGET_MS or (time.perf_counter() - started) * 1000 > BUDGET_MS:
            body.update(error="读取超时（超过整请求预算）", error_code="timeout", state="stale",
                        complete=False, limit_hit=body.get("limit_hit", False))
            return 504, json.dumps(body), JSON_TYPE, {"Server-Timing": timing_header(body)}
        return 200, json.dumps(body), JSON_TYPE, {"Server-Timing": timing_header(body)}
    path, sig = target
    if group == "merged":
        out = own.patch(_pane(pid, rows), cwd, path)
    else:
        out = gc.file_patch(cwd, group, path, sig, listed=snap.peek(cwd), refresh=snap.get)
    code = out.pop("status", 200)
    body = {**out, "timing_ms": {"total": round((time.perf_counter() - started) * 1000, 2)}}
    return code, json.dumps(body), JSON_TYPE, {"Server-Timing": timing_header(body)}


_REQUEST_LOCK = threading.Lock()
_WORKERS = threading.BoundedSemaphore(4)
_PENDING = {}
_PREVIOUS = {}


def _fallback(pid, cwd, started, reason, block=None):
    """超时 / 忙碌：只给这根树自己的旧响应，绝不借另一根树的正文（否则切树后会看到别处的改动）。"""
    with _REQUEST_LOCK:
        key = _key(pid, cwd)
        previous = _PREVIOUS.get(key)
        if previous:
            _PREVIOUS[key] = _PREVIOUS.pop(key)
    if block and block.get("error_code"):
        body = missing(pid or "", started, BUDGET_MS, block)
        return 200, json.dumps(body), JSON_TYPE, {"Server-Timing": timing_header(body)}
    body = json.loads(previous[1]) if previous else missing(pid or "", started, BUDGET_MS, block)
    body.update(error="Git 读取超时" if reason == "timeout" else "Git 正忙，请稍后刷新",
                error_code=reason, state="stale" if previous else "error", complete=False,
                cache={"hit": bool(previous), "stale": True})
    body["taken_ago_ms"] = max(0, int(time.time() * 1000) - body["taken_at"])
    body["timing_ms"]["total"] = round((time.perf_counter() - started) * 1000, 2)
    return 200, json.dumps(body), JSON_TYPE, {"Server-Timing": timing_header(body)}


def _key(pid, wt):
    """在途 / 旧响应按「会话 + 这次要看的那棵树」分开：同一 pane 快速切树时互不堵、也不互相覆盖。
    wt 只取 URL 显式值或该会话已存的手选（都不读 Git、不解析 transcript），同一次请求前后算得一致。"""
    return pid, os.path.realpath(wt) if wt else ""


def _sel(pid, wt=None):
    """分桶身份：URL 显式值，否则该会话已存的手选，否则 auto。不读 Git、不做白名单校验。"""
    return wt or resolve.picked(_pane(pid)) or ""


def _list_worker(pid, job):
    try:
        rows = _panes()
        job["block"] = worktree(pid, job.get("wt"), rows)
        job["result"] = _get(pid, None, None, job.get("wt"), job["block"], rows)
        if job["result"][0] == 200:
            body = json.loads(job["result"][1])
            if body.get("error_code") == "none":
                with _REQUEST_LOCK:
                    key = job["key"]
                    _PREVIOUS.pop(key, None)
                    _PREVIOUS[key] = job["result"]
                    while len(_PREVIOUS) > snap.LRU:
                        _PREVIOUS.pop(next(iter(_PREVIOUS)))
    except Exception as exc:
        job["error"] = exc
    finally:
        with _REQUEST_LOCK:
            _PENDING.pop(job["key"], None)
        _WORKERS.release()
        job["done"].set()


def get(pid, group, target, wt=None):
    """列表整轮（包括 cwd/shared/upstream）最多等预算；后台全局最多四个、每 pane 每棵树一个。
    wt 是 URL 显式指定、已按白名单校验的 worktree（可空）；只切显示，不执行 checkout。"""
    if group is not None:
        return _get(pid, group, target, wt)
    started = time.perf_counter()
    key = _key(pid, _sel(pid, wt))
    with _REQUEST_LOCK:
        pending = _PENDING.get(key)
        busy = pending is not None or not _WORKERS.acquire(blocking=False)
        if not busy:
            job = {"done": threading.Event(), "wt": wt, "key": key}
            _PENDING[key] = job
    if busy:
        return _fallback(*key, started=started, reason="busy", block=(pending or {}).get("block"))
    try:
        threading.Thread(target=_list_worker, args=(pid, job), daemon=True,
                         name="git-list").start()
    except Exception:
        with _REQUEST_LOCK:
            _PENDING.pop(key, None)
        _WORKERS.release()
        raise
    if not job["done"].wait(max(0, BUDGET_MS / 1000 - (time.perf_counter() - started))):
        return _fallback(*key, started=started, reason="timeout", block=job.get("block"))
    if "error" in job:
        if isinstance(job["error"], (OSError, ValueError)):
            return _fallback(*key, started=started, reason="timeout", block=job.get("block"))
        raise job["error"]
    return job["result"]
