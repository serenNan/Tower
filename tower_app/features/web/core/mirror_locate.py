"""mirror_locate.py — 定位会话 transcript：各 runtime 根目录、Codex 分页段的活动段选择与 TTL 缓存。
路径常量调用时读环境变量（不在 import 时算）。mirror_transcript 仍是对外入口，函数在这里实现。"""
import glob
import os
import re
import threading
import time

import tower_app.features.sessions.ai as ai

_TP = {}  # (agent, sid, 环境) -> (链尾路径, 校验时刻)；TTL 内只 stat，过期才重扫候选（新 fork ≤ TTL 内可见）
_FLIGHT, _FLIGHT_GUARD = {}, threading.Lock()  # 同一会话同时只许一个线程重扫目录
TTL = 2.0  # 秒；TOWER_TRANSCRIPT_TTL 覆盖


FIXED_TTL = 60.0  # claude 和标了 STEADY 的：一个会话号的记录文件建好就不挪，文件还在就多复用一阵，不每 2 秒全盘 glob 一遍


def ttl(agent=None):
    raw = os.environ.get("TOWER_TRANSCRIPT_TTL")
    try:
        if raw is not None:
            return max(0.0, float(raw))
    except ValueError:
        pass
    return FIXED_TTL if ai.fact(agent, "STEADY") else TTL


def root(agent):
    """各 runtime 的 transcript 根目录。"""
    if ai.can(agent, "root"):
        return ai.call(agent, "root")
    return None


def find(pane):
    sid = re.sub(r"[^0-9A-Za-z-]", "", pane.get("sid") or "")
    if not sid:
        return None
    if ai.can(pane, "locate"):
        return ai.call(pane, "locate", pane, sid)
    if ai.can(pane, "find"):
        return ai.call(pane, "find", sid)
    return None


def transcript_path(pane):
    """pane dict -> jsonl 路径或 None；同一会话选项在 TTL 内不重复扫目录。"""
    if not pane.get("sid"):
        return None
    if ai.apart(pane):
        return ai.call(pane, "source", pane)
    if ai.can(pane, "source"):
        path = ai.call(pane, "source", pane)
        if path:
            return path
    key = (pane.get("agent"), pane.get("sid"), os.environ.get("TOWER_CODEX_SESSIONS"), os.environ.get("CODEX_HOME"), os.environ.get("TOWER_CLAUDE_PROJECTS"), os.environ.get("TOWER_AGY_HOME"))
    now = time.monotonic()
    hit = _TP.get(key)
    if hit and now - hit[1] < ttl(pane.get("agent")) and os.path.isfile(hit[0]):
        return hit[0]  # 常态追加：文件还在就直接用，内容变化由读取层按 stat 看到
    with _FLIGHT_GUARD:
        if len(_FLIGHT) > 512:
            _FLIGHT.clear()
        lock = _FLIGHT.setdefault(key, threading.Lock())
    old = hit[0] if hit and os.path.isfile(hit[0]) else None
    if not lock.acquire(blocking=old is None):
        return old  # 别的请求正在重扫：先用仍在的旧路径，不跟着一起扫
    try:
        again = _TP.get(key)
        if again and again is not hit and again[1] >= now and os.path.isfile(again[0]):
            return again[0]  # 等锁期间别人已经扫完
        p = find(pane)
        if p:
            if len(_TP) > 512:
                _TP.clear()
            _TP[key] = (p, time.monotonic())
        else:
            _TP.pop(key, None)
        return p
    finally:
        lock.release()


def chain(path, root_dir=None):
    """路径 -> 段落链；非分页记录（claude/pi/opencode/虚拟源）返回 None，仍走旧单路径读。"""
    if not isinstance(path, str) or ai.owner(path):
        return None
    for key in ai.keys():
        if ai.can(key, "chain"):
            got = ai.call(key, "chain", path, root_dir, ttl())
            if got is not None:
                return got
    return None
