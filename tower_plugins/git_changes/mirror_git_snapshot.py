"""会话 worktree 的 Git 状态快照缓存：按 worktree realpath 单飞、指纹失效（HEAD 提交 / index；暂不含分支名，改名最多延迟一个 TTL 刷新）。

- 指纹变了立即失效；TTL 5s 内直接命中，满 1s 后单飞后台重算工作文件。
- 非阻塞的列表请求超了 TTL 但指纹没变：先回旧快照标 stale 并后台重算，不让切会话等一次 git status。
- 同键并发请求合并成一次读取；不同键并行（受 mirror_git_gate 全局并发 4 约束）。
- 指纹检查走常驻 sidecar 进程（`git cat-file --batch`），不再为每次请求拉子进程：
  交互式快速点开文件时这一项远低于单次 `git` 启动开销（7–9ms/次）。
- 3 秒整请求预算：超时则返回上一份快照并标 stale（无快照时报 timeout）。
"""
import json
import os
import shutil
import subprocess
import threading
import time

from tower_app.features.web.core import fail_log
import tower_plugins.git_changes.mirror_git_gate as mirror_git_gate
from tower_plugins.git_changes.mirror_git_sidecar import Sidecar

TTL, LRU, BUDGET = 5.0, 64, 3.0
REFRESH_AFTER = 1.0
STALE_MAX = 120.0  # 非阻塞列表请求：超 TTL 但指纹未变时，这么久以内先回旧快照再后台重算
_REFRESH_SLOTS = threading.BoundedSemaphore(4)
_CACHE = {}
_LOCK = threading.Lock()
_INFLIGHT = {}


def _git_path_index(root):
    """index 的绝对路径（worktree 与主树共用 index 的情况 git 会自己给对）。"""
    r = subprocess.run(["git", "--no-optional-locks", "rev-parse", "--git-path", "index"],
                       cwd=root, capture_output=True, text=True, timeout=2)
    path = (r.stdout or "").strip()
    if not path:
        return os.path.join(root, ".git", "index")
    return path if os.path.isabs(path) else os.path.join(root, path)


def _ref_path(root, ref):
    for base in ("--git-common-dir", "--absolute-git-dir"):
        r = subprocess.run(["git", "--no-optional-locks", "rev-parse", base],
                           cwd=root, capture_output=True, text=True, timeout=2)
        d = (r.stdout or "").strip()
        if not d:
            continue
        d = d if os.path.isabs(d) else os.path.join(root, d)
        p = os.path.join(d, "refs", "heads", ref)
        if os.path.exists(p):
            return p
    return None


def _git_sidecar_factory(root):
    return {"sidecar": Sidecar(root), "index": None, "ref": None}


def fingerprint(root, state=None):
    """-> (fingerprint_dict, took_ms)；只读；无 Git 子进程（sidecar 常驻）。"""
    state = state if state is not None else _factory(root)
    t0 = time.perf_counter()
    if state["index"] is None:
        state["index"] = _git_path_index(root)
    side = state["sidecar"]
    if not side.alive():
        side.close()
        state["sidecar"] = side = Sidecar(root)
    spec = ["HEAD"]
    info = side.query(spec)
    head_oid, head_body = info["HEAD"]
    ref = ""
    if head_oid != "missing" and head_body.startswith(b"ref:"):
        ref = head_body.decode("utf-8", "surrogateescape").split(" ", 1)[1].strip()
    ref_oid = None
    if ref:
        if state["ref"] != ref:
            state["ref"] = ref
            state["ref_path"] = _ref_path(root, ref.replace("refs/heads/", "", 1))
        r = side.query([ref])
        v = r.get(ref, ("missing", b""))[0]
        ref_oid = None if v == "missing" else v
    idx = _stat(state["index"])
    fp = dict(head=head_oid, ref=ref, ref_oid=ref_oid, index=idx)
    return fp, (time.perf_counter() - t0) * 1000


def _stat(path):
    try:
        st = os.stat(path)
        return f"{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        return "0"


def _factory(root):
    """按 root 复用 sidecar；进程死了下次重建。"""
    with _LOCK:
        st = _FACTORY.get(root)
    if st is None:
        st = _git_sidecar_factory(root)
        with _LOCK:
            _FACTORY[root] = st
            if len(_FACTORY) > LRU:
                old = _FACTORY.pop(next(iter(_FACTORY)))
                old["sidecar"].close()
    return st


_FACTORY = {}


def close_all():
    """测试与进程退出用：关掉所有 sidecar。"""
    with _LOCK:
        states = list(_FACTORY.values())
        _FACTORY.clear()
    for s in states:
        s["sidecar"].close()


