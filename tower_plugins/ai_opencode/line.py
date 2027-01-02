#!/usr/bin/env python3
"""ctx_opencode.py — OpenCode 会话的状态行,ctx.py 里给了真实 sid 就分派到这里。

OpenCode 没有 Claude 那样的 transcript jsonl,消息在只读 SQLite 里,读法与口径统一由
tower_app/features/sessions/runtimes/mirror_opencode.card 提供(模型名、思考档位、窗口、已用)。
这里只负责把 card 拼成和 Claude 同形的 `🤖 模型  🧠 effort  📁 文件夹  ⚡ 上下文%` 一行:
OpenCode 没有 5h/周额度,所以不吐 📅;任何一段取不到就省掉,不猜。
"""
import os
from tower_app.features.web.core import fail_log

WARN_LEFT = 15


def _folder(cwd):
    if not cwd:
        return None
    return os.path.basename(cwd.rstrip("/")) or None


def _card(sid):
    """走 mirror_opencode 的只读适配。"""
    import tower_plugins.ai_opencode.records as oc

    return oc.card({"agent": "opencode"}, oc.PREFIX + sid) or {}


def opencode_status(sid, cwd, warn_left=WARN_LEFT):
    """真实 session id + cwd -> 状态行纯文本。读不到给空串,不抛异常。"""
    try:
        card = _card(sid)
    except Exception:
        fail_log.note()
        return ""
    pct = card.get("pct")
    segs = [("🤖", card.get("model")), ("🧠", card.get("effort")), ("📁", _folder(cwd)),
            ("⚡", None if pct is None else f"{pct}%")]
    body = "  ".join(f"{icon} {v}" for icon, v in segs if v)
    low = isinstance(pct, (int, float)) and 100 - pct <= warn_left
    return ("🔴 " if low and body else "") + body
