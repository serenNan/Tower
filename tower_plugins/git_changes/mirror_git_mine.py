"""共用主树里，哪些未提交文件是本会话改的。只认证据，认不出就不算在它名下。

① 文件最后修改的那一刻，本会话正在跑一条写到这个文件、又不是只看不改的命令，或正在用编辑工具改它；
② 本会话用编辑工具写过它，并且晚于这个文件上次提交——没提交过的新文件不看这一条的时间。
失败的、还没出结果的调用都不算；没出结果的记住位置，下次从那里接着看。
会话记录按字节增量读；同一文件没再变就直接用上次的结论。
"""
import json
import os
import threading
import time

from tower_app.features.web.core import fail_log
import tower_plugins.git_changes.mirror_git_cache_lru as lru
import tower_plugins.git_changes.mirror_git_touch as touch
import tower_plugins.git_changes.mirror_git_trail as trail
import tower_plugins.git_changes.mirror_git_worktree as worktree
from tower_plugins.git_changes.mirror_git_run import GitError, _out

MAX_FILES, SLACK = 60, 2
LONGEST = 3600                  # 单条命令最多跑这么久；更早开始的不再回看，也不再等它的结果
CALL = (b'"tool_use"', b'"toolCall"', b'"function_call"', b'"custom_tool_call"')
_CACHE, _LOCK = {}, threading.Lock()


def forget():
    """只给测试用：清空缓存。"""
    with _LOCK:
        _CACHE.clear()


def of(path, root, rows, strong=()):
    """rows: 未提交条目 [{path,isNew}] -> 能证明是本会话改的相对路径（按 rows 顺序）。"""
    files = {}
    for row in rows:
        if not os.path.basename(row["path"]):          # 整个目录（嵌套仓库）：没有文件名可找，不猜
            continue
        full = os.path.join(root, row["path"])
        try:
            files[full] = {"rel": row["path"], "new": bool(row.get("isNew")), "mtime": os.lstat(full).st_mtime}
        except OSError:
            continue                                   # 已删除：没有修改时刻可对，不猜
    keep = sorted(files, key=lambda f: -files[f]["mtime"])[:MAX_FILES]
    try:
        hits = _scan(os.fspath(path), root, {f: files[f] for f in keep})
    except (OSError, ValueError, TypeError):
        fail_log.note()
        hits = {}
    side = {p for p, _ in strong}                      # 子代理写的文件在它自己的记录里，这里补上
    asked = {files[f]["rel"]: hits[f]["edited"] for f in keep
             if f in hits and hits[f]["edited"] and not hits[f]["during"] and not files[f]["new"]}
    done = _committed_since(root, asked)
    mine = {files[f]["rel"] for f in keep if _is_mine(files[f], hits.get(f) or {}, done) or (f in side and files[f]["new"])}
    return [r["path"] for r in rows if r["path"] in mine]


def _is_mine(info, hit, done):
    return bool(hit.get("during") or (hit.get("edited") and (info["new"] or info["rel"] not in done)))


def _committed_since(root, asked):
    """{相对路径: 本会话最后一次编辑时间} -> 编辑之后又提交过的那些；一次 git 问完，问不出来就当都提交过。"""
    if not asked:
        return set()
    try:
        raw = _out(root, "log", f"--since={int(min(asked.values()))}", "-z", "--name-only", "--format=%x01%ct", "--", *asked)
    except GitError:
        fail_log.note()
        return set(asked)
    done, at = set(), 0
    for part in raw.split("\0"):
        part = part.lstrip("\n")
        if part.startswith("\x01"):
            at = int(part[1:].strip() or 0)
        elif part in asked and at >= int(asked[part]):
            done.add(part)
    return done


def _scan(path, root, files):
    """一次顺读新增字节，同时找所有文件名；-> {文件: {during, edited, open}}，open 是最早一条没出结果的调用的位置。"""
    size, found, todo = os.path.getsize(path), {}, {}
    for full, info in files.items():
        with _LOCK:
            old = lru.touch(_CACHE, (path, full))
        if old and old["mtime"] == info["mtime"] and old["pos"] <= size:
            found[full] = {"during": old["during"], "edited": old["edited"], "open": None}
            start = old["pos"]
        else:
            found[full], start = {"during": False, "edited": 0.0, "open": None}, 0
        if start < size:
            todo[full] = (start, json.dumps(os.path.basename(full), ensure_ascii=False)[1:-1].encode())
    end = min((s for s, _ in todo.values()), default=size)
    if todo:
        with open(path, "rb") as fh, trail.Log(path) as log:
            for start, buf in trail._blocks(fh, end):
                for full, (since, name) in todo.items():
                    _block(log, start, buf, since, name, full, files[full], found[full])
                end = start + len(buf)
    for full in todo:
        stop = end if found[full]["open"] is None else found[full]["open"]
        lru.put(_CACHE, (path, full), {**found[full], "mtime": files[full]["mtime"], "pos": stop}, _LOCK)
    return found


def _block(log, start, buf, since, name, full, info, out):
    at = buf.find(name, max(0, since - start))
    while at >= 0:
        a, b = buf.rfind(b"\n", 0, at) + 1, buf.find(b"\n", at)
        line = buf[a:b]
        if any(k in line for k in CALL):
            _line(log, start + a, line, full, info, out)
        at = buf.find(name, b)


def _line(log, start, line, full, info, out):
    hit = trail.STAMP.search(line)
    began = trail.epoch(hit.group(1).decode()) if hit else 0.0
    near = began - SLACK <= info["mtime"] <= began + LONGEST
    exact = json.dumps(full, ensure_ascii=False)[1:-1].encode() in line
    if not began or not (near or exact):
        return
    row = json.loads(line)
    if not isinstance(row, dict) or row.get("isSidechain"):
        return
    for cid, name, args, command, _ in trail.calls(row):
        text, edit = touch.shell(name, args, command), touch.is_edit(name)
        if not edit and (not text or not touch.aims(text, full)):
            continue
        result, ended = log.result(cid, start + len(line))
        if not ended:
            if out["open"] is None and time.time() - began < LONGEST:
                out["open"] = start
            continue
        wrote = exact and any(p == full for p, _ in worktree.paths([line, result])[0])
        if wrote:
            out["edited"] = max(out["edited"], began)
        if near and info["mtime"] <= ended + SLACK and (wrote if edit else not touch.only_reads(text)):
            out["during"] = True
