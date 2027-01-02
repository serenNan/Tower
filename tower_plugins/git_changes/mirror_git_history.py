"""mirror_git_history.py — 会话 worktree 的只读提交历史（列表 + 本地 ref 标签 + upstream）。
只读本地 refs、不 fetch；只走当前 HEAD 可达（--topo-order），不混别分支；
分页用 head(快照)+offset，不用 before=<sha>，merge 不漏侧枝。
读走 mirror_git_run 的有界读取（2s 总 deadline、stdout 上限、stderr 限长）。"""
import os
import re
import subprocess

from tower_plugins.git_changes.mirror_git_run import GitError, _bounded_diff, _out, _probe, _root

LOG_CAP = 512 * 1024
MAX_LIMIT, DEFAULT_LIMIT = 200, 40
NUL = "\x00"
FMT = "%x01%H%x00%h%x00%P%x00%an%x00%aE%x00%cI%x00%s%x00%D"
OID_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")


def _dec(data):
    return data.decode("utf-8", "surrogateescape")


def _clamp(v, lo, hi, dflt):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return dflt
    return max(lo, min(hi, n))


def clamp_limit(v):
    return _clamp(v, 1, MAX_LIMIT, DEFAULT_LIMIT)


def clamp_offset(v):
    return _clamp(v, 0, 10 ** 6, 0)


def _opt(*args):
    """显式可选探测：rc1 且无输出 = 没有（空仓库/无 upstream），其余失败照常抛。"""
    return _probe(*args)


def _branch(cwd):
    return _opt(cwd, "symbolic-ref", "--quiet", "--short", "HEAD").strip()


def _upstream(cwd):
    """-> {name,ahead,behind} | None；只读本地 refs，不 fetch；方向按 HEAD...<u>。"""
    try:
        name = _opt(cwd, "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{upstream}").strip()
        if not name:
            return None
        lr = _out(cwd, "rev-list", "--left-right", "--count", f"HEAD...{name}").split()
        return {"name": name, "ahead": int(lr[0]), "behind": int(lr[1])}
    except (GitError, ValueError, IndexError):
        return None


def _refs(cwd):
    """本地 heads / remotes / tags -> {sha: [{name,kind}]}；附注 tag 归到它指向的 commit。"""
    out = {}
    try:
        raw = _out(cwd, "for-each-ref", "--format=%(refname)%00%(objectname)%00%(*objectname)",
                   "refs/heads", "refs/remotes", "refs/tags")
    except GitError:
        return out
    for line in raw.split("\n"):
        parts = line.split(NUL)
        if len(parts) < 2 or not parts[0]:
            continue
        ref, sha = parts[0], parts[1]
        peeled = parts[2] if len(parts) > 2 else ""
        if not sha or ref.endswith("/HEAD"):
            continue
        if ref.startswith("refs/heads/"):
            kind, name = "local", ref[11:]
        elif ref.startswith("refs/remotes/"):
            kind, name = "remote", ref[13:]
        elif ref.startswith("refs/tags/"):
            kind, name = "tag", ref[10:]
        else:
            continue
        out.setdefault(peeled or sha, []).append({"name": name, "kind": kind})
    return out


def _parse_log(raw, head, refmap):
    rows = []
    for rec in raw.split("\x01"):
        rec = rec.strip("\n")
        if not rec:
            continue
        f = rec.split(NUL)
        if len(f) < 8:
            continue
        sha, short, parents, author, email, time, subject, deco = f[:8]
        rows.append({"sha": sha, "short": short, "parents": parents.split() if parents else [],
                     "author": author, "email": email, "time": time, "subject": subject,
                     "refs": _deco_refs(deco, head, refmap, sha)})
    return rows


def _deco_refs(deco, head, refmap, sha):
    refs = [dict(r) for r in refmap.get(sha, [])]
    have = {(r["name"], r["kind"]) for r in refs}
    for tok in (deco or "").split(","):
        tok = tok.strip()
        if not tok or tok == "HEAD" or tok.startswith("HEAD ->"):
            continue
        if tok.startswith("tag: "):
            pair = (tok[5:], "tag")
            if pair not in have:
                refs.append({"name": pair[0], "kind": "tag"})
                have.add(pair)
        else:
            kind = "remote" if "/" in tok else "local"
            pair = (tok, kind)
            if pair not in have:
                refs.append({"name": tok, "kind": kind})
                have.add(pair)
    if sha == head:
        refs.insert(0, {"name": "HEAD", "kind": "head"})
    return refs


def current_head(cwd):
    """非缓存的当前 HEAD；空仓库给空串（无 HEAD 是空态）；非仓库/失败给空串但不掩盖 list_log 的原因。"""
    try:
        return _opt(_root(cwd), "rev-parse", "--verify", "--quiet", "HEAD").strip()
    except GitError:
        return ""


def list_log(cwd, limit=DEFAULT_LIMIT, offset=0, head=None):
    """-> {root,worktree,branch,detached,upstream,head,commits,more,next_offset,error,trunc,conflict}。
    head 为空取真实 HEAD（首包）；非空对比当前 HEAD，不一致 -> conflict=True（路由转 409）。"""
    limit, offset = clamp_limit(limit), clamp_offset(offset)
    out = {"root": "", "worktree": "", "branch": "", "detached": False, "upstream": None,
           "head": "", "commits": [], "more": False, "next_offset": None, "error": None,
           "trunc": False, "conflict": False}
    if not cwd or not os.path.isdir(cwd):
        return {**out, "error": "目录不存在"}
    try:
        root = _root(cwd)
        cur = _opt(root, "rev-parse", "--verify", "--quiet", "HEAD").strip()
    except GitError as e:
        return {**out, "error": e.error}
    worktree = os.path.basename(root)
    if not cur:  # 空仓库：无提交是空态，不是错误（branch 仍给，便于前端标题）
        try:
            branch = _branch(root)
        except GitError as e:
            return {**out, "root": root, "worktree": worktree, "error": e.error}
        return {**out, "root": root, "worktree": worktree, "branch": branch}
    if head and head != cur:
        return {**out, "root": root, "worktree": worktree, "head": cur, "conflict": True}
    try:
        branch = _branch(root)
        upstream = _upstream(root)
        refmap = _refs(root)
        data, trunc = _bounded_diff(root, ["-c", "log.showSignature=false", "log", "--topo-order",
                                           f"--skip={offset}", f"-n{limit + 1}", f"--format={FMT}", cur], LOG_CAP)
    except subprocess.TimeoutExpired:
        return {**out, "root": root, "worktree": worktree, "error": "Git 超时"}
    except GitError as e:
        return {**out, "root": root, "worktree": worktree, "error": e.error, "trunc": True}
    except OSError:
        return {**out, "root": root, "worktree": worktree, "error": "Git 命令失败"}
    rows = _parse_log(_dec(data), cur, refmap)
    more = len(rows) > limit
    rows = rows[:limit]
    return {**out, "root": root, "worktree": worktree, "branch": branch,
            "detached": not branch, "upstream": upstream, "head": cur, "commits": rows,
            "more": more, "next_offset": (offset + len(rows)) if more else None, "trunc": trunc}
