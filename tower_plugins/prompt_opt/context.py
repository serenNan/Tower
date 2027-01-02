"""context.py — 只读采集当前会话的项目背景（项目名 + 最近几轮对话），供指令润色消歧。"""
from pathlib import Path

import tower_app.features.web.chat.mirror_sessions as sess

MAX_TURNS = 6
MAX_TURN_CHARS = 450
MAX_TURNS_CHARS = 1800


def _find_pane(pid, groups):
    for group_name, panes in groups:
        for pane in panes:
            if pane.get("id") == pid:
                return pane, str(group_name or "")
    return None, ""


def _resolve_repo_root(cwd_str):
    if not cwd_str:
        return None, ""
    raw = str(cwd_str).strip()
    if not raw:
        return None, ""
    main_part = raw.split("/.local/worktrees/")[0].split("/.claude/worktrees/")[0]
    p = Path(main_part).expanduser()
    return p, p.name


def _clip(text, limit):
    """太长就留头留尾：要用户选什么，多半写在末尾。"""
    s = str(text or "").replace("\r\n", "\n").strip()
    if len(s) <= limit:
        return s
    tail = limit * 2 // 5
    return s[:limit - tail].rstrip() + "\n…\n" + s[-tail:].lstrip()


def _recent_turns(pane):
    """最近几轮，从新到旧装，装不下的是旧的。"""
    path = sess.transcript_path(pane)
    rows = sess.messages(path, limit=60) if path else None
    lines, total = [], 0
    for row in reversed((rows or [])[-MAX_TURNS:]):
        text = _clip(row[2] if len(row) > 2 else "", MAX_TURN_CHARS)
        if not text:
            continue
        who = {"me": "用户", "ai": "助手"}.get(row[0], "同事")
        chunk = f"[{who}] {text}"
        if lines and total + len(chunk) > MAX_TURNS_CHARS:
            break
        lines.append(chunk)
        total += len(chunk) + 1
    return "\n".join(reversed(lines))


def collect(pane_id):
    """采集当前会话只读背景 -> {meta, context_text, sources}。"""
    pid = str(pane_id or "").strip()
    if not pid:
        return {"meta": {}, "context_text": "", "sources": []}
    groups = sess.sessions(stale_ok=True) or []
    pane, group_name = _find_pane(pid, groups)
    if not pane:
        return {"meta": {}, "context_text": "", "sources": []}

    cwd_str = str(pane.get("cwd") or "").strip()
    main_root, repo_name = _resolve_repo_root(cwd_str)
    meta = {
        "pane": pid,
        "agent": str(pane.get("agent") or "").strip(),
        "cat": str(pane.get("cat") or "").strip(),
        "hub": str(pane.get("hub") or "").strip(),
        "company": str(pane.get("company") or "").strip(),
        "line_root": str(pane.get("line_root") or "").strip(),
        "group": group_name,
        "repo_name": repo_name,
        "cwd": cwd_str,
        "sessions": [str(p.get("name") or "") for _, panes in groups for p in panes],
    }

    sections, sources = [], []
    header_bits = []
    if repo_name:
        header_bits.append(f"当前项目：{repo_name}")
    if meta["company"] and meta["company"] != repo_name:
        header_bits.append(f"归属分组：{meta['company']}")
    if meta["agent"]:
        header_bits.append(f"对话工具：{meta['agent']}")
    if header_bits:
        sections.append("；".join(header_bits))

    if repo_name:
        sources.append(f"项目名({repo_name})")

    turns = _recent_turns(pane)
    if turns:
        sections.append(f"### 最近对话\n{turns}")
        sources.append("近期对话")

    return {"meta": meta, "context_text": "\n\n".join(sections), "sources": sources}
