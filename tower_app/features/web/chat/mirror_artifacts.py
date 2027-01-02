"""会话产物归集：把这条会话的讲解页和对话里交付的文件/图片合成一张只读清单，给右栏「产物」页签和手机资料面板用。

零侵入：不改 Agent 协议，不新增任何可读路径。
- 讲解页：直接吃 mirror_panel 已算好的讲解页清单（key/url/title/old/unread/mt），旧版不进清单；
- 文件/图片：只认 AI 气泡里已渲染出来的卡片（session_files 的签名卡片、mirror_chat_img 的 /i/ 缩略图），
  链接原样沿用，不重新签名也不新开路径；文件元数据走 session_files.describe（同一套受限逐级打开）。
用户自己上传的附件在「你」的气泡里，不算 AI 产物。同一文件（真实路径相同）只留一条，讲解页优先（带阅读页和未读）。
每条：id / kind(doc|image|file) / title / url / reader_url / path / size / ext / mt / unread。"""
import html
import json
import os
import re
import socket
import time
from urllib.parse import quote, unquote, urlsplit

import tower_app.features.sessions.launch.mirror_open_with as open_with
import tower_app.features.web.chat.mirror_chat_img_roots as img_roots
import tower_app.features.web.core.mirror_docs as mirror_docs
from tower_app.features.web.chat import session_files

MAX_ITEMS = 60
AI_BUBBLE = '<div class="b ai'
CARD = re.compile(r'<div class="session-file">(?P<body>.*?)<a class="sf-share" '
                  r'href="(?P<url>/session-file/[0-9a-f]{64}/(?P<res>[^"?]+))\?share=1"', re.S)
FCARD = re.compile(r'<span class="fcard" data-path="([^"]+)" data-ext="([a-z0-9]+)"')
LABEL = re.compile(r'<img [^>]*alt="([^"]*)"|<b>([^<]*)</b>')
READER = re.compile(r'href="/docs/r\?doc=([^"&]+)"')
THUMB = re.compile(r'<a class="shot si" href="(/i/(?P<col>[a-z]{1,20})/(?P<rel>[^"?]+))"')
PRE_BLOCK = re.compile(r"<pre\b[^>]*>.*?</pre>", re.S | re.I)
ANCHOR_URL = re.compile(r'<a\b[^>]*href="(https?://[^"\s<>]+)"[^>]*>(.*?)</a>', re.S | re.I)
PLAIN_URL = re.compile(r'https?://[^\s<>"\'\)\]`，。；！？、）】》]+')
TAG_RE = re.compile(r"<[^>]+>")
LOCAL_HOST = re.compile(r"^(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]|[^/]+\.local|[^/]+\.trycloudflare\.com|[^/]+\.ts\.net)$", re.I)
LOOPBACK_HOST = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
NOISE_HOST = {"www.w3.org", "w3.org", "schemas.openxmlformats.org", "purl.org"}
_META = {}  # (讲解页 key, mt) -> (展示路径, 真实路径, 字节数)
_PORT_CACHE = {}  # (addr, port) -> (checked_at, alive)
PORT_TTL = 5.0


def tilde(path):
    """家目录收成 ~：清单里只放展示用路径，不露用户名。"""
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + "/") else path


def _doc_meta(key, mt):
    got = _META.get((key, mt))
    if got is None:
        col, _, rel = key.partition("/")
        real = mirror_docs.locate(col, rel)
        try:
            size = os.stat(real).st_size if real else None
        except OSError:
            size = None
        if len(_META) >= 512:
            _META.clear()
        got = _META[(key, mt)] = (tilde(real) if real else key, os.path.realpath(real) if real else key, size)
    return got


def reader_url(key):
    from tower_app.features.web.core import mirror_plugins
    return mirror_plugins.ask("docs.reader_url", key, default="", safe=True) or ""


def doc_items(docs):
    """讲解页清单 -> 产物条目（旧版不收）。"""
    out = []
    for d in docs or []:
        if d.get("old") or not d.get("key") or not d.get("url"):
            continue
        path, real, size = _doc_meta(d["key"], d.get("mt"))
        out.append({"id": "d:" + d["key"], "kind": "doc", "title": d.get("title") or d["key"], "url": d["url"],
                    "reader_url": reader_url(d["key"]), "path": path, "size": size, "ext": _ext(d["key"]),
                    "mt": d.get("mt") or 0, "unread": bool(d.get("unread")), "real": real})
    return out


def _ext(name):
    return os.path.splitext(name)[1].lstrip(".").lower()


