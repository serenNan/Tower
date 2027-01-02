"""Git 面板「哪棵树」的内存侧辅助：本会话碰过的树（involved，按证据缓存）、多候选里最近写入 / 最近活动的那棵、
失效 / 已进 main 的树不再当候选。只读，不写任何东西；git 只在判「已进 main」时跑一次并缓存。"""
import os
import subprocess
import threading
import time

from tower_plugins.git_changes import mirror_git_run

import tower_plugins.git_changes.mirror_git_cache_lru as lru
import tower_plugins.git_changes.mirror_git_worktree as worktree

MERGED_TTL = ACTIVITY_TTL = 120
STAT_CAP, CAND_CAP = 200, 8   # 一棵树最多 stat 这么多个未提交文件；一次最多问这么多棵候选
_PROFILE, _MERGED, _ACT, _LOCK = {}, {}, {}, threading.Lock()


def forget():
    """只给测试用：清空缓存。"""
    with _LOCK:
        _PROFILE.clear()
        _MERGED.clear()
        _ACT.clear()


def _mtime(path, fallback=0.0):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return fallback


def _build(strong, weak, roots):
    """-> {owners: 读写碰过的树, newest: {树: 该树最近一次写入的文件}}；每条路径只归属一次。"""
    owners, newest = set(), {}
    for rows, write in ((weak, False), (strong, True)):
        for path, idx in rows:
            tree = worktree.owner(path, roots)
            if not tree:
                continue
            owners.add(tree)
            if write and idx >= newest.get(tree, (-1, ""))[0]:
                newest[tree] = (idx, path)
    return {"owners": owners, "newest": {t: p for t, (_, p) in newest.items()}}


def profile(strong, weak, roots):
    """按证据（evidence 缓存命中时同一对列表对象）+ 树列表缓存 _build；证据或树列表一变就重算。"""
    key, rk = (id(strong), id(weak)), tuple(roots)
    with _LOCK:
        hit = lru.touch(_PROFILE, key)
    if hit and hit[0] is strong and hit[1] is weak and hit[2] == rk:
        return hit[3]
    built = _build(strong, weak, roots)
    lru.put(_PROFILE, key, (strong, weak, rk, built), _LOCK)
    return built


def involved(here, strong, weak, roots, index):
    """本会话碰过的非主树（cwd 所在 + 读写路径归属），前端下拉据此排前面。"""
    owners = profile(strong, weak, roots)["owners"] | {here}
    return sorted(p for p in owners if p and p in index and not index[p].get("main"))


def activity(tree):
    """树的最近活动 = 未提交改动文件最新 mtime 与 HEAD 提交时间取大；没有写入证据（执行者已关等）时的兜底。
    结果缓存 ACTIVITY_TTL 秒（每棵树窗口内最多跑一次 git）；stat 最多 STAT_CAP 个；出错按 0。"""
    now = time.monotonic()
    with _LOCK:
        hit = lru.touch(_ACT, tree)
    if hit and now - hit[0] < ACTIVITY_TTL:
        return hit[1]
    best = 0.0
    try:
        out = mirror_git_run._git(tree, "status", "--porcelain=v1", "-z").stdout.decode("utf-8", "replace")
        rows, skip, n = out.split("\0"), False, 0
        for row in rows:
            if skip or len(row) < 4:
                skip = False
                continue
            skip = row[0] in "RC"  # 改名/复制后面跟一条原路径，不是文件
            n += 1
            if n > STAT_CAP:
                break
            best = max(best, _mtime(os.path.join(tree, row[3:])))
        head = mirror_git_run._git(tree, "log", "-1", "--format=%ct").stdout.decode().strip()
        best = max(best, float(head) if head else 0.0)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    lru.put(_ACT, tree, (now, best), _LOCK)
    return best


def latest(scope, strong, weak, roots):
    """多候选里最近一次写入的那棵：执行者写入时间（scope["ts"]）与本会话自己写的文件 mtime 取大；
    谁都没有写入证据就按树的最近活动（activity）挑；都没有信息返回 ""。"""
    ts, newest = scope.get("ts") or {}, profile(strong, weak, roots)["newest"]
    cands = (scope.get("candidates") or [])[:CAND_CAP]
    best, best_ts = "", 0.0
    for c in cands:
        t = max(ts.get(c, 0.0), _mtime(newest[c], 0.0) if c in newest else 0.0)
        if t > best_ts:
            best, best_ts = c, t
    for c in [] if best else cands:
        t = activity(c)
        if t > best_ts:
            best, best_ts = c, t
    return best


def write_ts(tree, strong, roots, fallback=0.0):
    """这棵树里最近一次写入的文件的 mtime；文件已不在就用 fallback（调用方给执行者 transcript 的 mtime）。"""
    newest = profile(strong, (), roots)["newest"]
    return _mtime(newest[tree], fallback) if tree in newest else fallback


def merged(main, tree):
    """分支自己的提交都已等价进 main（git cherry 全是 `-`）才算；没有自己提交的新分支不算。
    结果缓存 MERGED_TTL 秒，出错按「没合」。"""
    branch, base = tree.get("branch") or "", main.get("branch") or ""
    if not branch or not base or tree.get("main"):
        return False
    key, now = (main["path"], tree["path"], branch), time.monotonic()
    with _LOCK:
        hit = lru.touch(_MERGED, key)
    if hit and now - hit[0] < MERGED_TTL:
        return hit[1]
    try:
        r = mirror_git_run._git(main["path"], "cherry", base, branch)
        lines = [ln for ln in r.stdout.decode("utf-8", "replace").splitlines() if ln.strip()]
        ok = r.returncode == 0 and bool(lines) and not any(ln.startswith("+") for ln in lines)
    except (OSError, subprocess.SubprocessError):
        ok = False
    lru.put(_MERGED, key, (now, ok), _LOCK)
    return ok


def prune(scope, index):
    """候选里去掉：目录不在、prunable、分支已全进 main 的树；剩 1 棵就认它，0 棵就是没证据。"""
    cands, path = scope.get("candidates") or [], scope.get("path")
    main = next((o for o in index.values() if o.get("main")), None)

    def alive(p):
        o = index.get(p)
        return o is None or (not o.get("prunable") and os.path.isdir(p) and not (main and merged(main, o)))
    keep = [c for c in cands if alive(c)]
    if len(keep) == len(cands) and not (path and not alive(path)):
        return scope
    if scope.get("reason") == "indexing":
        return {**scope, "candidates": keep}
    if not keep:
        return {"status": "unidentified", "path": None, "reason": "no-evidence", "candidates": []}
    if len(keep) == 1:
        return {"status": "recognized", "path": keep[0], "reason": "", "candidates": keep}
    return {**scope, "candidates": keep, "ts": {c: v for c, v in (scope.get("ts") or {}).items() if c in keep}}
