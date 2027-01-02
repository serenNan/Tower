"""pi 一轮结束的入口：会话文件里最后一条助手文本 -> 看板状态，再交给完成通知。"""
import json
import re
import sys

from tower_app.features.web.home import board_status_turn as turn

SID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def last_text(path, tail=256_000):
    """pi 会话 jsonl 末尾最后一条带文字的助手消息；读不到返回空串。"""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, f.seek(0, 2) - tail))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return ""
    for raw in reversed(lines):
        try:
            m = json.loads(raw).get("message") or {}
        except (ValueError, AttributeError):
            continue  # 首行可能被截断
        if m.get("role") == "assistant" and isinstance(m.get("content"), list):
            text = "\n".join(b.get("text", "") for b in m["content"]
                             if isinstance(b, dict) and b.get("type") == "text").strip()
            if text:
                return text
    return ""


def from_pi():
    ev = json.loads(sys.stdin.read())
    sid = ev.get("session_id")
    if not isinstance(sid, str) or not SID.fullmatch(sid):
        return
    turn.kick_todo_writer(sid, ev.get("session_file"))
    text = last_text(ev.get("session_file"))
    if not text:
        return
    turn.deliver(sid, text, ev.get("cwd") or "", "pi", transcript_path=ev.get("session_file") or "")
