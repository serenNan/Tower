"""mirror_git_commit.py — 单个提交的只读详情与单文件 patch（懒取，不逐行轮询）。
详情：完整 message/body/coauthors + 相对 base 的文件增删（-M 保留 rename）。
patch：普通与父比、根提交用 diff-tree --root、merge 与第一父比；历史已删文件只读 Git blob，不碰工作区。
完整 OID + 精确仓库路径即身份（提交不可变，不要求额外 sig）；越界/注入一律拒绝。"""
import os
import re
import subprocess

import tower_app.features.web.chat.mirror_diff as mirror_diff
from tower_plugins.git_changes.mirror_git_run import DIFF_CAP, GitError, _bounded_diff, _out, _root

from tower_plugins.git_changes.mirror_git_history import OID_RE

BODY_CAP = 64 * 1024
META_CAP = 256 * 1024
COAUTH = re.compile(r"^\s*Co-[Aa]uthored-[Bb]y:\s*([^\n]+?)\s*$", re.M)


def _dec(data):
    return data if isinstance(data, str) else data.decode("utf-8", "surrogateescape")


def _safe_path(path):
    """仓库内字面相对路径；绝对、.. 越界、NUL、option 注入一律 None。"""
    if not path or "\0" in path or os.path.isabs(path) or path.startswith("-"):
        return None
    rel = os.path.normpath(path).replace(os.sep, "/")
    if rel in (".", "..") or rel.startswith("../"):
        return None
    return rel


def _verify(root, sha):
    """完整 OID 且是本仓库的 commit 对象 -> 真实 OID；否则抛 GitError。"""
    if not (isinstance(sha, str) and OID_RE.match(sha)):
        raise GitError("提交标识无效")
    try:
        real = _out(root, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}").strip()
    except GitError:
        real = ""
    if not real:
        raise GitError("不是本仓库的提交")
    return real


def _parents(root, sha):
    out = _out(root, "rev-list", "--parents", "-n1", sha).split()
    return out[1:] if out else []


def _base(parents):
    if not parents:
        return {"kind": "root", "sha": None}
    return {"kind": "first-parent" if len(parents) > 1 else "parent", "sha": parents[0]}


def _tree(root, kind, sha, parents):
    """diff-tree 的 name-status / numstat。根用 --root（对空树）；有父显式给第一父与提交两棵树，
    否则 merge 默认不输出（会得到假空）；与 patch 同一 base。-> (tokens, trunc)。"""
    if not parents:
        args = ["diff-tree", "--no-commit-id", "-r", "-M", kind, "-z", "--root", sha]
    else:
        args = ["diff-tree", "--no-commit-id", "-r", "-M", kind, "-z", parents[0], sha]
    data, trunc = _bounded_diff(root, args, META_CAP)
    toks = data.split(b"\x00") if kind == "--numstat" else _dec(data).split("\x00")
    return toks, trunc


def _name_status(tok):
    """-> (files, complete)。尾部被截断的半个 record 直接丢弃并报不完整，不越界、不伪全量。"""
    out, i = [], 0
    while i < len(tok):
        st = _dec(tok[i]).strip()
        if not st:
            i += 1
            continue
        code = st[0]
        need = 3 if code in ("R", "C") else 2
        if i + need > len(tok):
            return out, False
        if code in ("R", "C"):
            out.append({"status": code, "old_path": _dec(tok[i + 1]), "path": _dec(tok[i + 2])})
        else:
            out.append({"status": code, "old_path": None, "path": _dec(tok[i + 1])})
        i += need
    return out, True


def _numstat(tok):
    """diff-tree -z numstat -> ([(new_path, add, del)], complete)。
    普通记录是 "add\tdel\tpath"；rename/copy 是 "add\tdel\t" 紧跟 旧路径 和 新路径 两个 token。
    统计归到新路径；尾部半条记录丢弃并报不完整。"""
    out, i = [], 0
    while i < len(tok):
        raw = _dec(tok[i]).rstrip("\n")
        i += 1
        if not raw:
            continue
        parts = raw.split("\t", 2)
        if len(parts) < 2:
            return out, False
        a, d = parts[0], parts[1]
        if len(parts) > 2 and parts[2]:
            out.append((parts[2], a, d))
            continue
        if i + 2 > len(tok):  # rename: 需要紧随的旧、新两个路径
            return out, False
        new = _dec(tok[i + 1]).rstrip("\n")
        i += 2
        out.append((new, a, d))
    return out, True


