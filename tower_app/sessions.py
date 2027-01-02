"""会话发现：claude agents / herdr agent 子进程，聚合成会话行（status.py 用）。"""
import json, os, subprocess
from tower_app.features.web.core import fail_log
from tower_app import term
from tower_app.transcript import last_activity

CLAUDE = os.path.expanduser("~/.local/bin/claude")
HERDR = os.path.expanduser("~/.local/bin/herdr")


def herdr_agents():
    """herdr 的 pane 视角，按 claude sessionId 索引。herdr 没跑就返回空。"""
    if not os.path.exists(HERDR):
        return {}
    try:
        p = term._hd("agent", "list", timeout=10)          # 走同一把锁，别跟镜像抢
        rows = (json.loads(p.stdout).get("result") or {}).get("agents") or []
    except Exception:
        fail_log.note()
        return {}
    out = {}
    for a in rows:
        sid = ((a.get("agent_session") or {}).get("value") or "")
        if sid:
            out[sid] = {"pane": a.get("pane_id"), "tab": a.get("tab_id"),
                        "ws": a.get("workspace_id"), "runtime": a.get("agent"),
                        "hstate": a.get("agent_status"), "focused": a.get("focused"),
                        "fg_cwd": a.get("foreground_cwd") or a.get("cwd"),
                        "label": a.get("label") or a.get("name") or "",
                        "title": a.get("terminal_title_stripped") or ""}
    return out


def sessions():
    out = subprocess.run([CLAUDE, "agents", "--json", "--all"],
                         capture_output=True, text=True, timeout=30).stdout
    rows = json.loads(out or "[]")
    hd = herdr_agents()
    seen = set()
    for r in rows:
        sid = r["sessionId"]
        seen.add(sid)
        r["activity"], r["activityAt"] = last_activity(sid)
        r["state"] = r.get("state") or r.get("status") or "unknown"
        if sid in hd:
            h = hd[sid]
            r.update(pane=h["pane"], ws=h["ws"], runtime=h["runtime"], focused=h["focused"])
            r["cwd"] = h["fg_cwd"] or r["cwd"]          # 前台目录才是真的
            if h["hstate"] in ("working", "blocked"):    # herdr 盯 TUI，状态更准
                r["state"] = h["hstate"]
    # herdr 看得见但 claude agents 看不见的（codex 等其它 runtime）
    for sid, h in hd.items():
        if sid in seen:
            continue
        rows.append({"sessionId": sid, "cwd": h["fg_cwd"], "name": h["label"] or h["title"],
                     "kind": "pane", "state": h["hstate"] or "unknown",
                     "pane": h["pane"], "ws": h["ws"], "runtime": h["runtime"],
                     "focused": h["focused"], "activity": "", "activityAt": 0,
                     "startedAt": 0})
    return rows
