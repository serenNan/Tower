"""mirror_git_changes.py — 会话 worktree 的 Git 改动（VS Code 源代码管理口径）：已暂存 / 未暂存 / 未跟踪。
列表走 porcelain -z（轻量），单文件 patch 才真跑 git diff；全程 argv、路径字面、2 秒超时、只读。
派生的 hunk 交给 mirror_diff.build，复用遮码、敏感文件隐藏与行数截断。"""
import hashlib
import os
import re
import stat
import subprocess
import time
from pathlib import Path

import tower_app.features.web.chat.mirror_diff as mirror_diff
from tower_plugins.git_changes.mirror_git_state import read_status

from tower_plugins.git_changes.mirror_git_run import (DIFF_CAP, ERR_CAP, ENV, GitError, NUL, TIMEOUT,  # noqa: F401（常量转出）
                            UNTRACKED_CAP, _bounded_diff, _git, _out, _reason, _root)

def _worktree(root, git_dir):
    """按 root 精确匹配 worktree list；只有匹配不到的才按主树标记 false。"""
    try:
        raw = _out(root, "worktree", "list", "--porcelain", "-z")
    except (OSError, subprocess.SubprocessError):
        return False, False
    first, hit = True, None
    for block in raw.split(NUL + NUL):
        path = admin = ""
        for line in block.split(NUL):
            if line.startswith("worktree "):
                path = line[9:]
            elif line.startswith("gitdir "):
                admin = line[7:]
        is_main = first
        first = False
        if path and os.path.realpath(path) == os.path.realpath(root):
            hit = (is_main, admin)
            break
    return hit if hit else (False, False)


def _split(status):
    """porcelain v1 -z -> [(xy, path)]；rename/copy 吞下紧随的来源路径。"""
    items, parts = [], iter(status.split(NUL))
    for entry in parts:
        if len(entry) < 4:
            continue
        xy, path = entry[:2], entry[3:]
        if "R" in xy or "C" in xy:
            next(parts, "")  # -z 里来源路径紧随其后，只保留目的路径
        items.append((xy, path))
    return items


def _stat_sig(path):
    try:
        st = os.lstat(path)
    except OSError:
        return "0"
    return f"{st.st_size}:{st.st_mtime_ns}:{st.st_mode}"


def _index(root):
    try:
        return os.path.join(root, _out(root, "rev-parse", "--git-path", "index").strip())
    except (GitError, OSError):
        return os.path.join(root, ".git", "index")


def _sig(root, paths, identity):
    """身份与条目同源的签名；attached↔detached 即便同一 SHA 也会变。"""
    h = hashlib.sha1()
    h.update(str((identity["branch"], identity["head"], identity["detached"])).encode())
    for p in sorted(paths):
        h.update(f"|{p}|{_stat_sig(os.path.join(root, p))}".encode("utf-8", "surrogateescape"))
    h.update(f"|idx|{_stat_sig(_index(root))}".encode("utf-8", "surrogateescape"))
    return h.hexdigest()[:16]


def _entry(root, xy, path):
    full = os.path.join(root, path)
    return {"path": path, "status": "?", "isNew": xy == "??"}


def list_changes(cwd):
    """-> {root, branch, head, detached, is_main_worktree, staged, unstaged, untracked, sig, error}；
    身份与分组同源，空仓库也不伪装 clean。"""
    out = dict(root="", branch="", head=None, detached=False, is_main_worktree=False,
               staged=[], unstaged=[], untracked=[], sig="", error=None)
    if not cwd or not os.path.isdir(cwd):
        return {**out, "error": "目录不存在"}
    try:
        root = _root(cwd)
    except GitError as e:
        return {**out, "error": e.error, "incomplete": e.incomplete}
    if not os.path.isdir(root):
        return {**out, "error": "目录不存在"}
    try:
        return _listed(root, out)
    except GitError as e:
        # 命令失败/权限不足：不伪装 clean，也不回落主树。
        return {**out, "root": root, "error": e.error, "incomplete": True}


def _warned(root):
    """status 之外的补充：worktree 元数据失败时记为不完整原因（身份已由 status 同源给出，不再单跑 branch）。"""
    for args in (("worktree", "list", "--porcelain", "-z"),):
        try:
            _out(root, *args)
        except GitError as e:
            return e.error
    return ""


def _listed(root, out):
    try:
        identity, status = read_status(lambda *args: _out(root, *args))
    except GitError as e:
        if not e.incomplete:
            raise
        # 身份与分组取自同一次 status，扫描不完整时三组置空并显式报原因，不猜 branch/HEAD。
        return {**out, "root": root, "branch": "", "staged": [], "unstaged": [], "untracked": [],
                "sig": "", "error": e.error, "incomplete": True}
    warn = _warned(root)
    is_main, _ = _worktree(root, "")
    staged, unstaged, untracked = [], [], []
    for xy, path in _split(status):
        e = _entry(root, xy, path)
        if xy == "??":
            untracked.append(e)
            continue
        if xy[0] not in " ?":
            staged.append({**e, "status": xy[0]})
        if xy[1] != " ":
            unstaged.append({**e, "status": xy[1]})
    for group in (staged, unstaged, untracked):
        for i, e in enumerate(group):
            e["n"] = i
    paths = [e["path"] for e in staged + unstaged + untracked]
    return {**out, "root": root, **identity, "is_main_worktree": is_main, "taken_at": int(time.time() * 1000),
            "staged": staged, "unstaged": unstaged, "untracked": untracked,
            "sig": _sig(root, paths, identity), "error": warn or None, "incomplete": bool(warn)}



