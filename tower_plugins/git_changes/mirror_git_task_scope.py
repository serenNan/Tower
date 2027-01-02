"""任务↔工作树归属：把可信记录里的事件裁成（recognized / ambiguous / unidentified）。

证据来自已核直接执行者的最新非主树 cwd，以及成功的限定 `git worktree add` 工具调用；
候选还必须同时过：当前 `git worktree list` 里仍在、同一 repo、branch 相符。
去重后**单一候选才自动采用**；多候选全列出来不挑；0 候选就是未识别。
不读 tasks.json（账本没有 worktree/branch 字段），也不写任何持久化。
"""
import os
import threading
import time

from tower_plugins.git_changes import mirror_git

import tower_plugins.git_changes.mirror_git_cache_lru as lru
import tower_plugins.git_changes.mirror_git_recent as recent
import tower_plugins.git_changes.mirror_git_worktree as worktree
import tower_plugins.git_changes.mirror_git_task_scope_index as index
import tower_plugins.git_changes.mirror_git_task_scope_peers as peers_of

peers = peers_of.peers


def _tree(info, path):
    real = os.path.realpath(path) if isinstance(path, str) and path else ""
    for tree in (info or {}).get("trees") or []:
        if tree.get("path") == real:
            return tree
    return None


def _repo(info):
    return (info or {}).get("repo") or ""


def verify(event, info):
    """单条事件能否当归属：树仍在 + 同 repo + 分支相符；不合格返回 None。"""
    path = event.get("worktree")
    if not isinstance(path, str) or not path:
        return None
    tree = _tree(info, path)
    if not tree:
        return None
    repo, stated = _repo(info), event.get("repo")
    if stated and repo and os.path.realpath(stated) != os.path.realpath(repo):
        return None
    branch = event.get("branch") or ""
    if branch and tree.get("branch") != branch:
        return None
    return {"path": tree["path"], "branch": tree.get("branch", ""), "main": bool(tree.get("main"))}


def decide(events, info):
    """去重后按数量裁决：1 个采用，>1 候选，0 未识别。永不挑"最好"那棵。"""
    seen, order, ts = {}, [], {}
    for event in events or []:
        hit = verify(event, info)
        if not hit:
            continue
        ts[hit["path"]] = max(ts.get(hit["path"], 0.0), event.get("ts") or 0.0)
        if hit["path"] in seen:
            continue
        seen[hit["path"]] = hit
        order.append(hit["path"])
    if not order:
        return {"status": "unidentified", "path": None, "reason": "no-evidence", "candidates": []}
    if len(order) == 1:
        hit = seen[order[0]]
        return {"status": "recognized", "path": hit["path"], "reason": "",
                "branch": hit["branch"], "main": hit["main"], "candidates": order}
    out = {"status": "ambiguous", "path": None, "reason": "", "candidates": order}
    return {**out, "ts": ts} if any(ts.values()) else out  # ts：每棵候选最近一次写入的时间，解析器据此挑默认看哪棵


_WRITTEN, _LOCK, TTL = {}, threading.Lock(), 10


def _written(path, roots):
    return _written_entry(path, roots)[0]


def _written_entry(path, roots):
    """执行者最近一次写入所属的非主树及那次写入的时间 -> (树, ts)；没有返回 (None, 0)。

    活跃执行者的 transcript 几乎每次请求都在变，整份解析不能跟着每次请求算：结果按 TTL 秒缓存
    （与 mirror_git.info 的 TTL 同量级），树列表变了才重算。"""
    key, now = tuple(r for r, _, _ in roots), time.monotonic()
    with _LOCK:
        hit = lru.touch(_WRITTEN, path)
    if hit and hit[1] == key and now - hit[0] < TTL:
        return hit[2], hit[3]
    _, strong, _ = mirror_git.evidence(path)
    tree, _ = worktree._tally(strong, roots)
    main = next((r for r, _, is_main in roots if is_main), None)
    tree = tree if tree and tree != main else None
    ts = recent.write_ts(tree, strong, roots, recent._mtime(path)) if tree else 0.0
    lru.put(_WRITTEN, path, (now, key, tree, ts), _LOCK)
    return tree, ts


def task_scope(pane, info=None, panes=None):
    """解析器用的任务归属层 -> {status, path, reason, candidates}。

    还有可信 peer 在索引就先不认：已拿到的候选原样带上，等收齐再裁决（多候选不猜）。
    """
    if os.environ.get("TOWER_GIT_TASK_SCOPE") in ("0", "false"):
        return {"status": "unidentified", "path": None, "reason": "disabled", "candidates": []}
    info = info if info is not None else {}
    roots = worktree._roots(info)
    events, pending = [], False
    own_sid = pane.get("sid") or (pane.get("agent_session") or {}).get("value")
    for _, sid, path in peers(pane, panes):
        if not path:
            continue
        if sid != own_sid:
            tree = worktree.owner(mirror_git._cwd(path), roots)
            hit_tree = _tree(info, tree)
            if hit_tree and not hit_tree.get("main"):
                events.append({"worktree": tree})
            written, ts = _written_entry(path, roots)  # 执行者 cwd 在主树、却往某棵树里写：同样算本线的树
            if written:
                events.append({"worktree": written, "ts": ts})
        hit = index.cached(path)
        if hit is None:
            pending = True      # 冷索引正在后台建：本轮不裁决，下一轮收齐再说
            continue
        events.extend(hit)
    out = decide(events, info)
    if pending:
        return {"status": "unidentified", "path": None, "reason": "indexing",
                "candidates": out["candidates"]}
    return out
