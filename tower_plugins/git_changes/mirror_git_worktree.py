"""从 transcript 尾部已读的行里取可信工具路径，并按 `git worktree list` 归属到某个 worktree。

只认白名单形状（Claude tool_use / pi toolCall / Codex apply_patch 头与 tools.write）；shell 命令、用户文字、
`git worktree add` 文本一律不采，也不执行任何文本。无可靠写证据就返回 None；调用方停在归一后的 cwd，并按主树/候选情况标识状态。
"""
import json
import os
import subprocess
import threading
import time

import tower_plugins.git_changes.mirror_git_execparse as execparse
from tower_plugins.git_changes import mirror_git_run


TTL = 60
_LISTED, _LOCK = {}, threading.Lock()
_REAL, REAL_TTL, REAL_MAX = {}, 30, 4096  # 路径 -> (时间, realpath)：证据里同一批路径每次请求都要归属，别重复 realpath

WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit", "write", "edit"}
READ_TOOLS = {"Read", "read", "NotebookRead", "noteRead"}


def _clean(value):
    """绝对、无 NUL、normpath 后的路径；其他一律丢弃（相对路径没有归属意义）。"""
    if not isinstance(value, str) or not value.startswith("/") or "\0" in value or len(value) > 4096:
        return None
    return os.path.normpath(value)


def _claude(o, out, failed, idx):
    m = o.get("message")
    if o.get("type") != "assistant" or not isinstance(m, dict) or not isinstance(m.get("content"), list):
        return
    for b in m["content"]:
        if not (isinstance(b, dict) and b.get("type") == "tool_use"):
            continue
        name, inp = b.get("name"), b.get("input")
        if not isinstance(inp, dict):
            continue
        path = _clean(inp.get("file_path"))
        if not path:
            continue
        if name in WRITE_TOOLS:
            out.append((path, idx, b.get("id")))
        elif name in READ_TOOLS:
            out.append((path, idx, None))


def _claude_failed(o, failed):
    m = o.get("message")
    if o.get("type") != "user" or not isinstance(m, dict) or not isinstance(m.get("content"), list):
        return
    for b in m["content"]:
        if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
            failed.add(b.get("tool_use_id"))


def _pi(o, out, failed, idx):
    m = o.get("message")
    if o.get("type") != "message" or not isinstance(m, dict):
        return
    role, c = m.get("role"), m.get("content")
    if role == "toolResult":
        if m.get("isError"):
            failed.add(m.get("toolCallId"))
        return
    if role != "assistant" or not isinstance(c, list):
        return
    for b in c:
        if not (isinstance(b, dict) and b.get("type") == "toolCall"):
            continue
        args = b.get("arguments") if isinstance(b.get("arguments"), dict) else {}
        path = _clean(args.get("path"))
        if not path:
            continue
        if b.get("name") in WRITE_TOOLS:
            out.append((path, idx, b.get("id")))
        elif b.get("name") in READ_TOOLS:
            out.append((path, idx, None))


def _codex(o, out, failed, idx):
    pl = o.get("payload")
    if o.get("type") != "response_item" or not isinstance(pl, dict):
        return
    if pl.get("type") not in ("custom_tool_call", "function_call") or pl.get("name") != "exec":
        return
    text = pl.get("input")
    if not isinstance(text, str) or len(text) > 4 * 1024 * 1024:
        return
    for p in execparse.paths(text):  # 只认真实工具调用的静态实参，见 mirror_git_execparse
        path = _clean(p)
        if path:
            out.append((path, idx, idx))
    if pl.get("status") not in (None, "completed"):
        failed.add(idx)


def paths(lines, side=False):
    """尾部行 -> (strong, weak)：strong [(绝对路径, 行序)] 写类，weak 读类；失败调用降级进 weak。

    side=True 才读 isSidechain 行（子代理自己的文件，见 mirror_git_subagent）；主 transcript 照旧跳过。"""
    rows, failed = [], set()
    for idx, raw in enumerate(lines):
        try:
            o = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if not isinstance(o, dict) or (o.get("isSidechain") and not side):
            continue
        _claude(o, rows, failed, idx)
        _claude_failed(o, failed)
        _pi(o, rows, failed, idx)
        _codex(o, rows, failed, idx)
    writes = [(p, i, t) for p, i, t in rows if t is not None]
    strong = [(p, i) for p, i, t in writes if t not in failed]
    weak = [(p, i) for p, i, _ in rows if _ is None] + [(p, i) for p, i, t in writes if t in failed]
    weak.sort(key=lambda r: r[1])
    return strong, weak


def _branch(block):
    for line in block.split("\0"):
        if line.startswith("branch refs/heads/"):
            return line[len("branch refs/heads/"):]
    return ""


def _marks(block):
    """porcelain 块里的游离 / prunable / HEAD 简写；只写真值，普通树不带多余键。"""
    lines, out = block.split("\0"), {}
    if "detached" in lines:
        out["detached"] = True
        out["head"] = next((ln[5:12] for ln in lines if ln.startswith("HEAD ")), "")
    if any(ln == "prunable" or ln.startswith("prunable ") for ln in lines):
        out["prunable"] = True
    return out


