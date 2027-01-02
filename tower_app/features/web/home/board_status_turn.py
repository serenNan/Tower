"""一轮结束后的公共尾巴：写看板状态、交给完成通知、按需拉起后台写手。各家 AI 工具的轮末入口都用它。"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import board_status as bs
from tower_app.features.web.core import fail_log


def kick_todo_writer(sid, session_file):
    """ds 模式下后台脱钩拉起实时面板写手；self 模式和任何异常都直接返回。"""
    try:
        from tower_app.features.web.core import mirror_plugins as plugins
        plugins.ask("progress.kick", sid, session_file, default=False, safe=True)
    except Exception:
        fail_log.note()


def deliver(sid, text, cwd, backend, transcript_path=""):
    """一轮结束的公共尾巴：文本写进 board-status（同 sid 合并），再交给 auto_notify。pi 与 agy 共用。"""
    d = bs.status_dir()
    try:
        st = {**bs.blank(), **json.loads((d / f"{sid}.json").read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        st = bs.blank()
    bs.note_text(st, text)
    bs.note_state(st, text)
    st.update(session_id=sid, cwd=cwd or st.get("cwd", ""),
              updated=time.strftime("%Y-%m-%dT%H:%M:%S"), transcript="", backend=backend)
    bs.save(d, sid, st)
    notify = os.environ.get("TOWER_NOTIFY_SCRIPT") or str(Path(__file__).resolve().parents[4] / "skills/central-hub/scripts/auto_notify.py")
    payload = {"session_id": sid, "text": text, "repo": cwd or ""}
    if transcript_path:
        payload["transcript_path"] = str(transcript_path)
    subprocess.run([sys.executable, notify], text=True, timeout=60, capture_output=True,
                   input=json.dumps(payload))
