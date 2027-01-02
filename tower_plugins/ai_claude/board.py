"""Claude Code Stop hook：把最后一句、AWAITING 与累计花费写入看板状态文件。"""
import json
import sys

import board_status as bs


def from_claude():
    ev = json.loads(sys.stdin.read())
    bs.refresh(ev["session_id"], ev["transcript_path"], ev.get("cwd", ""))
    bs.kick_todo_writer(ev["session_id"], ev["transcript_path"])
