"""Claude Code 会话记录定位与归属判断。"""
import glob
import os
from pathlib import Path


def root():
    """Claude Code projects 根目录（调用时读环境变量）。"""
    return os.environ.get("TOWER_CLAUDE_PROJECTS") or os.path.expanduser("~/.claude/projects")


def find(sid):
    if not sid:
        return None
    hits = glob.glob(f"{root()}/*/{sid}.jsonl")
    return hits[0] if hits else None


def mine(path):
    """这份记录文件是不是 Claude Code 的 jsonl。"""
    if not isinstance(path, str) or not path or not path.endswith(".jsonl"):
        return False
    base = os.path.realpath(root())
    real = os.path.realpath(path)
    if real.startswith(base + os.sep):
        return True
    return (Path(path).with_suffix("") / "subagents").is_dir()
