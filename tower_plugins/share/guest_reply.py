"""guest_reply.py — 访客侧所有响应的唯一出口：自带安全头、文字类压缩，不经主站 Handler.reply（不会带上主站注入的东西）。"""
import gzip
import json
import re

_TEXTY = re.compile(r"text/(?:html|css|plain|javascript)|application/json")


def reply(h, code, body, ctype="application/json; charset=utf-8", csp="default-src 'none'", extra=()):
    data = body.encode() if isinstance(body, str) else body
    extra = list(extra)
    if code == 200 and len(data) > 1024 and _TEXTY.match(ctype) and "gzip" in (h.headers.get("Accept-Encoding") or "") \
            and not any(k.lower() == "content-encoding" for k, _ in extra):
        data = gzip.compress(data, 5, mtime=0)
        extra += [("Content-Encoding", "gzip"), ("Vary", "Accept-Encoding")]
    h.send_response(code)
    hdr = {"Content-Type": ctype, "Content-Length": str(len(data)), "Content-Security-Policy": csp, "X-Content-Type-Options": "nosniff",
           "Referrer-Policy": "no-referrer", "Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow"}
    hdr.update(dict(extra))
    for k, v in hdr.items():
        h.send_header(k, v)
    h.end_headers()
    if h.command != "HEAD":
        try:
            h.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):  # 访客关页面时长轮询断开属正常
            pass


def reply_json(h, code, obj, extra=()):
    reply(h, code, json.dumps(obj, ensure_ascii=False), extra=extra)
