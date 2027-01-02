"""会话 Git 信息：cwd 只取主 transcript，按 cwd 缓存 10 秒；所有 Git 命令只读、2 秒超时。"""
import json, os, subprocess, threading, time

import tower_app.features.sessions.ai as ai
from tower_app.features.web.core import fail_log
from tower_app.features.web.core import message_rows
from tower_app.features.web.core.mirror_transcript import _find, _tail_lines
from tower_plugins.git_changes.mirror_git_state import read_status
from tower_plugins.git_changes.mirror_git_run import GitError
import tower_plugins.git_changes.mirror_git_cache_lru as lru
import tower_plugins.git_changes.mirror_git_untracked as mirror_git_untracked
import tower_plugins.git_changes.mirror_git_subagent as mirror_git_subagent
import tower_plugins.git_changes.mirror_git_trail as mirror_git_trail
import tower_plugins.git_changes.mirror_git_worktree as mirror_git_worktree

TTL, TAIL = 10, 512 * 1024
_PATHS, _C, _LOCKS = {}, {}, {}
_LOCK = threading.Lock()
_REFRESHING = set()
_TAILS, _TAILS_MAX = {}, 8 * 1024 * 1024  # 有界原文 LRU：path -> (key+range, lines, full, 字节)


def _keep(path, tag, lines, full, nbytes):
    """同一文件同一读取范围的下一次读直接用这份原文，不再碰盘。

    按原文字节计预算（默认 8 MiB），超出就逐个淘汰最旧的；淘汰后下次允许重读一次。
    """
    with _LOCK:
        used = sum(v[3] for v in _TAILS.values())  # 与后续淘汰/写入同一把锁，避免并发遍历与预算竞争
        used -= _TAILS.pop(path, (0, 0, 0, 0))[3]
        if used + nbytes > _TAILS_MAX:
            for old in list(_TAILS):
                if used + nbytes <= _TAILS_MAX:
                    break
                used -= _TAILS.pop(old)[3]
        if nbytes <= _TAILS_MAX:
            _TAILS[path] = tag, lines, full, nbytes


def _tail_cached(path, key, size):
    """-> (lines, full)：同一文件同一 range 命中缓存就不读盘，否则读一次并留档。"""
    tag = (key, size)
    with _LOCK:
        hit = _TAILS.get(path)
    if hit and hit[0] == tag:
        return hit[1], hit[2]
    lines, full = _tail_lines(path, size)
    _keep(path, tag, lines, full, min(size, key[1] or size))
    return lines, full


def _sizes(path, size):
    """读取阶梯：起点 TAIL；Codex 超长 rollout 最多回退到 8 MiB（沿用既有行为）。"""
    out = [TAIL]
    if os.path.basename(path).startswith("rollout-"):
        while out[-1] < 8 * 1024 * 1024 and out[-1] < (size or 0):
            out.append(out[-1] * 4)
    return out


def _scan_cwd(lines):
    """倒序找最新一条有效 cwd，找到就停；判定边界与 evidence() 一致。"""
    for line in reversed(lines):
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if not isinstance(o, dict) or o.get("isSidechain"):
            continue
        p = o.get("payload")
        value = p.get("cwd") if o.get("type") == "turn_context" and isinstance(p, dict) else o.get("cwd")
        if isinstance(value, str) and os.path.isabs(value) and "\0" not in value:
            return value
    return None


def _key(path, st):
    """缓存 key：transcript 的 mtime+大小。有的工具把目录记在另一个文件里，还要带上那个文件的戳，
    否则「那份还没写时的 None」会被永久缓住。"""
    own = ai.of_file(path)
    return (st.st_mtime_ns, st.st_size, *((ai.call(own, "cwd_stamp", path),) if own else ()))


