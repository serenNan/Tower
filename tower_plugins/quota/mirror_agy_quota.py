"""mirror_agy_quota.py — Antigravity（agy）额度缓存：后台定时开临时 pane 跑 agy 看 /usage 面板，
把 Gemini / Claude&GPT / Argon 三组的 5 小时与周额度解析成 JSON 落盘，看板各处只读这份缓存。

agy 没有可读的额度接口，也没有本地额度文件，只剩终端 `/usage` 面板一条路，所以：
- 采集在临时 tab 的 pane 里跑真 agy，读完 finally 一定关 pane，不留在看板上；
- 失败一律保留旧缓存（面板版式变了、agy 起不来都不能把数清空）；
- 请求路径不采集，只读 `current()` / `for_model()`。

缓存路径调用时读 TOWER_AGY_QUOTA_FILE，默认 <主仓库>/.local/agy-quota.json；日志写 <主仓库>/.local/agy-quota.log
（带 log_rotate），只记时间/运行号/步骤/结果，不写账号与邮箱。
"""
import atexit
import fcntl
import json
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path

import tower_plugins.quota.mirror_agy_parse as agy_parse
from tower_app.features.web.core import background, safe_save
import tower_app.features.web.core.log_rotate as log_rotate

EVERY = 30 * 60        # 空闲后台保持每 30 分钟刷一次（零额外开销）
FIRST_DELAY = 10       # 进程刚起先等看板快照起来，再决定要不要补一次
CACHE_FRESH = 1500     # 定期轮询：缓存比这新就不用补
ACTIVE_FRESH = 10 * 60  # 活跃 agy 会话读额度：超过 10 分钟异步后台补采，避免频繁拉起 agy
TRIGGER_COOLDOWN = 3 * 60  # 异步补采最小冷却，防失败时连发
STALE = 7200           # 超过 2 小时没刷新：一律当过期，不拿旧数冒充
POLL = 0.5
READY_TIMEOUT = 25     # agy 冷启动慢
USAGE_TIMEOUT = 15     # 发出 /usage 后等面板
LABEL = "agy-quota"

# 解析与组归属在 mirror_agy_parse 里（纯函数，可单独测）；这两个名字保持从这里可见，调用方不用改。
parse_usage = agy_parse.parse_usage
group_for_model = agy_parse.group_for_model

GROUPS = agy_parse.GROUPS

_C = {}                     # {"key": (路径, mtime_ns, size), "data": {...}}；文件没变就不重读
_lock = threading.Lock()
_started = False
_stop = None
_running = False
_last_trigger = None
_active = None              # 当前正在采集的 (tab_id, pane_id)，供 stop()/atexit 兜底关闭


def reset():
    """测试用：清缓存与幂等标记。"""
    global _started, _running, _last_trigger, _active
    with _lock:
        _C.clear()
        _started = False
        _running = False
        _last_trigger = None
        _active = None


def _cache():
    p = os.environ.get("TOWER_AGY_QUOTA_FILE")
    return Path(p) if p else log_rotate.log_dir() / "agy-quota.json"


def _log(run, step, msg):
    try:
        path = log_rotate.log_dir() / "agy-quota.log"
        log_rotate.rotate(path, 512 * 1024)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} run={run} step={step} {msg}\n")
    except OSError:
        pass  # 日志写不进不能拖垮采集


# ---- 缓存 -------------------------------------------------------------------

def _payload(path):
    """-> (groups | None, mtime)；按 (路径, mtime_ns, size) 缓存读取结果。"""
    try:
        st = os.stat(path)
    except OSError:
        return None, None
    key = (path, st.st_mtime_ns, st.st_size)
    if _C.get("key") == key:
        return _C["data"], st.st_mtime
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, st.st_mtime
    groups = data.get("groups") if isinstance(data, dict) else None
    ok = {k: v for k, v in (groups.items() if isinstance(groups, dict) else ()) if isinstance(v, dict)} or None
    _C.update(key=key, data=ok)
    return ok, st.st_mtime


def current(now=None):
    """-> {"groups", "age", "stale", "at"}；缓存缺失/损坏返回 None。stale = 太旧或任一档已过重置时间。"""
    now = time.time() if now is None else now
    groups, mtime = _payload(str(_cache()))
    if not groups:
        return None
    age = max(0.0, now - mtime)
    ats = [w.get("resets_at") for g in groups.values() for w in g.values()
           if isinstance(w, dict) and isinstance(w.get("resets_at"), (int, float))]
    stale = age > STALE or any(at < now for at in ats)
    return {"groups": groups, "age": age, "stale": stale, "at": mtime}


