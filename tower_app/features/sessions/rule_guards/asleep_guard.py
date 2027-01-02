#!/usr/bin/env python3
"""asleep_guard.py — PreToolUse(SendMessage) hook：对方会话在 Tower 里休眠时，原生 SendMessage 送不到，改给会先叫醒它的发法。

按名字或 uds:…/<进程号>.sock 认；认不出就放行。只用标准库；任何异常静默放行（exit 0、无输出），不影响宿主。
"""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]


def snapshots():
    folder = Path(os.environ.get("TOWER_SLEEP_DIR") or ROOT / ".local/sleep") / "panes"
    return [json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("*.json")]


def match(to, snaps):
    """收件人是哪个睡着的会话；重名的不猜。"""
    pid = re.search(r"/(\d+)\.sock$", to)
    name = re.sub(r"\s*\[[0-9a-f]{4,}\]$", "", to).strip()
    hits = [s for s in snaps if s.get("runtime") == "claude" and (
        str(s.get("agent_pid")) == pid[1] if pid else name in (s.get("name"), re.sub(r"^#\S+\s+", "", str(s.get("name") or ""))))]
    return hits[0] if len(hits) == 1 else None


def awake(to):
    """有个醒着的会话就叫这个名字：是发给它的。"""
    for p in Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").glob("sessions/*.json"):
        try:
            one = json.loads(p.read_text(encoding="utf-8"))
            if one.get("name") == to:
                os.kill(int(one["pid"]), 0)
                return True
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return False


def main():
    try:
        data = json.load(sys.stdin)
        to = str((data.get("tool_input") or {}).get("to") or "")
        hit = match(to, snapshots()) if data.get("tool_name") == "SendMessage" and to and not awake(to) else None
    except Exception:  # noqa: BLE001 任何异常都不能挡住发消息
        return
    if hit:
        why = (f"「{hit.get('name')}」在 Tower 里休眠着，SendMessage 送不到。改用下面这条，会先叫醒它再送到：\n"
               f"python3 {ROOT}/bin/msg.py say {hit['pane_id']} \"<正文>\"\n只是想等它空下来的话不用等，它现在就闲着。")
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
