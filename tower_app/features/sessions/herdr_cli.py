"""核心 herdr CLI 与会话状态刷新公共件：供会话发现、发送、状态刷新与各插件共用。"""
import glob
import json
import os
import subprocess
from pathlib import Path

from tower_app.features.web.core import fail_log


def _herdr(*args):
    try:
        r = subprocess.run(["herdr", *args], capture_output=True, text=True, timeout=10)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        fail_log.note()
        return None


def _list(*args):
    try:
        return json.loads(_herdr(*args))["result"]
    except Exception:
        return {}


def _status(p):
    """会话状态 dict 或 None（页面显示「—」）。每轮按 transcript 增量补一次。"""
    import board_status
    sid = (p.get("agent_session") or {}).get("value")
    if not sid:
        return None
    try:
        old = json.loads((board_status.status_dir() / f"{sid}.json").read_text(encoding="utf-8"))
    except Exception:
        old = None
    tp = (old or {}).get("transcript")
    if not tp:
        root = Path(os.environ.get("CLAUDE_PROJECTS_DIR") or Path.home() / ".claude/projects")
        tps = glob.glob(str(root / "*" / f"{sid}.jsonl"))
        tp = tps[0] if tps else None
    try:
        return board_status.refresh(sid, tp, p.get("cwd", "")) if tp else old
    except Exception:
        fail_log.note()
        return old