def _rem(cell, key):
    return cell.get(key) if isinstance(cell, dict) else None


def for_model(model, now=None):
    """模型对应的额度快照（未过期才有）；拿不到返回 None。
    键：five_remaining/five_used/five_at、seven_remaining/seven_used/seven_at、group、age。"""
    group = group_for_model(model)
    if not group:
        return None
    cur = current(now)
    if cur is None or cur["stale"] or cur["age"] > ACTIVE_FRESH:
        trigger_if_needed()
    if not cur or cur["stale"]:
        return None
    g = cur["groups"].get(group)
    if not isinstance(g, dict):
        return None
    five, seven = g.get("five_hour") or {}, g.get("weekly") or {}
    if _rem(five, "remaining") is None and _rem(seven, "remaining") is None:
        return None
    return {"five_remaining": _rem(five, "remaining"), "five_used": _rem(five, "used"),
            "five_at": _rem(five, "resets_at"), "seven_remaining": _rem(seven, "remaining"),
            "seven_used": _rem(seven, "used"), "seven_at": _rem(seven, "resets_at"),
            "group": group, "age": cur["age"]}


# ---- 采集 -------------------------------------------------------------------

def _json(*args, timeout=10):
    try:
        r = subprocess.run(["herdr", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    try:
        data = json.loads(r.stdout)
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _ok(*args, timeout=10):
    try:
        return subprocess.run(["herdr", *args], capture_output=True, text=True, timeout=timeout).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _read(pane, timeout=10):
    """`herdr pane read` 直接输出屏幕文本（不是 JSON）。"""
    try:
        r = subprocess.run(["herdr", "pane", "read", pane, "--source", "visible"],
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def _id(obj, key):
    return obj.get(key) if isinstance(obj, dict) else (obj if isinstance(obj, str) else None)


def _open():
    """开一个不抢焦点的临时 tab -> (tab_id, pane_id)；并给 pane 打上 LABEL 避免污染左侧会话列表。"""
    data = _json("tab", "create", "--cwd", os.path.expanduser("~"), "--no-focus", "--label", LABEL)
    res = (data or {}).get("result")
    res = res if isinstance(res, dict) else {}
    tab, pane = _id(res.get("tab"), "tab_id"), _id(res.get("root_pane"), "pane_id")
    if pane:
        _ok("pane", "rename", pane, LABEL)
    return tab, pane


def _pane_alive(pane):
    """检查 pane 是否仍存在（herdr pane get 返回非空结果视为存活）。"""
    if not pane:
        return False
    return _json("pane", "get", pane, timeout=5) is not None


def _close(tab, pane, run=None):
    """关闭临时采集 pane/tab：单 pane tab 关掉 pane 即自动销毁，避免无意义 tab_not_found；失败则降级重试并复核。"""
    closed = False
    if pane:
        for attempt in range(2):
            if _ok("pane", "close", pane):
                closed = True
                break
            if attempt == 0:
                _ok("pane", "send-keys", pane, "C-c", timeout=5)
                time.sleep(0.2)
    if not closed and tab:
        closed = _ok("tab", "close", tab)
    if pane and not closed and _pane_alive(pane):
        _ok("pane", "close", pane)
        if run:
            _log(run, "close", f"retry pane={pane} alive={_pane_alive(pane)}")
    elif run and not closed and (pane or tab):
        _log(run, "close", f"failed pane={pane} tab={tab}")


def cleanup_orphans(run=None):
    """清理上次进程被重启/中断遗留的 agy-quota 孤儿 pane 与空 tab（须在持有采集排他锁时调用）。"""
    cleaned = 0
    pdata = _json("pane", "list", timeout=8)
    panes = ((pdata or {}).get("result") or {}).get("panes") or []
    for p in panes if isinstance(panes, list) else ():
        if isinstance(p, dict) and (p.get("label") or "").strip() == LABEL and p.get("pane_id"):
            _close(p.get("tab_id"), p["pane_id"], run=run)
            cleaned += 1
    tdata = _json("tab", "list", timeout=8)
    tabs = ((tdata or {}).get("result") or {}).get("tabs") or []
    for t in tabs if isinstance(tabs, list) else ():
        if isinstance(t, dict) and (t.get("label") or "").strip() == LABEL and t.get("tab_id"):
            if _ok("tab", "close", t["tab_id"]):
                cleaned += 1
    if cleaned and run:
        _log(run, "cleanup", f"orphans={cleaned}")
    return cleaned


def _poll(pane, ok, timeout):
    """轮询读屏直到 ok(text)；超时返回 None。"""
    deadline = time.monotonic() + timeout
    while True:
        text = _read(pane)
        if text is not None and ok(text):
            return text
        if time.monotonic() >= deadline:
            return None
        time.sleep(POLL)


def _wait_ready(pane):
    """等 agy 起来：连续两次读到同一段非空画面就算就绪（不猜提示符长什么样）。"""
    deadline = time.monotonic() + READY_TIMEOUT
    prev = None
    while True:
        text = _read(pane)
        if text and text.strip() and text == prev:
            return text
        prev = text
        if time.monotonic() >= deadline:
            return None
        time.sleep(POLL)


def _quota_screen(text):
    return bool(text) and "Models & Quota" in text and "%" in text


def _write(path, now, groups):
    """原子写：失败不破坏旧缓存。"""
    safe_save.write(path, json.dumps({"at": int(now), "groups": groups}, ensure_ascii=False))


def refresh(now=None):
    """开临时 pane 跑一次 agy -> /usage -> 解析落盘。成功 True；失败记日志、保留旧缓存、返回 False。"""
    now = time.time() if now is None else now
    run = uuid.uuid4().hex[:6]
    path = _cache()
    lock = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = open(str(path) + ".lock", "w")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:  # 上一轮还在跑：这一轮直接让出，不排队
        _log(run, "lock", type(exc).__name__)
        if lock is not None:
            lock.close()
        return False
    global _active
    tab = pane = None
    try:
        cleanup_orphans(run=run)
        tab, pane = _open()
        if not pane:
            _log(run, "open", "no-pane")
            return False
        with _lock:
            _active = (tab, pane)
        _log(run, "open", f"ok pane={pane}")
        _json("pane", "run", pane, "agy")
        if _wait_ready(pane) is None:
            _log(run, "ready", "timeout")
            return False
        _log(run, "ready", "ok")
        if not (_ok("pane", "send-text", pane, "/usage") and _ok("pane", "send-keys", pane, "Enter")):
            _log(run, "send", "failed")
            return False
        text = _poll(pane, _quota_screen, USAGE_TIMEOUT)
        if text is None:
            _log(run, "read", "timeout")
            return False
        groups = parse_usage(text, now)
        if not groups:
            _log(run, "parse", "no-field")
            return False
        _write(path, now, groups)
        _log(run, "write", "groups=" + ",".join(sorted(g for g in groups if g in GROUPS)))
        return True
    except Exception as exc:  # 采集失败一律不动旧缓存
        _log(run, "fail", type(exc).__name__)
        return False
    finally:
        with _lock:
            _active = None
        _close(tab, pane, run=run)
        try:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()
        except (OSError, AttributeError):
            pass


def _run_async():
    global _running
    try:
        refresh()
    finally:
        with _lock:
            _running = False


def trigger_if_needed():
    """活跃会话读到较旧/过期缓存时非阻塞触发一次后台补采；未 start()、预览模式、正在采或冷却期内直接跳过。"""
    global _running, _last_trigger
    if os.environ.get("TOWER_PREVIEW") == "1":
        return False
    mono = time.monotonic()
    with _lock:
        if not _started or _running or (_last_trigger is not None and (mono - _last_trigger) < TRIGGER_COOLDOWN):
            return False
        _running = True
        _last_trigger = mono
    try:
        threading.Thread(target=_run_async, name="agy-quota-once", daemon=True).start()
        return True
    except Exception:
        with _lock:
            _running = False
        return False


def _round():
    cur = current()
    if cur is None or cur["stale"] or cur["age"] > CACHE_FRESH:
        refresh()


def start():
    """幂等：起一个后台 daemon 线程，空闲每 30 分钟刷一次；活跃读到超 10 分钟缓存时异步补采。"""
    global _started, _stop
    with _lock:
        if _started:
            return
        _started = True
        ev = _stop = threading.Event()
    background.every(_round, EVERY, first=FIRST_DELAY, name="agy-quota", stop_event=ev)


def _cleanup_active():
    global _active
    with _lock:
        act, _active = _active, None
    if act:
        _close(act[0], act[1])


atexit.register(_cleanup_active)


def stop():
    global _started, _stop
    with _lock:
        ev, _stop, _started = _stop, None, False
    if ev is not None:
        ev.set()
    _cleanup_active()
