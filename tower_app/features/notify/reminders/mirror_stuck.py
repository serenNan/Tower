"""mirror_stuck.py — 会话卡住判定：transcript 最后一条真消息（user/assistant）是 `API Error:` 开头的 assistant 输出，
之后没有任何新输出（用户回话、工具结果、新回复都算新输出）= 卡住，返回错误原文。只读末尾，调用方按 transcript 的 (mtime,大小) 缓存。"""
import json

from tower_app.features.web.core.mirror_transcript import _entry, _tail_lines, _texts

MAX = 300


def error_of(lines):
    """transcript 末尾若干行（bytes）-> 卡住的错误原文（截 300 字）；没卡住返回空串。"""
    for ln in reversed(lines):
        try:
            e = _entry(json.loads(ln))
        except ValueError:
            continue
        if not e:
            continue
        role, content, _ = e
        t = next(iter(_texts(role, content)), "").strip()
        return t[:MAX] if role == "assistant" and t.startswith("API Error") else ""
    return ""


def stuck(path):
    try:
        return error_of(_tail_lines(path, 128 * 1024)[0])
    except OSError:
        return ""
