"""context.py — 只读摘取当前会话最近几轮纯文本，供旁聊作背景参考；绝不写文件或触发主会话。"""
import tower_app.features.web.chat.mirror_sessions as sess

MAX_TURNS = 10
MAX_TURN_CHARS = 900
MAX_CHARS = 8000


def _clean(text, limit=MAX_TURN_CHARS):
    s = str(text or "").replace("\r\n", "\n").strip()
    if len(s) > limit:
        s = s[:limit].rstrip() + "…"
    return s


def _find_pane(pid):
    groups = sess.sessions(stale_ok=True) or []
    for _, panes in groups:
        for p in panes:
            if p.get("id") == pid:
                return p
    return None


def snapshot(pane_id):
    """读取 pane 最近几轮对话摘要；查不到或不可读返回空串。"""
    pid = str(pane_id or "").strip()
    if not pid:
        return ""
    pane = _find_pane(pid)
    if not pane:
        return ""
    path = sess.transcript_path(pane)
    if not path:
        return ""
    rows = sess.messages(path, limit=60)
    if not rows:
        return ""
    lines, total = [], 0
    for row in rows[-MAX_TURNS:]:
        role = row[0] if len(row) > 0 else ""
        text = _clean(row[2] if len(row) > 2 else "")
        if not text:
            continue
        who = "用户" if role == "me" else "助手" if role == "ai" else "同事"
        chunk = f"[{who}] {text}"
        if total + len(chunk) > MAX_CHARS:
            remain = MAX_CHARS - total
            if remain > 60:
                lines.append(chunk[:remain].rstrip() + "…")
            break
        lines.append(chunk)
        total += len(chunk) + 1
    return "\n".join(lines)
