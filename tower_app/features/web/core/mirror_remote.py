"""mirror_remote.py — POST /focus：网页或手机上点「跳到会话」，在 Mac 上切到该 herdr pane 并把终端带到前台（给 mirror_server.py 用）。
pane 必须形如 w3J:p2A 且在当前 herdr 列表里；参数全走列表，不经 shell。"""
import json
import re
import subprocess
import sys

PATHS = ("/focus",)
PANE_RE = re.compile(r"^w[0-9A-Za-z]{1,8}:p[0-9A-Za-z]{1,8}$")
TERMINAL = "Ghostty"
TIMEOUT = 5


def _run(*args):
    """-> stdout；退出码非 0 记一行日志并返回 None。超时和启动失败交给 focus 统一处理。"""
    r = subprocess.run(args, capture_output=True, text=True, timeout=TIMEOUT)
    if r.returncode:
        print(f"[focus] {' '.join(args)} exit={r.returncode} {(r.stderr or '').strip()[:200]}", file=sys.stderr, flush=True)
        return None
    return r.stdout


def focus(pane):
    """-> (状态码, 说明)"""
    if not isinstance(pane, str) or not PANE_RE.match(pane):
        return 400, "bad pane"
    try:
        listed = _run("herdr", "pane", "list")
        if listed is None:
            return 502, "herdr 没响应"
        if pane not in {p.get("pane_id") for p in json.loads(listed)["result"]["panes"]}:
            return 404, "pane not found"
        if _run("herdr", "agent", "focus", pane) is None:
            return 502, "herdr focus failed"
        _run("open", "-a", TERMINAL)
    except subprocess.TimeoutExpired as e:
        print(f"[focus] {' '.join(e.cmd)} 超过 {TIMEOUT} 秒", file=sys.stderr, flush=True)
        return 504, "focus timeout"
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"[focus] {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return 502, "herdr 没响应"
    return 200, "ok"


def forward(path, body):
    """-> (状态码, 说明)。body 是已校验的 JSON 原文；path 只许 /focus。"""
    if path not in PATHS:
        return 404, "not found"
    return focus(json.loads(body).get("pane"))