def _cwd(path):
    """尾部最新有效主线 cwd；按 transcript 的 mtime+大小缓存，不回退到 pane 或进程 cwd。

    只为 cwd 的调用（`_shared()` 逐 peer 比 cwd）不解析工具路径：倒序找到 cwd 就停，
    这样多 peer 共享判断不会变成每个 peer 都全量解析 paths。
    pi 的 cwd 写在首条 session 记录里（尾部没有），尾部取不到时单独读首行；
    有的工具（如 Antigravity）根本不写在 transcript 里，问它的接入插件。
    """
    if not path:
        return None
    path = os.fspath(path)
    if own := ai.owner(path):
        real = ai.call(own, "backing_file", path)
        if not real:
            return ai.call(own, "cwd", path)
        path = real
    try:
        st = os.stat(path)
        key = _key(path, st)
        with _LOCK:
            hit = lru.touch(_PATHS, path)
        if hit and hit[0] == key:
            return hit[1]
        for size in _sizes(path, st.st_size):
            lines, full = _tail_cached(path, (st.st_mtime_ns, st.st_size), size)
            cwd = _scan_cwd(lines)
            if cwd or full:
                break
        if cwd is None and message_rows.is_file(path):
            cwd = message_rows.head_cwd(path)  # pi 的 cwd 只在首行，尾部读不到
        if cwd is None:
            cwd = ai.call(ai.of_file(path), "cwd", path)
    except (OSError, ValueError):
        return None
    lru.put(_PATHS, path, (key, cwd), _LOCK)
    return cwd


def evidence(path):
    """-> (cwd, strong, weak)：同一次尾部读取顺带取工具路径，写入口 / 选择器 / 徽标共用，不额外读盘。

    只为 cwd 走过的 `_cwd()` 留下的原文这里直接复用（同一目标同一轮不再重读）；
    只有真正要推断路径的目标才算 `paths()`，逐 peer 比 cwd 的 `_shared()` 不触发。
    """
    if not path:
        return None, [], []
    path = os.fspath(path)
    if own := ai.owner(path):
        real = ai.call(own, "backing_file", path)
        if not real:
            return ai.call(own, "cwd", path), [], []
        path = real
    try:
        st = os.stat(path)
        key = _key(path, st)
        with _LOCK:
            hit = lru.touch(_PATHS, path)
        subs = mirror_git_subagent.sig(path)
        if hit and hit[0] == key and len(hit) > 4 and hit[4] == subs:
            return hit[1], hit[2], hit[3]  # 已算过 paths 且子代理文件没动才整份返回
        cwd, lines = None, []
        for size in _sizes(path, st.st_size):
            lines, full = _tail_cached(path, (st.st_mtime_ns, st.st_size), size)  # 命中 _cwd 刚读的原文
            cwd = _scan_cwd(lines)
            if cwd or full:
                break
        if cwd is None and message_rows.is_file(path):
            cwd = message_rows.head_cwd(path)  # pi 的 cwd 只在首行；paths 仍按同一批尾部行推断
        if cwd is None:
            cwd = ai.call(ai.of_file(path), "cwd", path)
        strong, weak = mirror_git_worktree.paths(lines)  # 复用刚读的这一批行
        strong, weak = mirror_git_subagent.merge(path, lines, strong, weak)  # 子代理的写入也算
    except (OSError, ValueError):
        return None, [], []
    lru.put(_PATHS, path, (key, cwd, strong, weak, subs, mirror_git_trail.commands(lines)), _LOCK)
    return cwd, strong, weak


def commands(path):
    """evidence() 同一批尾部行里，命令明说要去的目录 [(绝对路径, 行序)]；行序与 strong 可比。"""
    if not path or evidence(path)[0] is None:
        return []
    with _LOCK:
        hit = _PATHS.get(os.fspath(path))
    return hit[5] if hit and len(hit) > 5 else []


def _status(status):
    stats = dict(modified=0, added=0, deleted=0, untracked=0)
    changed, changed_files, untracked_files = 0, [], []
    entries = iter(status.split("\0"))
    for line in entries:
        if len(line) < 3:
            continue
        index, worktree = line[:2]
        path = line[3:]
        if "R" in (index, worktree) or "C" in (index, worktree):
            next(entries, None)  # -z 的 rename/copy 先给目的路径，随后是来源路径。
        if line.startswith("??"):
            stats["untracked"] += 1
            if len(untracked_files) < 20:
                untracked_files.append(path)
            continue
        changed += 1
        if len(changed_files) < 20:
            changed_files.append(path)
        if "U" in (index, worktree) or (index, worktree) in (("A", "A"), ("D", "D")):
            stats["modified"] += 1  # 冲突（UU/AA/DD/AU…）归 modified，别让徽标看着干净
        elif index == "A":
            stats["added"] += 1
        elif "D" in (index, worktree):
            stats["deleted"] += 1
        elif "M" in (index, worktree) or index in "RC":
            stats["modified"] += 1
    return stats, changed, changed_files, untracked_files


