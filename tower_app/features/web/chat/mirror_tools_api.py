"""mirror_tools_api.py — 对话页的按需数据：GET /s/<pane>/todo、/s/<pane>/diff、/s/<pane>/diff/<n>（只读，文字已过 mask）。
任务清单和文件改动也随 /m 的 todo / chg 字段一起长轮询更新；点开改动面板和单文件 diff 时才取这里的完整数据。"""
import json, re
from urllib.parse import unquote

import tower_app.features.web.chat.mirror_sessions as sess
from tower_app.features.web.core.mirror_transcript import transcript_path
from tower_app.features.web.core.mirror_session_id import URL_RE

RX = re.compile(rf"^/s/({URL_RE})/(todo|diff(?:/\d{{1,3}})?)$")
JSON = "application/json"


def match(path):
    """请求路径 -> (pane id, "todo"|"diff", 序号或 None)；不是这几条路由返回 None。"""
    m = RX.match(path)
    kind, _, n = m.group(2).partition("/") if m else ("", "", "")
    return (unquote(m.group(1)), kind, int(n) if n else None) if m else None


def get(pane, kind, n):
    """-> (状态码, 正文, content-type)。/diff 列表不带 hunks（省流量），/diff/<n> 才带。"""
    if pane and not pane.get("sid"):
        return 409, json.dumps({"error": "会话 ID 未就绪"}, ensure_ascii=False), JSON
    path = transcript_path(pane) if pane else None
    if pane and not path:  # 会话还没落盘 transcript：不是服务出错，回 409 让前端稍后重试
        return 409, json.dumps({"error": "会话记录未就绪"}, ensure_ascii=False), JSON
    ms = sess._messages(path, 80) if pane else None
    ov = getattr(ms, "ov", None)
    if ov is None:
        return 404, "not found", "text/plain; charset=utf-8"
    if kind == "todo":
        return 200, json.dumps(ov["todo"] or {"items": [], "done": 0, "total": 0, "cur": "", "partial": False}), JSON
    fs = ov["files"]
    if n is None:
        return 200, json.dumps({"files": [{k: v for k, v in f.items() if k != "hunks"} for f in fs], "add": ov["add"], "del": ov["del"]}), JSON
    return (200, json.dumps(fs[n]), JSON) if n < len(fs) else (404, "not found", "text/plain; charset=utf-8")
