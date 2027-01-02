"""Antigravity 的 SessionStart 与 Stop hook。"""
import json
import os
import sys
import time

import board_status as bs
from tower_app.features.web.core.log_rotate import rotate
from tower_app.features.web.home import board_status_turn
from tower_plugins.ai_agy import records


def _log(event, sid, result):
    path = bs.status_dir().parent / "board-status.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        rotate(path)
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} agy {event} sid={sid} {result}\n")
    except OSError as exc:
        print(f"[board_status] agy 日志写入失败: {type(exc).__name__}", file=sys.stderr)


def _read_event(event):
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        _log(event, "-", "无效 JSON")
        return None, None
    sid = (payload.get("conversationId") or payload.get("conversation_id")) if isinstance(payload, dict) else None
    if not records.valid(sid):
        _log(event, "-", "缺有效会话号")
        return None, None
    pane = os.environ.get("HERDR_PANE_ID")
    if pane:
        result = "已保存映射" if records.record_pane(pane, sid) else "映射写入失败"
        _log(event, sid, f"{result} pane={pane}")
    return payload, sid


def session_start():
    _read_event("SessionStart")


def from_agy():
    payload, sid = _read_event("Stop")
    if payload is None:
        return
    path = records.find(sid) or payload.get("transcriptPath")
    text = records.last_text(path)
    if not text:
        _log("Stop", sid, "会话记录无助手文本")
        return
    board_status_turn.deliver(sid, text, payload.get("cwd") or "", "agy", transcript_path=str(path or ""))
    _log("Stop", sid, "已写入看板")