def _lines(numstat):
    """diff HEAD --numstat -> (增, 删)；二进制（-）不计；未跟踪新文件由 mirror_git_untracked 另算。"""
    add = dele = 0
    for row in numstat.splitlines():
        a, _, rest = row.partition("\t")
        d = rest.partition("\t")[0]
        add += int(a) if a.isdigit() else 0
        dele += int(d) if d.isdigit() else 0
    return add, dele


def _updown(text):
    """rev-list --left-right --count @{upstream}...HEAD -> (领先, 落后)；格式不对按无处理。"""
    parts = text.split()
    if len(parts) != 2 or not all(x.isdigit() for x in parts):
        return 0, 0
    return int(parts[1]), int(parts[0])


def _read(cwd):
    def run(*args):
        return subprocess.run(["git", *args], cwd=cwd, timeout=2, check=True, capture_output=True,
                              text=False, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}).stdout.decode("utf-8")
    try:
        identity, status = read_status(run)
        branch = identity["branch"]
    except (GitError, OSError, subprocess.SubprocessError, UnicodeError):
        return None
    try:
        add, dele = _lines(run("diff", identity["head"] or "HEAD", "--numstat"))
    except (OSError, subprocess.SubprocessError, UnicodeError):
        add = dele = 0  # 没有 HEAD 的新仓库
    add += mirror_git_untracked.count(cwd, mirror_git_untracked.paths(status))  # 与终端状态栏一致：新文件的行数也算进 +N
    stats, changed, changed_files, untracked_files = _status(status)
    is_main_worktree, ahead, root = False, 0, cwd
    try:
        first = run("worktree", "list", "--porcelain", "-z").split("\0", 1)[0]
        if first.startswith("worktree "):
            root = first[9:]
            is_main_worktree = os.path.realpath(cwd) == os.path.realpath(root)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    if branch not in ("main", "master"):
        try:
            ahead = max(0, int(run("rev-list", "--count", "main..HEAD").strip()))
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    try:  # 只读本地已有的远端引用，不 fetch；没有上游会报错 -> 不显示
        push, behind = _updown(run("rev-list", "--left-right", "--count", "@{upstream}...HEAD"))
    except (OSError, subprocess.SubprocessError, ValueError):
        push = behind = 0
    dirty = bool(status.strip())
    text = ("detached @ " + identity["head"][:8] if identity["detached"] else branch) + ("*" if dirty else "")
    for key, mark in (("modified", "!"), ("added", "+"), ("deleted", "✘"), ("untracked", "?")):
        if stats[key]:
            text += f" {mark}{stats[key]}"
    return dict(**identity, dirty=dirty, add=add, **{"del": dele}, stats=stats, text=text, changed=changed,
                changed_files=changed_files, untracked_files=untracked_files,
                is_main_worktree=is_main_worktree, ahead=ahead, push=push, behind=behind, project=os.path.basename(os.path.realpath(root)))


def _query(cwd):
    try:
        out = _read(cwd)
    except Exception:
        fail_log.note()
        out = None  # 后台异常也缓存 TTL，避免每次请求重试失败目录。
    with _LOCK:
        _C[cwd] = time.monotonic(), out
        _REFRESHING.discard(cwd)
    return out


def _refresh(cwd, lock):
    with lru.lease(_LOCKS, cwd, _LOCK, _REFRESHING), lock:
        _query(cwd)


def info(path, wt=""):
    """首次同步；过期旧值即返，单 cwd 后台刷新（None/异常同样按 TTL 缓存）。wt 为空按 transcript 的 cwd。"""
    cwd = wt or _cwd(path)
    if not cwd:
        return None
    with lru.lease(_LOCKS, cwd, _LOCK, _REFRESHING) as lock:
        return _info(cwd, lock)


def _info(cwd, lock):
    with _LOCK:
        hit = _C.get(cwd)
        if hit is not None:
            if time.monotonic() - hit[0] >= TTL and cwd not in _REFRESHING:
                _REFRESHING.add(cwd)
                try:
                    threading.Thread(target=_refresh, args=(cwd, lock), daemon=True).start()
                except RuntimeError:
                    _REFRESHING.discard(cwd)
            return hit[1]
    with lock:  # 只有无缓存首次读取等待；同 cwd 首次请求共享查询。
        with _LOCK:
            hit = _C.get(cwd)
        return hit[1] if hit is not None else _query(cwd)
