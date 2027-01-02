"""guest_assets.py — 访客页的大块脚本/样式单独成文件，压缩、让浏览器长期存住；只走 /share/<token>/_a/<内容哈希>.css|js，令牌失效就取不到。
脚本一律改成文件（放在 body 末尾，不挡已经画出来的对话）；样式第一次随页面给，浏览器空闲时存下并记在 cookie 里，之后才换成文件，
这样第一次打开不用为样式多等一个来回。含访客 csrf 的块不外置。只放本进程为访客页生成过的内容，不碰主站的 /_a/。"""
import gzip
import hashlib
import re
import threading
from collections import OrderedDict

from tower_app.features.web.core import fail_log

MIN, KEEP = 4096, 64  # 小块留在页面里；最多记多少份（插件开关一次就多一套）
COOKIE = "sh_a"
CACHE = "private, max-age=31536000, immutable"
NAME = re.compile(r"/_a/([0-9a-f]{20}\.(?:css|js))")
TYPES = {"css": "text/css; charset=utf-8", "js": "text/javascript; charset=utf-8"}
_NAV_CSS = re.compile(r'[^{}<>]*\.tn(?: |:has\()a\[href=[^{}]*\{[^{}]*\}')
_STYLE, _SCRIPT = re.compile(r"<style>(.*?)</style>", re.S), re.compile(r"<script>(.*?)</script>", re.S)
_HAVE = re.compile(rf"(?:^|;\s*){COOKIE}=([0-9a-f.]{{8,200}})(?:;|$)")
_files, _clean, _mu = OrderedDict(), OrderedDict(), threading.Lock()


def reset():
    with _mu:
        _files.clear()
        _clean.clear()


def have(headers):
    """这台浏览器说它存过哪些样式（名字前 8 位）。"""
    m = _HAVE.search(headers.get("Cookie") or "")
    return set(m[1].split(".")) if m else set()


def _trim(box):
    while len(box) > KEEP:
        box.popitem(last=False)


def _put(body, ext):
    raw = body.encode()
    name = f"{hashlib.sha256(raw).hexdigest()[:20]}.{ext}"
    with _mu:
        if name in _files:
            _files.move_to_end(name)
            return name
    data = gzip.compress(raw, 6, mtime=0)
    with _mu:
        _files[name] = data
        _trim(_files)
    return name


def strip_nav(css):
    """去掉原生样式里的全局导航规则（带 /docs /steward 等站内路径名），访客页用不到；同一份样式只算一次。"""
    key = hashlib.sha256(css.encode()).digest()
    with _mu:
        if key in _clean:
            _clean.move_to_end(key)
            return _clean[key]
    out = _NAV_CSS.sub("", css)
    with _mu:
        _clean[key] = out
        _trim(_clean)
    return out


def split(doc, base, nonce, secret, known=()):
    """整页 HTML -> (换成文件引用的 HTML, 头部要加的东西)。脚本只动 body 里的；known 里有的样式才换成文件，没有的写进 meta 让页面空闲时去存。"""
    want, ahead = [], []

    def style(m):
        if len(m[1]) < MIN or secret in m[1]:
            return m[0]
        name = _put(m[1], "css")
        want.append(name)
        return f'<link rel="stylesheet" href="{base}/_a/{name}">' if name[:8] in known else m[0]

    def script(m):
        if len(m[1]) < MIN or secret in m[1]:
            return m[0]
        src = f"{base}/_a/{_put(m[1], 'js')}"
        ahead.append(f'<link rel="preload" as="script" nonce="{nonce}" href="{src}">')
        return f'<script src="{src}"></script>'
    head, mark, body = doc.partition("<body")
    if not mark:
        return doc, ""
    head, body = _STYLE.sub(style, head), _SCRIPT.sub(script, body)
    missing = [n for n in want if n[:8] not in known]
    note = f'<meta name="share-keep" content="{" ".join(want)}">' if missing else ""
    return head + mark + body, note + "".join(ahead)


def serve(h, send, sub, remake):
    """GET /share/<token>/_a/<名字>。服务刚重启、手上还是空的时，先补做一遍页面再找；仍没有就是 404，由页面提示重新加载。"""
    m = NAME.fullmatch(sub)
    if m and not _files:
        try:
            remake()
        except Exception:  # noqa: BLE001 补做不成就当没有，页面会提示重新加载
            fail_log.note("访客页资源补做失败")
    data = _files.get(m[1]) if m else None
    if data is None:
        return send(h, 404, "not found", "text/plain; charset=utf-8")
    extra = [("Cache-Control", CACHE), ("Vary", "Accept-Encoding")]
    if "gzip" in (h.headers.get("Accept-Encoding") or ""):
        extra.append(("Content-Encoding", "gzip"))
    else:
        data = gzip.decompress(data)
    return send(h, 200, data, TYPES[m[1].rsplit(".", 1)[1]], extra=extra)