def _card_item(m):
    body, res = m["body"], unquote(m["res"], errors="replace")
    meta = session_files.describe(res)
    if not meta:
        return None
    label = LABEL.search(body)
    name = html.unescape((label and (label[1] or label[2])) or "") or res.rsplit("/", 1)[-1]
    reader = READER.search(body)
    key = unquote(reader[1], errors="replace") if reader else ""
    if not key and _ext(name) in ("md", "html", "htm"):
        sp = mirror_docs.split(meta["path"])
        if sp and mirror_docs.locate(sp[0], sp[1]):
            key = f"{sp[0]}/{sp[1]}"
    image = "sf-photo" in body
    item = {"id": ("d:" + key) if key else "f:" + res, "kind": "doc" if key else "image" if image else "file", "title": name,
            "url": m["url"] + ("?preview=1" if image else ""), "reader_url": reader_url(key) if key else "",
            "path": tilde(meta["path"]), "size": meta["size"], "ext": _ext(name), "mt": meta["mt"],
            "unread": False, "real": os.path.realpath(meta["path"])}
    if key:  # 阅读页能直接看的讲解页：原文件地址给 /f/，不走签名下载
        col, _, rel = key.partition("/")
        item["url"] = f"/f/{col}/{quote(rel)}"
    return item


def _thumb_item(m):
    rel = unquote(m["rel"], errors="replace")
    real = img_roots.locate(m["col"], rel)
    try:
        st = os.stat(real) if real else None
    except OSError:
        st = None
    if st is None:
        return None
    name = os.path.basename(real)
    return {"id": f"i:{m['col']}/{rel}", "kind": "image", "title": name, "url": m.group(1), "reader_url": "",
            "path": tilde(real), "size": st.st_size, "ext": _ext(name), "mt": st.st_mtime, "unread": False, "real": real}


def _resolve_fcard(raw):
    p = os.path.expanduser(raw)
    if not p.startswith("/") or "\0" in p:
        return None
    real = os.path.realpath(p)
    if open_with.ext_of(p) not in open_with.FILE_EXTS or open_with.ext_of(real) not in open_with.FILE_EXTS or not os.path.isfile(real):
        return None
    return real


def _fcard_item(m):
    real = _resolve_fcard(html.unescape(m[1]))
    try:
        st = os.stat(real) if real else None
    except OSError:
        st = None
    if st is None:
        return None
    name, shown = os.path.basename(real), tilde(real)
    return {"id": "c:" + shown, "kind": "file", "title": name, "url": "", "reader_url": "",
            "path": shown, "size": st.st_size, "ext": open_with.ext_of(name), "mt": st.st_mtime, "unread": False, "real": real}


def locate(art_id):
    """产物 id（d:/f:/i:/c: 前缀）-> 白名单内的真实文件路径；不合法或不存在返回 None。"""
    if not isinstance(art_id, str) or ":" not in art_id or "\0" in art_id:
        return None
    prefix, _, rest = art_id.partition(":")
    if prefix == "d":
        col, _, rel = rest.partition("/")
        return mirror_docs.locate(col, rel)
    if prefix == "f":
        meta = session_files.describe(rest)
        return meta["path"] if meta else None
    if prefix == "i":
        col, _, rel = rest.partition("/")
        return img_roots.locate(col, rel)
    if prefix == "c":
        return _resolve_fcard(rest)
    return None


def _clean_url(raw):
    u = html.unescape(raw).strip().rstrip(".,;:!?`'\"])），。；！？、】》")
    try:
        p = urlsplit(u)
        p.port  # 端口写成占位符或越界时这里才抛，坏网址只跳过自己
    except ValueError:
        return None
    if p.scheme not in ("http", "https") or not p.hostname or len(u) > 400:
        return None
    if p.hostname.lower() in NOISE_HOST:
        return None
    return u, p


def _url_title(u, p, label=""):
    lbl = " ".join(TAG_RE.sub("", html.unescape(label)).split()).strip()
    if lbl and not lbl.startswith(("http://", "https://")) and len(lbl) <= 60:
        return lbl
    host = p.netloc
    tail = p.path if p.path and p.path != "/" else ""
    return (host + tail)[:80]


