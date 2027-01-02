"""把「会话自己的痕迹」接到面板上：主树会话该看哪棵树，以及共用主树里哪些是它的、它上次合并了什么。"""
import os

from tower_app.features.web.core import fail_log
import tower_plugins.git_changes.mirror_git_merged as merged
import tower_plugins.git_changes.mirror_git_mine as mine
import tower_plugins.git_changes.mirror_git_recent as recent
import tower_plugins.git_changes.mirror_git_trail as trail
import tower_plugins.git_changes.mirror_git_worktree as worktree

ENOUGH = 3                  # 少于这么多条命令只算去看一眼
RECENT = 3 * 86400          # 退出这么久以前的树不再当成手上的活
AGENTS = ("claude", "codex", "pi")   # 会话记录里有逐次调用时间的，才判得了归属
GROUPS = ("staged", "unstaged", "untracked")


def panes():
    import tower_plugins.git_changes.mirror_git_task_scope_peers as peers
    return peers._panes()


def tree(path, main, strong, index, roots, homes):
    """-> (树, "cmd"|"last"|"", 已收尾的分支名)。homes() 给别的在线会话所在的树，不算我的；真有候选才去问。"""
    from tower_plugins.git_changes import mirror_git

    count, newest = {}, {}
    for where, idx in mirror_git.commands(path):
        at = worktree.owner(where, roots)
        if at and at != main:
            count[at], newest[at] = count.get(at, 0) + 1, idx
    # 往主树的 .local 写报告、讲解页不算在主树干活
    edited = max((i for p, i in strong if "/.local/" not in p and worktree.owner(p, roots) == main), default=-1)
    busy = [t for t in count if count[t] >= ENOUGH and newest[t] > edited and _alive(index.get(t))]
    taken = homes() if busy else ()
    for at in sorted(busy, key=newest.get, reverse=True):
        if at not in taken:
            return at, "cmd", ""
    run = next(iter(trail.runs(path)[-1:]), None)
    if not run:
        return "", "", ""
    at = os.path.realpath(run["path"])
    hit = index.get(at)
    if not _alive(hit) or recent.merged(index[main], hit):
        return "", "", "" if _alive(hit) and hit.get("branch") != run["branch"] else run["branch"]
    if edited >= 0 or hit.get("branch") != run["branch"] or not _lately(path, run) or at in homes():
        return "", "", ""
    return at, "last", ""


def gone(path):
    """最近进过的树已经不在了 -> 它的分支名，否则空。"""
    run = next(iter(trail.runs(path)[-1:]), None)
    return run["branch"] if run and not os.path.isdir(run["path"]) else ""


def _alive(option):
    return bool(option) and not option.get("prunable") and os.path.isdir(option["path"])


def _lately(path, run):
    if not run["closed"]:
        return True
    try:
        with trail.Log(path) as log:
            left, latest = log.before(run["end"]), log.before(len(log.m))
    except OSError:
        return False
    return latest - left < RECENT


def _source(pane):
    from tower_plugins.git_changes import mirror_git_resolve as resolve
    path = resolve.transcript_path(pane) if pane and pane.get("agent") in AGENTS else None
    return path if isinstance(path, (str, os.PathLike)) and os.path.isfile(path) else None


def block(pane, body):
    """面板用的 {split, mine, merged}；只在自动显示主树时给，其余（手选、别的树、读取失败）给 None。
    split 为假表示看过了、不需要拆：主树只有它一个会话，或者没有任何未提交文件和已合并的提交。"""
    wt = body.get("worktree") or {}
    if not wt.get("main") or wt.get("source") in ("url", "pick") or wt.get("status") != "recognized" or body.get("state") == "error":
        return None
    path = _source(pane)
    if not path:
        return None
    try:
        found = merged.find(path, trail.runs(path), body["root"], body.get("head") or "")
        rows = list({r["path"]: r for g in GROUPS for r in body.get(g) or []}.values())
        split = bool(found) or bool(rows and (body.get("shared") or {}).get("n", 1) > 1)
        if not split:
            return {"split": False, "mine": [], "merged": None}
        from tower_plugins.git_changes import mirror_git

        own = mine.of(path, body["root"], rows, mirror_git.evidence(path)[1]) if rows else []
    except (OSError, ValueError, KeyError):
        fail_log.note()
        return None
    return {"split": True, "mine": own, "merged": found and {k: v for k, v in found.items() if k != "shas"}}


def patch(pane, root, rel):
    """已合并分支里一个文件的差异。"""
    path = _source(pane)
    return merged.patch(root, merged.find(path, trail.runs(path), root) if path else None, rel)
