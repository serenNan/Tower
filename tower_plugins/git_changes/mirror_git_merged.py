"""分支合完删了之后，从主线找回本会话最近一批提交，给面板继续显示改过哪些文件。

分支名在快进、挑拣合并后都不可靠；可靠的是：变基和挑拣都保留作者时间，而那一刻本会话自己正在跑
`git commit`，标题就写在这条命令里（或它读的说明文件里）。别人的同名提交、只在命令输出里看到的、
转告别人的标题都不算。只读 Git。
"""
import json
import os
import re
import threading
import time

from tower_app.features.web.core import fail_log
import tower_plugins.git_changes.mirror_git_cache_lru as lru
import tower_plugins.git_changes.mirror_git_commit as commit
import tower_plugins.git_changes.mirror_git_touch as touch
import tower_plugins.git_changes.mirror_git_trail as trail
from tower_plugins.git_changes.mirror_git_run import GitError, _out

LOOKBACK, SLACK = 900, 5        # 提交命令最多跑这么久、说明最多提前这么久写好；时钟与落盘的误差
LATE = 30                       # 命令转到后台后，提交最多晚这么久
BATCH = 1800                    # 没有分支记录时，落到主线相隔不超过这么久的算同一批
MAX_COMMITS, LOG_CAP = 60, 800   # 主线上最多往回核对这么多条
_CACHE, _LOCK = {}, threading.Lock()


def forget():
    """只给测试用：清空缓存。"""
    with _LOCK:
        _CACHE.clear()


def find(path, runs, repo, head=""):
    """本会话最近一批进了主线的提交 -> {branch, at, tip, base, commits, shas, files, add, del} | None。

    branch 为空表示没有分支记录（直接在主树提交）。主线没前进就直接用上次结论；前进了只核对新提交。"""
    key = (os.fspath(path), repo)
    try:
        head = head or _out(repo, "rev-parse", "HEAD").strip()
        with _LOCK:
            hit = lru.touch(_CACHE, key)
        if hit and hit["head"] == head:
            return hit["found"]
        seen = dict(hit["seen"]) if hit else {}
        name, landed, shas = _batch(path, runs or [], repo, seen)
        found = hit["found"] if hit else None
        if not shas or not found or found["shas"] != shas:
            found = _summary(repo, name, landed, shas) if shas else None
        lru.put(_CACHE, key, {"head": head, "found": found, "seen": seen}, _LOCK)
        return found
    except (GitError, OSError, ValueError):
        fail_log.note()
        return None


def _batch(path, runs, repo, seen):
    """-> (分支名, 落到主线的时间, [提交，旧到新])：最近一条自己的提交，加上和它同一分支 / 同一批的。"""
    with trail.Log(path) as log:
        begun = log.after(0)
        if not begun:
            return "", 0, []
        spans = [(log.before(r["start"]) or begun, (log.after(r["end"]) if r["closed"] else 0) or time.time(), r["branch"])
                 for r in runs]
        rows, name, landed, shas = _main_commits(repo, begun), None, 0, []
        for sha, at, ct, subject in rows:
            inside = next((n for a, b, n in reversed(spans) if a - 1 <= at <= b + 1), "")
            if name is not None and (inside != name[0] or (not inside and landed - ct > BATCH)):
                if not name[0]:
                    break                              # 没有分支记录：断开了就是上一批
                continue
            if sha not in seen:
                seen[sha] = _wrote(log, at, subject, repo) if at >= begun - 1 else None
            if seen[sha] is None:
                continue
            if name is None:
                name, landed = (inside, inside or seen[sha]), ct
            elif not inside:
                landed = min(landed, ct)
            shas.append(sha)
    if not shas:
        return "", 0, []
    return name[1], next(ct for sha, _, ct, _ in rows if sha == shas[0]), shas[:MAX_COMMITS][::-1]


def _summary(repo, name, landed, shas):
    base = _contiguous(repo, shas)
    files = _files(repo, [(shas[-1], base)] if base else [(s, None) for s in shas])
    return {"branch": name, "at": _merged_at(repo, shas[-1]) or landed, "tip": shas[-1], "base": base or "",
            "commits": len(shas), "shas": shas, "files": files,
            "add": sum(f["add"] for f in files), "del": sum(f["del"] for f in files)}


def _main_commits(repo, since):
    raw = _out(repo, "log", "HEAD", "--no-merges", f"--since={int(since) - 60}", f"-n{LOG_CAP}",
               "--format=%H%x1f%at%x1f%ct%x1f%s")
    rows = (line.split("\x1f", 3) for line in raw.splitlines() if line.count("\x1f") >= 3)
    return [(sha, int(at), int(ct), subject) for sha, at, ct, subject in rows]


