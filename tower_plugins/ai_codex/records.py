"""Codex 会话记录定位、分页段落链、目录与预热缓存登记。"""
import os
import re

from tower_plugins.ai_codex import lineage as lin

UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


def root():
    """Codex sessions 根目录（调用时读环境变量）。"""
    return os.environ.get("TOWER_CODEX_SESSIONS") or os.path.join(
        os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "sessions")


def locate(pane, sid):
    """按 header session_id 精确过滤 + mtime 最新；基础段与 fork 段一视同仁。"""
    hint = pane.get("transcript") if isinstance(pane, dict) else None
    hint = hint if isinstance(hint, str) and hint.endswith(".jsonl") else None
    return lin.active(root(), sid, hint)


def chain(path, root_dir=None, ttl=2.0):
    """路径 -> 段落链；不在 Codex sessions 下的文件返回 None。"""
    if not isinstance(path, str):
        return None
    base = os.path.realpath(root_dir or root())
    real = os.path.realpath(path)
    if not real.startswith(base + os.sep) or not os.path.basename(real).startswith("rollout-"):
        return None
    return lin.cached(real, base, ttl)


def mine(path):
    """这份记录文件是不是 Codex rollout。"""
    if not isinstance(path, str) or not path:
        return False
    base = os.path.realpath(root())
    real = os.path.realpath(path)
    return real.startswith(base + os.sep) and os.path.basename(real).startswith("rollout-")


def backing_file(path):
    """codex-canonical:<sid> -> 对应的真实 rollout 文件路径；找不到给 None。"""
    if not isinstance(path, str) or not path.startswith("codex-canonical:"):
        return None
    sid = path.partition(":")[2]
    return locate({"agent": "codex", "sid": sid}, sid)


def title_sid(agent):
    """codex 的 agent_session 常一直为空：兜底取终端标题里最后一个 UUID。"""
    found = UUID_RE.findall((agent or {}).get("terminal_title_stripped") or "")
    return found[-1] if found else ""


def warm_caches():
    return [("tower_plugins.ai_codex.lineage", "_DIRS")]
