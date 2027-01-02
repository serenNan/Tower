"""mirror_hist.py — 网页输入框 ↑↓ 历史的数据：会话 transcript 里用户自己发的消息（最近 limit 条，相邻重复合并，最旧在前，已遮码）。"""
from tower_app.features.web.core.mirror_mask import display


def texts(ms, limit=50):
    """mirror_sessions.messages 的返回 -> 文字列表。只取 role=='me'，跳过其他会话发来的 peer。"""
    out = []
    for m in ms or []:
        if m[0] == "me" and m[2].strip() and (not out or out[-1] != m[2]):
            out.append(m[2])
    return [display(t) for t in out[-limit:]]
