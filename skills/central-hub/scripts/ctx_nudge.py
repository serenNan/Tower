#!/usr/bin/env python3
"""ctx_nudge.py — UserPromptSubmit hook：上下文过 15% 就提醒落盘 + /compact。

按 5% 档(15/20/25/30…)节流：同一 session_id 同一档只提醒一次，档位存
`.local/ctx-nudge.json`(路径可用 TOWER_CTX_NUDGE_FILE 覆盖，调用时读，不在 import 时钉死)。
fail-open：任何异常/解析失败/子进程超时一律静默放行(exit 0 无输出)。
stdin 是 UserPromptSubmit hook JSON(transcript_path/session_id)。
"""
import os
import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..")))  # 仓库根：import tower_app.features
from tower_app.features.web.core import fail_log  # noqa: E402
import json, os, subprocess, sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TIMEOUT = 5
THRESHOLD = 15
STEP = 5


def _state_path():
    return Path(os.environ.get("TOWER_CTX_NUDGE_FILE") or REPO / ".local" / "ctx-nudge.json")


def _load_state(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _pct_used(transcript_path):
    """跑 ctx.py 拿「上下文已用 N%」的 N；拿不到/超时/解析失败返回 None。"""
    if not transcript_path:
        return None
    try:
        r = subprocess.run(["python3", str(REPO / "bin/ctx.py"), "--file", transcript_path],
                            capture_output=True, text=True, timeout=TIMEOUT)
        if r.returncode != 0:
            return None
        import re
        m = re.search(r"上下文已用\s*(\d+)%", r.stdout)
        return int(m.group(1)) if m else None
    except Exception:
        fail_log.note()
        return None


def _emit(pct):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": f"上下文已用 {pct}%，过 15% 线：到下一个小节点先把在做的事和"
                              "待办落盘（调度台写 .local/hub-pending.md），再 /compact"}},
        ensure_ascii=False))


def main():
    try:
        data = json.load(sys.stdin)
        pct = _pct_used(data.get("transcript_path"))
        if pct is None or pct < THRESHOLD:
            return
        session = data.get("session_id") or ""
        tier = (pct // STEP) * STEP
        path = _state_path()
        state = _load_state(path)
        if state.get(session, 0) >= tier:
            return
        state[session] = tier
        _save_state(path, state)
        _emit(pct)
    except Exception:
        pass


if __name__ == "__main__":
    fail_log.watch()
    main()