def get(root, build, blocking=True):
    """取快照（或上一份旧的）。

    build(root) -> dict（至少含 sig/taken_at）；命中且指纹未变直接返回旧快照；
    指纹变或超 TTL 同步 build；TTL 内满 1s 后后台重算。同 root 单飞。
    返回 (snapshot, meta)；meta = {hit, stale, took_ms, fingerprint_ms, built_ms, skipped}。
    """
    key = os.path.realpath(root)
    now = time.monotonic()
    with _LOCK:
        ent = _CACHE.get(key)
        inflight = _INFLIGHT.get(key)
        if inflight is None:
            _INFLIGHT[key] = threading.Event()
        ev = _INFLIGHT[key]
    if inflight is not None:
        fresh = ent and now - ent["at"] < TTL
        done = inflight.wait(BUDGET if blocking and not fresh else 0)
        with _LOCK:
            ent = _CACHE.get(key)
        fresh = ent and time.monotonic() - ent["at"] < TTL
        return (ent["snap"] if ent else None), dict(hit=bool(ent), stale=not bool(fresh),
                                                  skipped=not done, joined=True, took_ms=0.0)
    t0 = time.perf_counter()
    refresh = None
    try:
        with mirror_git_gate.slot(key, blocking=blocking) as got:
            if got is None:
                fresh = ent and time.monotonic() - ent["at"] < TTL
                return (ent["snap"] if ent else None), dict(hit=bool(ent), stale=not bool(fresh),
                                                          skipped=True, took_ms=0.0)
            fp, fp_ms = fingerprint(root, _factory(root))
            if ent and now - ent["at"] < TTL and fp == ent["fp"]:
                if now - ent["at"] >= REFRESH_AFTER:
                    refresh = fp
                return ent["snap"], dict(hit=True, stale=False, took_ms=fp_ms,
                                         fingerprint_ms=fp_ms, built_ms=0.0)
            if not blocking and ent and now - ent["at"] < STALE_MAX and fp == ent["fp"]:
                refresh = fp  # 列表请求：过了 TTL 但提交/index 没变，先回旧的标 stale，后台重算，前端稍后自取新的
                return ent["snap"], dict(hit=True, stale=True, took_ms=fp_ms,
                                         fingerprint_ms=fp_ms, built_ms=0.0)
            snap = build(root)
            built = (time.perf_counter() - t0) * 1000
            _save(key, snap, fp, ev)
            return snap, dict(hit=False, stale=False, took_ms=built, fingerprint_ms=fp_ms,
                              built_ms=built)
    except (OSError, ValueError, subprocess.SubprocessError):
        if ent:
            return ent["snap"], dict(hit=True, stale=True, took_ms=(time.perf_counter() - t0) * 1000)
        raise
    finally:
        # 此时 gate 已退出，后台任务才尝试获取槽；ev 转交，避免同目录重算堆积。
        if refresh is None or not _start_refresh(root, key, build, refresh, ev):
            _finish(key, ev)


def _save(key, snapshot, fp, event):
    with _LOCK:
        if _INFLIGHT.get(key) is event:
            _CACHE[key] = {"snap": snapshot, "at": time.monotonic(), "fp": fp}
            while len(_CACHE) > LRU:
                _CACHE.pop(next(iter(_CACHE)))


def _finish(key, event):
    with _LOCK:
        if _INFLIGHT.get(key) is event:
            _INFLIGHT.pop(key, None)
    event.set()


def _start_refresh(root, key, build, fp, event):
    if not _REFRESH_SLOTS.acquire(blocking=False):
        return False
    def refresh():
        try:
            with mirror_git_gate.slot(key, blocking=False) as got:
                if got is not None:
                    snapshot = build(root)
                    if not snapshot.get("error"):
                        _save(key, snapshot, fp, event)
        except (OSError, ValueError, subprocess.SubprocessError):
            fail_log.note()  # 旧快照仍有效，超过 TTL 后同步读取会明确报错。
        finally:
            _finish(key, event)
            _REFRESH_SLOTS.release()
    try:
        threading.Thread(target=refresh, daemon=True, name="git-refresh").start()
    except RuntimeError:
        _REFRESH_SLOTS.release()
        return False
    return True


def peek(root):
    """不跑 Git，取已有快照（用于 patch 复用）；过期也返回，调用方自己判断 stale。"""
    with _LOCK:
        ent = _CACHE.get(os.path.realpath(root))
    return ent["snap"] if ent else None


def clear():
    with _LOCK:
        _CACHE.clear()
        _INFLIGHT.clear()