def _wrote(log, at, subject, repo):
    """作者时间那一刻，本会话正在跑提交这个标题的命令 -> 当时所在的工作树名（主树给空串）；没有给 None。"""
    if not subject:
        return None
    piece = max(re.split(r"[\"'`$\\]", subject), key=len)   # 引号、$ 在命令里会带转义，先按最长的一截普通字找
    needles = {json.dumps(piece, ensure_ascii=flag)[1:-1].encode() for flag in (True, False)}
    start, end = log.seek(at - LOOKBACK), log.seek(at + SLACK, end=True)
    prepared, out = False, None
    for name, args, text, place in _calls(log, start, end, at, needles):
        if touch.commits(text) and touch.written(text, subject):
            out = place(out)
        elif text or touch.is_edit(name):
            prepared = prepared or touch.written(text or str(args.get("content") or args.get("new_string") or ""), subject)
    if out is None and prepared:                       # 说明先写进了文件：再找那一刻读文件提交的命令
        for _, _, text, place in _calls(log, start, end, at, {b"commit"}):
            if touch.commits(text) and touch.FROM_FILE.search(text):
                out = place(out)
    return out if out is None else _tree_name(out, repo)


def _calls(log, start, end, at, needles):
    """这段时间里字面含 needles 的工具调用 -> (名字, 参数, 命令文本, 取目录)；取目录：这条命令没盖住 at 就原样交回旧值。"""
    for stop, line in log.lines(start, end):
        if not any(n in line for n in needles):
            continue
        hit = trail.STAMP.search(line)
        began = trail.epoch(hit.group(1).decode()) if hit else 0.0
        if not at - LOOKBACK <= began <= at + SLACK:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        for cid, name, args, command, workdir in trail.calls(row) if isinstance(row, dict) else ():
            def place(old, cid=cid, command=command, workdir=workdir, stop=stop, began=began):
                ended = log.result(cid, stop)[1] or began       # 一直没结果的，只认刚起跑那一会儿
                return trail.places(command, workdir) or old or [] if at <= ended + LATE else old
            yield name, args, touch.shell(name, args, command), place


def _tree_name(places, repo):
    """命令所在目录里最后一个不属于主树的 -> 工作树名。"""
    for place in reversed(places):
        _, inner, rest = place.partition("/.claude/worktrees/")
        if inner:
            return rest.split("/")[0]
        if place != repo and not place.startswith(repo + "/"):
            return os.path.basename(place)
    return ""


def _contiguous(repo, shas):
    """这些提交在主线上是连着的 -> 第一条的父提交；中间夹了别人的就给空。"""
    try:
        base = _out(repo, "rev-parse", "--verify", "--quiet", shas[0] + "^").strip()
        count = _out(repo, "rev-list", "--count", f"{base}..{shas[-1]}").strip()
    except GitError:
        return ""
    return base if count == str(len(shas)) else ""


def _merged_at(repo, tip):
    """合进主线的时刻取主线自己的移动记录；没有记录回 0（调用方用提交时间）。"""
    try:
        raw = _out(repo, "log", "-g", "-n400", "--date=unix", "--format=%H %gd", "HEAD")
    except GitError:
        return 0
    stamps = [line.partition("@{")[2].rstrip("}") for line in raw.splitlines() if line.startswith(tip)]
    return int(stamps[-1]) if stamps and stamps[-1].isdigit() else 0


def _files(repo, pairs):
    """[(提交, 基线|None)] -> 合并后的文件清单；同一文件多次改动行数相加，新增的仍算新增。"""
    out = {}
    for sha, base in pairs:
        parents = [base] if base else commit._parents(repo, sha)
        names, _ = commit._name_status(commit._tree(repo, "--name-status", sha, parents)[0])
        stats = {p: (a, d) for p, a, d in commit._numstat(commit._tree(repo, "--numstat", sha, parents)[0])[0]}
        for f in names:
            a, d = stats.get(f["path"], ("0", "0"))
            old = out.pop(f["path"], None) or out.pop(f["old_path"], None) or {}
            out[f["path"]] = {**f, "status": "A" if old.get("status") == "A" and f["status"] != "D" else f["status"],
                              "binary": a == "-", "add": old.get("add", 0) + commit._int(a if a != "-" else 0),
                              "del": old.get("del", 0) + commit._int(d if d != "-" else 0)}
    return sorted(out.values(), key=lambda f: f["path"])


def patch(repo, found, rel):
    """已合并分支里一个文件的差异；分几次提交改的就按先后接起来，并说明。"""
    if not found or rel not in {f["path"] for f in found["files"]}:
        return {"file": rel, "add": 0, "del": 0, "hunks": [], "error": "这个分支没有改过这个文件", "status": 404}
    if found["base"]:
        return commit.commit_file_patch(repo, found["tip"], rel, base=found["base"])
    parts = [p for p in (commit.commit_file_patch(repo, sha, rel) for sha in found["shas"]) if p["status"] != 404]
    bad = next((p for p in parts if p["status"] != 200), None)
    if bad or len(parts) < 2:
        return bad or (parts[0] if parts else {"file": rel, "hunks": [], "error": "读不到这个文件的改动", "status": 404})
    return {**parts[-1], "hunks": [h for p in parts for h in p["hunks"]],
            "add": sum(p["add"] for p in parts), "del": sum(p["del"] for p in parts),
            "trunc": any(p.get("trunc") for p in parts), "note": f"这个文件分 {len(parts)} 次提交改的，按先后排列。"}
