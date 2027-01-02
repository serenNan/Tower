"""Git 改动的 status v2 契约拼装：状态 / 错误码 / 上限 / shared / upstream / Server-Timing。

纯拼装，不跑 Git；让路由模块（mirror_git_changes_api）保持短小。"""
import json
import time

LIMIT_ENTRIES, PAYLOAD_CAP = 10000, 1_500_000
GROUPS = ("staged", "unstaged", "untracked")
# 这些错误意味着「这个目录根本不是仓库/不存在」：即便有分组也按 error，不能当干净
FATAL = ("not_git", "path_missing")
EMPTY = {"root": "", "branch": "", "head": None, "detached": False, "is_main_worktree": False,
         "staged": [], "unstaged": [], "untracked": [], "sig": "", "error": None,
         "incomplete": False, "git_calls": 0}

# Git 输出里的失败原因 -> 稳定错误码（顺序即优先级）
_CODES = (("not a git repository", "not_git"), ("不是 git 仓库", "not_git"),
          ("目录不存在", "path_missing"), ("cwd 已不存在", "path_missing"),
          ("dubious ownership", "permission"), ("permission", "permission"),
          ("权限", "permission"), ("归属", "permission"),
          ("index.lock", "busy"), ("lock", "busy"), ("占用", "busy"),
          ("超时", "timeout"), ("timed out", "timeout"))


def error_code(error):
    """把人类可读原因映射成稳定错误码；未知按 internal。"""
    low = (error or "").lower()
    for needle, code in _CODES:
        if needle in low:
            return code
    return "internal"


def upstream(listed):
    """upstream{name,ahead,behind}；只读本地引用（由 mirror_git_upstream 取），没有就 null。"""
    up = listed.get("upstream")
    return up if isinstance(up, dict) and up.get("name") else None


def limit(listed):
    """条目 / payload 上限：超出截断列表，保留全量计数并置 limit_hit。"""
    out = {**listed}
    total = sum(len(out.get(g) or []) for g in GROUPS)
    hit = total > LIMIT_ENTRIES
    budget = LIMIT_ENTRIES
    if hit:
        for g in GROUPS:
            rows = out.get(g) or []
            out[g] = rows[:budget]
            budget -= len(out[g])
    if len(json.dumps(out).encode()) > PAYLOAD_CAP:  # 极端路径：继续按比例砍
        hit = True
        for g in GROUPS:
            rows = list(out.get(g) or [])
            while len(rows) > 1 and len(json.dumps({**out, g: rows}).encode()) > PAYLOAD_CAP:
                rows = rows[: int(len(rows) * 0.8)]
            out[g] = rows
    out["limit_hit"] = hit
    out["complete"] = not hit and not bool(listed.get("incomplete")) and out.get("state") == "ok"
    return out


def envelope(listed, meta, cwd, shared, budget_ms):
    """补齐契约字段：state/error_code/taken_at/shared/upstream/cache/timing_ms。"""
    out = {**listed}
    out.pop("unknown", None)  # 工作区不确定性用于内部重算，不代表快照过期。
    err = out.get("error")
    code = error_code(err) if err else "none"
    if code in FATAL:  # 不是仓库 / 路径没了：清空分组，绝不让客户端当干净
        out.update(EMPTY, error=err, incomplete=False)
        err = out["error"]
    state = "error" if err and code in FATAL else ("stale" if err else "ok")
    if code not in FATAL and meta.get("stale"):
        state = "stale"
    out.update(state=state, error_code=code, error=err,
               incomplete=bool(out.get("incomplete")), shared=shared, upstream=upstream(out),
               budget_ms=budget_ms, git_calls=int(out.get("git_calls") or 0),
               taken_at=int(meta.get("taken_at") or listed.get("taken_at") or time.time() * 1000),
               cache={"hit": bool(meta.get("hit")), "stale": bool(meta.get("stale"))},
               timing_ms={"fingerprint": round(meta.get("fingerprint_ms") or 0, 2),
                          "build": round(meta.get("built_ms") or 0, 2),
                          "total": round(meta.get("took_ms") or 0, 2)})
    out["taken_ago_ms"] = max(0, int(time.time() * 1000 - out["taken_at"]))
    return limit(out)


def missing(pid, started, budget_ms, block=None):
    """无 cwd 的错误体：形状与成功一致，绝不让客户端当干净。"""
    block = block or {}
    code = block.get("error_code") or "path_missing"
    message = "会话还没有转录，暂时看不到工作目录" if code == "no_transcript" else "找不到会话工作目录"
    return {**({"worktree": block["worktree"]} if "worktree" in block else {}), "root": "", "branch": "", "head": None, "detached": False, "is_main_worktree": False,
            "staged": [], "unstaged": [], "untracked": [], "sig": "", "error": message,
            "incomplete": False, "state": "error", "error_code": code,
            "complete": False, "limit_hit": False, "taken_at": int(time.time() * 1000),
            "taken_ago_ms": 0, "budget_ms": budget_ms, "git_calls": 0,
            "shared": {"n": 1 if pid else 0, "panes": [pid] if pid else []}, "upstream": None,
            "cache": {"hit": False, "stale": False},
            "timing_ms": {"fingerprint": 0, "build": 0,
                          "total": round((time.perf_counter() - started) * 1000, 2)}}


def timing_header(body):
    t = body.get("timing_ms") or {}
    return ", ".join(f"{k};dur={v}" for k, v in t.items() if isinstance(v, (int, float)))
