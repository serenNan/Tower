"""Claude 子代理的写入也算本会话的写证据。

子代理的对话在主 transcript 同级的 <sid>/subagents/agent-<id>.jsonl（整份带 isSidechain），主 transcript 里
没有它们的行，所以 `paths()` 看不到。这里按 meta.json 的 toolUseId 找到主尾部里派它的那次调用，把它的
写类路径记在「派出那一刻」的行序上（+0.5）：派出之后主会话自己又写了别处，仍以后者为准。
主尾部里找不到那次调用（太旧）就不采，和 512KB 尾部窗口保持一致。只读、不执行任何文本。
"""
import json
import os
import threading
import time
from pathlib import Path

import tower_plugins.git_changes.mirror_git_cache_lru as lru
import tower_plugins.git_changes.mirror_git_worktree as worktree
from tower_app.features.web.core.mirror_transcript import _tail_lines

TTL, TAIL, MAX_FILES = 5, 512 * 1024, 8
_SIG, _PARSED, _LOCK = {}, {}, threading.Lock()


def _dir(main_path):
    return Path(os.fspath(main_path)).with_suffix("") / "subagents"


def sig(main_path):
    """子代理文件的 (名, mtime, 大小) 清单；每个会话最多 TTL 秒扫一次目录，没有目录就是空元组。"""
    key, now = os.fspath(main_path), time.monotonic()
    with _LOCK:
        hit = lru.touch(_SIG, key)
    if hit and now - hit[0] < TTL:
        return hit[1]
    try:
        stats = [(e, e.stat()) for e in os.scandir(_dir(main_path)) if e.name.endswith(".jsonl")]
        files = tuple(sorted((e.name, st.st_mtime_ns, st.st_size) for e, st in stats))
    except OSError:
        files = ()
    lru.put(_SIG, key, (now, files), _LOCK)
    return files


def _tool_use_id(meta):
    try:
        value = json.loads(Path(meta).read_text(encoding="utf-8")).get("toolUseId")
    except (OSError, ValueError, AttributeError):
        return None
    return value.encode() if isinstance(value, str) and value else None


def _anchor(lines, tid):
    """主尾部里第一次出现这个 toolUseId 的行序（就是派出它的那次调用）；没有返回 None。"""
    return next((i for i, raw in enumerate(lines) if tid in raw), None)


def _parsed(path, st):
    """单个子代理文件 -> (toolUseId, strong 路径, weak 路径)；按 (mtime, 大小) 缓存，文件没动就不再读盘解析。"""
    key = (str(path), st[1], st[2])
    with _LOCK:
        hit = lru.touch(_PARSED, key)
    if hit:
        return hit
    tid = _tool_use_id(path.with_name(path.name[:-6] + ".meta.json"))
    strong, weak = [], []
    if tid:
        try:
            sub, _ = _tail_lines(path, TAIL)
            s, w = worktree.paths(sub, side=True)
            strong, weak = [p for p, _ in s], [p for p, _ in w]
        except OSError:
            pass
    out = (tid, strong, weak)
    lru.put(_PARSED, key, out, _LOCK)
    return out


def merge(main_path, lines, strong, weak):
    """把子代理的写 / 读证据并进主会话的 (strong, weak)；没有子代理或无法对上调用就原样返回。"""
    files = sig(main_path)
    if not files:
        return strong, weak
    d = _dir(main_path)
    strong, weak = list(strong), list(weak)
    for f in sorted(files, key=lambda f: f[1], reverse=True)[:MAX_FILES]:
        tid, s, w = _parsed(d / f[0], f)
        at = _anchor(lines, tid) if tid and (s or w) else None
        if at is None:
            continue
        strong += [(p, at + 0.5) for p in s]
        weak += [(p, at + 0.5) for p in w]
    weak.sort(key=lambda r: r[1])
    return strong, weak
