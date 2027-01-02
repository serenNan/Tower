"""同一会话内公开内容的GET参数边界。"""
import json
import re
from urllib.parse import parse_qs, unquote, urlsplit

import tower_app.features.web.chat.mirror_content as mirror_content
from tower_app.features.web.core.mirror_session_id import URL_RE

RX = re.compile(rf"^/s/({URL_RE})/content$")


def match(path):
    m = RX.fullmatch(path)
    return unquote(m[1]) if m else None


def get(pane, url):
    q = parse_qs(urlsplit(url).query, keep_blank_values=True)
    if set(q) - {"kind", "ref", "cursor"} or any(len(v) != 1 for v in q.values()):
        code, out = 400, {"error": "内容参数无效"}
    else:
        code, out = mirror_content.get(pane, q.get("kind", [""])[0], q.get("ref", [""])[0], q.get("cursor", [None])[0])
    return code, json.dumps(out, ensure_ascii=False), "application/json"