def listed(cwd, fresh=False):
    """`git worktree list --porcelain -z` -> {repo, trees:[{path,branch,main}]}；按 cwd 缓存 60 秒，只读。"""
    key = os.path.realpath(cwd) if cwd else ""
    now = time.monotonic()
    if not fresh:
        with _LOCK:
            hit = _LISTED.get(key)
        if hit and now - hit[0] < TTL:
            return hit[1]
    out = {"repo": "", "trees": []}
    try:
        r = subprocess.run(["git", "--no-optional-locks", "--literal-pathspecs", "worktree", "list", "--porcelain", "-z"],
                           cwd=cwd, timeout=mirror_git_run.TIMEOUT, capture_output=True,
                           env={**os.environ, **mirror_git_run.ENV})
        if r.returncode == 0:
            blocks = [b for b in r.stdout.decode("utf-8", "surrogateescape").split("\0\0") if b.strip("\0")]
            for i, block in enumerate(blocks):
                path = next((ln[9:] for ln in block.split("\0") if ln.startswith("worktree ")), "")
                if path:
                    out["trees"].append({"path": os.path.realpath(path), "branch": _branch(block), "main": i == 0, **_marks(block)})
            out["repo"] = out["trees"][0]["path"] if out["trees"] else ""
    except (OSError, subprocess.SubprocessError):
        out = {"repo": "", "trees": []}
    with _LOCK:
        _LISTED[key] = (now, normalize(out))
    return _LISTED[key][1]


def normalize(info):
    """一次性把树列表规范化成不可变视图 {repo, trees:[{path,branch,main,label}]}。

    realpath 只在列表刷新时做一遍（`listed()` 缓存整份结果），热请求直接复用，
    不再按请求、按树重复规范化。返回的 dict/元素都是新对象，调用方可放心持有。
    """
    src = (info or {}).get("trees") or []
    trees = []
    for i, tree in enumerate(src):
        marks = {}
        if isinstance(tree, dict):
            path, branch, main = tree.get("path"), tree.get("branch", ""), tree.get("main", i == 0)
            marks = {k: tree[k] for k in ("detached", "prunable", "head") if tree.get(k)}
        elif isinstance(tree, str):
            path, branch, main = tree, "", i == 0
        else:
            continue
        if not isinstance(path, str) or not path:
            continue
        real = os.path.realpath(path)
        trees.append({"path": real, "branch": branch or "", "main": bool(main),
                      "label": os.path.basename(real) or real, **marks})
    repo = (info or {}).get("repo") or ""
    real_repo = os.path.realpath(repo) if isinstance(repo, str) and repo else (trees[0]["path"] if trees else "")
    return {"repo": real_repo, "trees": trees}


def _roots(info):
    """兼容 [(path)] 与 [{path,…}] 两种树列表 -> [(realpath, branch, main)]；已规整的视图不再算。"""
    src = (info or {}).get("trees") or []
    if all(isinstance(t, dict) and "label" in t for t in src):
        return [(t["path"], t["branch"], t["main"]) for t in src]
    return [(t["path"], t["branch"], t["main"]) for t in normalize(info)["trees"]]


def _real(path):
    now = time.monotonic()
    hit = _REAL.get(path)
    if hit and now - hit[0] < REAL_TTL:
        return hit[1]
    real = os.path.realpath(path)
    with _LOCK:
        if len(_REAL) >= REAL_MAX:
            _REAL.clear()
        _REAL[path] = (now, real)
    return real


def owner(path, roots, real=None):
    """路径归属的树：realpath 前缀匹配取最长，防嵌套 worktree 歧义；不在任何树内返回 None。

    `real` 可传入已规范化好的路径，调用方同一次解析里只 realpath 一次。
    """
    if real is None:
        if not isinstance(path, str) or not path:
            return None
        real = _real(path)
    best = None
    for root, _, _ in roots:
        if (real == root or real.startswith(root.rstrip(os.sep) + os.sep)) and (best is None or len(root) > len(best)):
            best = root
    return best


def _owner(path, roots):
    """兼容旧签名：path 未规范化时算一次。"""
    return owner(path, roots)


def _tally(rows, roots):
    """-> (最近写入的树, 所有候选树)；行序相同才按次数。"""
    count, newest, owners = {}, {}, set()
    for path, idx in rows:
        tree = _owner(path, roots)
        if tree:
            owners.add(tree)
            count[tree] = count.get(tree, 0) + 1
            newest[tree] = max(newest.get(tree, -1), idx)
    if not count:
        return None, owners
    return max(count, key=lambda t: (newest[t], count[t])), owners


def _repo(info, roots):
    """规整视图直接给 repo；未规整的才 realpath 一次（每请求最多一次，不随树数增长）。"""
    repo = (info or {}).get("repo")
    if isinstance(repo, str) and repo:
        trees = (info or {}).get("trees") or []
        return repo if all(isinstance(t, dict) and "label" in t for t in trees) else os.path.realpath(repo)
    return roots[0][0] if roots and roots[0][2] else ""


def pick(cwd, evidence, info=None):
    """-> worktree 绝对路径；cwd 已在某个 worktree 内就直接用它，否则按最近写入判断；读类只供调用方列候选，不改变选择。"""
    info = info if info is not None else listed(cwd)
    roots = _roots(info)
    if not roots:
        return None
    real = os.path.realpath(cwd) if cwd else None
    inside = owner(cwd, roots, real) if real else None
    if not inside:
        return None
    repo = _repo(info, roots)
    main = roots[0][0] if roots[0][2] else None
    if inside != (repo or main):
        return inside  # 已经在这个 worktree 里，不必再猜
    strong, weak = evidence
    tree, _ = _tally(strong, roots)
    if tree:
        return tree
    return None


def options(cwd, info=None):
    """给前端的选项：同 repo 当前 worktree 列表；同名分支靠目录名区分。

    规整视图里 label 已算好，整份按引用返回（不可变用法：调用方不要原地改）。
    """
    info = info if info is not None else listed(cwd)
    trees = (info or {}).get("trees") or []
    if all(isinstance(t, dict) and "label" in t for t in trees):
        return trees
    return [{"path": root, "branch": branch, "main": main,
             "label": os.path.basename(root) or root} for root, branch, main in _roots(info)]