def commit_detail(cwd, sha):
    """-> {sha,short,parents,author,email,time,subject,body,coauthors,files,total,base,error,status}。"""
    out = {"sha": "", "short": "", "parents": [], "author": "", "email": "", "time": "",
           "subject": "", "body": "", "coauthors": [], "files": [],
           "total": {"add": 0, "del": 0, "files": 0},
           "base": {"kind": "root", "sha": None}, "error": None, "status": 200}
    if not cwd or not os.path.isdir(cwd):
        return {**out, "error": "目录不存在", "status": 404}
    try:
        root = _root(cwd)
        real = _verify(root, sha)
        parents = _parents(root, real)
        meta, _ = _bounded_diff(root, ["show", "-s", "--no-show-signature", "--no-mailmap",
                                       "--format=%h%x00%an%x00%aE%x00%cI%x00%s%x00%B", real], META_CAP)
        ntok, ntrunc = _tree(root, "--numstat", real, parents)
        stok, strunc = _tree(root, "--name-status", real, parents)
        stats, stats_ok = _numstat(ntok)
        ns, ns_ok = _name_status(stok)
    except subprocess.TimeoutExpired:
        return {**out, "error": "Git 超时", "status": 504}
    except GitError as e:
        return {**out, "error": e.error, "status": 404 if "提交" in e.error else 500}
    except OSError:
        return {**out, "error": "Git 命令失败", "status": 500}
    fields = _dec(meta).split("\x00", 5)
    if len(fields) < 6:
        return {**out, "error": "Git 输出异常", "status": 500}
    short, author, email, time, subject, raw_body = fields
    body, btrunc = _bounded_body(raw_body)
    incomplete = bool(ntrunc or strunc or not stats_ok or not ns_ok)
    files, add, dele = [], 0, 0
    smap = dict((p, (a, d)) for p, a, d in stats)
    for f in ns:
        a, d = smap.get(f["path"], ("0", "0"))
        binary = a == "-" or d == "-"
        ai, di = (0, 0) if binary else (_int(a), _int(d))
        add, dele = add + ai, dele + di
        files.append({**f, "add": ai, "del": di, "binary": binary})
    return {**out, "sha": real, "short": short, "parents": parents, "author": author,
            "email": email, "time": time, "subject": subject, "body": body,
            "coauthors": _coauthors(body), "files": files,
            "total": {"add": add, "del": dele, "files": len(files)},
            "base": _base(parents), "trunc": bool(btrunc or incomplete),
            "incomplete": incomplete}


def _int(v):
    try:
        return int(v or 0)
    except ValueError:
        return 0


def _bounded_body(raw):
    if not raw:
        return "", False
    data = raw.encode("utf-8", "surrogateescape")
    trunc = len(data) > BODY_CAP
    text = data[:BODY_CAP].decode("utf-8", "replace") if trunc else raw
    return text, trunc  # 按用户要求展示层不再脱敏：body 原样返回（转义在前端）


def _coauthors(body):
    seen, out = set(), []
    for m in COAUTH.finditer(body or ""):
        who = m.group(1).strip()
        if who and who not in seen:
            seen.add(who)
            out.append(who)
    return out


def _render(rel, hunks):
    """本地小渲染：不遮码、不整块隐藏（用户要求展示原文），只按行保留符号/文字并计数；
    敏感文件由前端按原文显示，不再替换成星号或「已隐藏」。"""
    flat = [[l[0], l[1][:400]] for h in hunks for l in h["lines"]]
    out = [{"os": h["os"], "ns": h["ns"], "lines": [[l[0], l[1][:400]] for l in h["lines"]]} for h in hunks]
    return {"file": rel, "add": sum(1 for x in flat if x[0] == "+"),
            "del": sum(1 for x in flat if x[0] == "-"), "isNew": False,
            "hunks": out, "trunc": sum(len(h["lines"]) for h in hunks) > len(flat),
            "hidden": False, "too_large": False}


def _diff_args(sha, parents, rel, old):
    """根用 --root；其余与第一父比；rename 的旧/新路径都传，避免渲成纯新增。"""
    common = ["--no-ext-diff", "--no-textconv", "-M"]
    if not parents:
        return ["diff-tree", "--no-commit-id", "-r", "--root", "-p", *common, sha, "--", rel, old]
    return ["diff", *common, parents[0], sha, "--", rel, old]


def commit_file_patch(cwd, sha, path, base=None):
    """-> {file,add,del,hunks,binary,trunc,too_large,error,status}。
    base 给定时比较 base..sha 这一段（已合并分支连着的几条提交），否则与第一父比。
    只给该 commit 相对 base 真改过、完整 OID 属本仓库的路径；历史文件直取 Git，不 stat 工作区。"""
    out = {"file": path or "", "add": 0, "del": 0, "hunks": [], "binary": False,
           "trunc": False, "too_large": False, "error": None, "status": 200}
    if not cwd or not os.path.isdir(cwd):
        return {**out, "error": "目录不存在", "status": 404}
    rel = _safe_path(path)
    if rel is None:
        return {**out, "error": "路径不在仓库内", "status": 400}
    try:
        root = _root(cwd)
        real = _verify(root, sha)
        parents = [_verify(root, base)] if base else _parents(root, real)
        changed, _ = _name_status(_tree(root, "--name-status", real, parents)[0])
    except subprocess.TimeoutExpired:
        return {**out, "trunc": True, "error": "Git 超时", "status": 504}
    except GitError as e:
        return {**out, "error": e.error, "status": 404 if "提交" in e.error else 500}
    hit = next((f for f in changed if f["path"] == rel or f["old_path"] == rel), None)
    if not hit:
        return {**out, "error": "该提交未改动这个文件", "status": 404}
    old = hit["old_path"] or rel
    try:
        data, trunc = _bounded_diff(root, _diff_args(real, parents, rel, old), DIFF_CAP)
    except subprocess.TimeoutExpired:
        return {**out, "trunc": True, "error": "Git 超时", "status": 504}
    except GitError as e:
        return {**out, "error": e.error, "status": 500}
    except OSError:
        return {**out, "error": "Git 命令失败", "status": 500}
    raw = _dec(data)
    if "Binary files" in raw or "GIT binary patch" in raw:
        return {**out, "binary": True}
    from tower_plugins.git_changes.mirror_git_changes import _hunks
    d = _render(rel, _hunks(raw))
    d.update({"status": 200, "binary": False, "too_large": bool(trunc)})
    if trunc and not d.get("trunc"):
        d["trunc"] = True
    return d