def _loopback_alive(p):
    """本机回环端口极快连通探测（50ms 超时 + 5s 缓存）；非回环网址直接放行。"""
    host = (p.hostname or "").lower()
    if host not in LOOPBACK_HOST:
        return True
    port = p.port or (443 if p.scheme == "https" else 80)
    addr = "::1" if host == "::1" else "127.0.0.1"
    now = time.monotonic()
    hit = _PORT_CACHE.get((addr, port))
    if hit and now - hit[0] < PORT_TTL:
        return hit[1]
    alive = False
    try:
        with socket.create_connection((addr, port), timeout=0.05):
            alive = True
    except OSError:
        alive = False
    if len(_PORT_CACHE) >= 128:
        _PORT_CACHE.clear()
    _PORT_CACHE[(addr, port)] = (now, alive)
    return alive


def _link_items(chunk, ord_base):
    """从单条 AI 气泡正文（剥掉多行代码块 <pre>）提取 http(s) 网址；本机已停端口自动隐藏。"""
    body = PRE_BLOCK.sub(" ", chunk)
    out, seen = [], set()
    for m in ANCHOR_URL.finditer(body):
        got = _clean_url(m[1])
        if not got:
            continue
        u, p = got
        norm = u.rstrip("/")
        if norm in seen or not _loopback_alive(p):
            continue
        seen.add(norm)
        local = bool(LOCAL_HOST.match(p.hostname or ""))
        out.append({"id": "u:" + u, "kind": "link", "title": _url_title(u, p, m[2]), "url": u, "reader_url": "",
                    "path": u, "size": None, "ext": "预览" if local else "URL", "mt": 0, "unread": False,
                    "real": "u:" + norm, "_ord": ord_base + len(out), "_local": local})
    plain = ANCHOR_URL.sub(" ", body)
    for m in PLAIN_URL.finditer(plain):
        got = _clean_url(m[0])
        if not got:
            continue
        u, p = got
        norm = u.rstrip("/")
        if norm in seen or not _loopback_alive(p):
            continue
        seen.add(norm)
        local = bool(LOCAL_HOST.match(p.hostname or ""))
        out.append({"id": "u:" + u, "kind": "link", "title": _url_title(u, p), "url": u, "reader_url": "",
                    "path": u, "size": None, "ext": "预览" if local else "URL", "mt": 0, "unread": False,
                    "real": "u:" + norm, "_ord": ord_base + len(out), "_local": local})
    return out


def file_items(bubbles):
    """AI 气泡里已渲染的文件/图片卡片与预览网址 -> 产物条目（按出现顺序，重复由 collect 去）。"""
    out = []
    for idx, item in enumerate(bubbles or []):
        chunk = item[1] if isinstance(item, (tuple, list)) and len(item) >= 2 else ""
        if not isinstance(chunk, str) or not chunk.startswith(AI_BUBBLE):
            continue
        if "session-file" in chunk:
            out += [x for x in (_card_item(m) for m in CARD.finditer(chunk)) if x]
        if 'class="fcard"' in chunk:
            out += [x for x in (_fcard_item(m) for m in FCARD.finditer(chunk)) if x]
        if 'class="shot si"' in chunk:
            out += [x for x in (_thumb_item(m) for m in THUMB.finditer(chunk)) if x]
        if "http://" in chunk or "https://" in chunk:
            out += _link_items(chunk, (idx + 1) * 1000)
    return out


def collect(docs, bubbles):
    """讲解页清单 + 气泡 -> 去重、按修改时间倒序（本地预览链接置顶靠前）、最多 MAX_ITEMS 条的产物清单。"""
    seen_id, seen_real, out = set(), set(), []
    # 链接保留最新气泡出现的序号（后面的覆盖前面的顺序），文件/讲解页保持讲解页优先
    raw = doc_items(docs) + file_items(bubbles)
    links = {}
    others = []
    for x in raw:
        if x["kind"] == "link":
            links[x["real"]] = x
        else:
            others.append(x)
    for x in others + list(links.values()):
        if x["id"] in seen_id or x["real"] in seen_real:
            continue
        seen_id.add(x["id"])
        seen_real.add(x["real"])
        out.append(x)
    out.sort(key=lambda x: (0 if x.get("_local") else 1 if x["kind"] != "link" else 2, -(x["mt"] or 0), -x.get("_ord", 0), x["id"]))
    return [{k: v for k, v in x.items() if k not in ("real", "_ord", "_local")} for x in out[:MAX_ITEMS]]


def box(arts):
    """首屏用：藏在资料面板里的 JSON 载体，前端 mount 时读，不用等第一轮 feed。"""
    data = html.escape(json.dumps(arts or [], ensure_ascii=False), quote=True)
    return f'<div id="artsrc" data-arts="{data}" hidden></div>'
