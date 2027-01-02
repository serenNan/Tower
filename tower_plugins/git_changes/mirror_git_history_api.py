"""mirror_git_history_api.py — 会话页右栏 Git 历史（只读）：
GET /s/<pane>/gitlog?limit=40&offset=0&head=<snapshot>  列表（快照 + 分页）
GET /s/<pane>/gitlog/<fullsha>                          提交详情 + 文件增删
GET /s/<pane>/gitlog/<fullsha>/<encoded_path>           提交内单文件 patch
cwd 复用 gitchanges 的 _cwd（不另猜 pane cwd）；列表短缓存 + HEAD 变化 409 先于缓存命中。"""
import json
import re
import threading
import time
from urllib.parse import parse_qs, unquote

from tower_plugins.git_changes import mirror_git_changes_api as _chg

import tower_plugins.git_changes.mirror_git_commit as commit
import tower_plugins.git_changes.mirror_git_history as history
from tower_app.features.web.core.mirror_session_id import URL_RE

TTL, LRU = 5, 64
RX = re.compile(rf"^/s/({URL_RE})/gitlog(?:/([^/]+)(?:/(.+))?)?$")
JSON = "application/json"
_CACHE = {}
_ORDER = []
_LOCK = threading.Lock()


def match(raw_request_path):
    """-> (pid, sha|None, file_path|None) | None。先拆 query；pane / path 各 unquote 一次，
    sha 保持原样（路径段才需要解码），避免主路由已解码的 % 被二次解码。"""
    path = (raw_request_path or "").split("?", 1)[0]
    m = RX.match(path)
    if not m:
        return None
    pid = unquote(m.group(1))
    sha = unquote(m.group(2)) if m.group(2) else None
    fp = unquote(m.group(3)) if m.group(3) else None
    return pid, sha, fp


def _log_cache(*key):
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and time.monotonic() - hit[0] < TTL:
            return hit[1]
    return None


def _store(key, out):
    with _LOCK:
        if key not in _CACHE:
            _ORDER.append(key)
        _CACHE[key] = (time.monotonic(), out)
        while len(_ORDER) > LRU:
            _CACHE.pop(_ORDER.pop(0), None)


def _list(pid, query):
    q = parse_qs(query or "")
    limit = history.clamp_limit((q.get("limit") or [None])[0])
    offset = history.clamp_offset((q.get("offset") or [None])[0])
    head = (q.get("head") or [""])[0]
    block = _chg.worktree(pid or "", (q.get("wt") or [""])[0] or None)
    cwd = block.get("cwd")
    if not cwd:
        return 200, json.dumps({"error": "找不到会话工作目录", "commits": [], "head": "",
                                "worktree": block.get("worktree")})
    # HEAD 变化检查先于缓存命中：先非缓存取当前 HEAD 比对，再按它拼缓存键
    cur = history.current_head(cwd)
    if head and cur and head != cur:
        return 409, json.dumps({"error": "历史已变化，请刷新", "head": cur, "worktree": block.get("worktree")})
    key = (cwd, cur, limit, offset)
    hit = _log_cache(*key)
    if hit is not None:
        return 200, json.dumps({**hit, "worktree": block.get("worktree")})
    out = history.list_log(cwd, limit=limit, offset=offset, head=head or None)
    out["worktree"] = block.get("worktree")
    if out.get("conflict"):
        return 409, json.dumps({"error": "历史已变化，请刷新", "head": out["head"], "worktree": out["worktree"]})
    if not out.get("error"):
        _store(key, {k: v for k, v in out.items() if k != "worktree"})
    return 200, json.dumps(out)


def get(pid, sha=None, file_path=None, query=""):
    """-> (状态码, 正文, 'application/json')。错误态用状态码区分，不伪装空/成功。"""
    if sha is None:
        code, body = _list(pid, query)
        return code, body, JSON
    cwd = _chg.worktree(pid or "", (parse_qs(query or "").get("wt") or [""])[0] or None).get("cwd")
    if not cwd:
        return 404, json.dumps({"error": "找不到会话工作目录", "sha": sha}), JSON
    if file_path is None:
        out = commit.commit_detail(cwd, sha)
        return int(out.pop("status", 200)), json.dumps(out), JSON
    out = commit.commit_file_patch(cwd, sha, file_path)
    return int(out.pop("status", 200)), json.dumps(out), JSON
