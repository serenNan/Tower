"""mirror_input_api.py — 输入框按需数据：GET /s/<pane>/slash（/ 指令清单）、/s/<pane>/hist（↑↓ 历史）、/s/<pane>/mode（权限模式，读屏）。只读，内容已过 mask。"""
import json, re
from urllib.parse import unquote

import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_hist as mirror_hist
import tower_app.features.web.chat.mirror_mode as mirror_mode
import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.core.mirror_transcript import transcript_path
from tower_app.features.web.core.mirror_session_id import URL_RE

RX = re.compile(rf"^/s/({URL_RE})/(slash|hist|mode)$")
JSON = "application/json"


def match(path):
    """请求路径 -> (pane id, "slash"|"hist"|"mode")；不是这两条路由返回 None。"""
    m = RX.match(path)
    return (unquote(m.group(1)), m.group(2)) if m else None


def get(pane, kind):
    """-> (状态码, 正文, content-type)；pane 不存在 404。"""
    if not pane:
        return 404, "not found", "text/plain; charset=utf-8"
    if pane.get("source") == "desktop" and kind in ("slash", "mode"):
        res = ai.call(pane, "desktop_input", pane, kind)
        if res is None:
            return 403, ai.no_stop(pane) if ai.lost(pane) else "不支持此操作", "text/plain; charset=utf-8"
        code, body = res
        return code, json.dumps(body, ensure_ascii=False) if isinstance(body, dict) else body, JSON if isinstance(body, dict) else "text/plain; charset=utf-8"
    if kind == "mode":
        m = mirror_mode.read(pane) if ai.can(pane, "mode") else None
        return 200, json.dumps(m or {"mode": None, "label": None}, ensure_ascii=False), JSON
    if kind == "slash":
        if ai.can(pane, "slash"):
            return 200, json.dumps(ai.call(pane, "slash", pane), ensure_ascii=False), JSON
        return 200, json.dumps({"items": [], "danger": []}), JSON
    path = transcript_path(pane)
    ms = sess.messages(path, 200) if path else None
    return 200, json.dumps({"h": mirror_hist.texts(ms)}, ensure_ascii=False), JSON