def _hunks(patch):
    """统一 diff 文本 -> [{os,ns,lines:[[sym,text]]}]；只收 @@ 内整行，边界外不解析。"""
    out, cur = [], None
    for line in patch.split("\n"):
        if line.startswith("@@"):
            head = line.split("@@")[1].strip().split()
            os_, ns_ = 0, 0
            for tok in head:
                if tok.startswith("-"):
                    os_ = int(tok[1:].split(",")[0] or 0)
                elif tok.startswith("+"):
                    ns_ = int(tok[1:].split(",")[0] or 0)
            cur = {"os": os_, "ns": ns_, "lines": []}
            out.append(cur)
        elif cur is not None and line[:1] in ("+", "-", " "):
            cur["lines"].append([line[0], line[1:]])
            continue
    return [h for h in out if h["lines"]]


def _safe_rel(root, path):
    """仓库内字面相对路径；越界或绝对路径返回 None。"""
    if not path or os.path.isabs(path) or "\0" in path:
        return None
    rel = os.path.normpath(path).replace(os.sep, "/")
    if rel in (".", "..") or rel.startswith("../"):
        return None
    return rel


def _lexical(root, rel):
    """字面路径本身必须在仓库内；symlink 是否越界在读取处按需判断，不在这里否掉。"""
    real_root = os.path.realpath(root)
    real = os.path.realpath(os.path.join(root, rel))
    return real == real_root or real.startswith(real_root + os.sep)


def _inside(root, rel):
    full = os.path.join(root, rel)
    real_root = os.path.realpath(root)
    if os.path.islink(full):
        try:
            real = os.path.realpath(os.readlink(full))
        except OSError:
            return False
        real = os.path.realpath(os.path.join(os.path.dirname(full), os.readlink(full)))
    else:
        real = os.path.realpath(full)
    return real == real_root or real.startswith(real_root + os.sep)


def _binary(root, rel):
    try:
        with open(os.path.join(root, rel), "rb") as f:
            return b"\0" in f.read(8192)
    except OSError:
        return False


def _untracked(root, rel):
    full = os.path.join(root, rel)
    info = {"file": rel, "add": 0, "del": 0, "isNew": True, "hunks": []}
    if os.path.islink(full):
        return {**info, "binary": True, "note": f"符号链接 -> {os.readlink(full)}"}
    st = os.lstat(full)
    if st.st_size > UNTRACKED_CAP:
        return {**info, "too_large": True}
    if not _inside(root, rel):
        return {**info, "binary": True, "note": "符号链接指向仓库外，未读取内容"}
    data = Path(full).read_bytes()
    if b"\0" in data[:8192]:
        return {**info, "binary": True}
    text = data.decode("utf-8", "replace")
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    d = mirror_diff.build(rel, [{"os": 0, "ns": 1, "lines": [["+", l] for l in lines]}], new=True, raw=True)
    return {**d, "isNew": True}


def file_patch(cwd, group, path, sig=None, listed=None, refresh=None):
    """单文件真实 patch；sig 不符返回 status 409，绝不拿别的文件顶上。

    listed 是调用方手里（可能来自快照缓存）的列表，命中就不再整套重跑 status；
    sig 对不上且给了 refresh 时刷新一次快照再校验，仍不符才 409（不循环）。
    """
    listed = listed if listed is not None and listed.get("root") else None
    if listed is None:
        listed = list_changes(cwd)
    if listed["error"] and not listed.get("root"):
        return {**listed, "status": 404}
    if sig and sig != listed["sig"]:
        fresh = refresh(cwd, list_changes)[0] if refresh else None
        if fresh and fresh.get("sig") == sig:
            listed = fresh
        elif fresh:
            listed = fresh
        if sig != listed["sig"]:
            return {"file": path, "status": 409, "error": "改动已变化，请刷新列表"}
    root = listed["root"]
    rel = _safe_rel(root, path)
    if rel is None:
        return {"file": path, "status": 404, "error": "路径不在仓库内"}
    if group == "untracked":
        if rel not in [e["path"] for e in listed["untracked"]]:
            return {"file": path, "status": 409, "error": "文件已不在此分组"}
        try:
            return _untracked(root, rel)
        except OSError:
            return {"file": path, "status": 404, "error": "文件不可读"}
    if group not in ("staged", "unstaged"):
        return {"file": path, "status": 400, "error": "未知分组"}
    args = ["diff", "--no-ext-diff", "--no-textconv", "-M"]
    if group == "staged":
        args.append("--cached")
    try:
        data, trunc = _bounded_diff(root, [*args, "--", rel], DIFF_CAP)
    except subprocess.TimeoutExpired:
        return {**listed, "status": 504, "error": "Git 超时"}
    except GitError as e:
        return {**listed, "status": 500, "error": e.error}
    except OSError:
        return {**listed, "status": 500, "error": "Git 命令失败"}
    raw = data.decode("utf-8", "replace")
    if re.search(r"^(Binary files .* differ|GIT binary patch)\r?$", raw, re.M):
        return {"file": rel, "add": 0, "del": 0, "binary": True, "hunks": []}
    d = mirror_diff.build(rel, _hunks(raw), raw=True)
    if trunc and not d.get("trunc"):
        d["trunc"] = True
    d["binary"] = _binary(root, rel)
    return d
