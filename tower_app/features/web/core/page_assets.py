"""page_assets.py — 整页里每次都一样的大块样式/脚本单独成文件，浏览器存住就不再重下。
各页面照旧写内联；mirror_server 出口统一调 cut()，把达到门槛的 <style>/<script> 原位换成按内容取名的 /_a/<哈希>.css|js。
只换这台浏览器已经存过的（页面空闲时自己存、记在 cookie 里）：没存过的照旧内联，所以第一次打开和以前一样快，
改了哪块也只有那块重下一次。内容一变名字就变，文件可以长期缓存；落在 .local/page-assets/，重启后也还取得到。
块里带本次令牌、带 type/src 等其它属性的不动；存过的文件万一没取到，页面自己换回内联版重开一次。
关掉：.local/tower.env 写 TOWER_PAGE_ASSETS=0，马上生效、不用重启。"""
import gzip
import hashlib
import os
import re
import threading
import time
import zlib
from pathlib import Path

import tower_app.features.web.core.mirror_docs as docs
from tower_app import local_config
from tower_app.features.web.core import fail_log, safe_save
from tower_app.features.web.core.mirror_plugins import PAGES, SUBPAGES
from tower_app.features.web.core.page_assets_guard import COOKIE, SETTLE, guard

PREFIX = "/_a/"
MIN = 4096  # 小于它的留在页面里：再小省不了多少，记录却要变长
BUDGET = 400  # 一次运行最多新建几个文件：万一哪块内容每次都变，不至于越积越多
KEEP, LIMIT = 7 * 86400, 100 * 1024 * 1024  # 多久没用就删、总共最多占多少
CACHE = "private, max-age=31536000, immutable"
KINDS = {"style": "css", "script": "js"}
TYPES = {"css": "text/css; charset=utf-8", "js": "text/javascript; charset=utf-8"}
_PAGE = re.compile(r"/(?:|s|b|docs|docs/r|todo|quota|ledger"
                   r"|s/[^/]+|s/[^/]+/a/[^/]+" + "".join("|" + page[1:] for page in (*PAGES, *SUBPAGES)) + ")")
_OPEN = re.compile(r'<(style|script)((?: id="[^"<>]*")?(?: data-csrf="[^"<>]*")?)(>|(?=\s))')
_NAME = re.compile(r"([0-9a-f]{20})\.(css|js)")
_HAVE = re.compile(rf"(?:^|;\s*){COOKIE}=([0-9a-f.]{{8,900}})(?:;|$)")
_lock, _mem, _state = threading.Lock(), {}, {"made": 0, "pruned": None}


def folder():
    return Path(os.environ.get("TOWER_PAGE_ASSETS_DIR") or docs.main_repo() / ".local" / "page-assets")


def reset():
    """清空进程内的记录（测试模拟重启用）。"""
    _mem.clear()
    _state.update(made=0, pruned=None)


def have(headers):
    """这台浏览器说它存过哪些文件（名字前 8 位）。"""
    m = _HAVE.search(headers.get("Cookie") or "")
    return set(m[1].split(".")) if m else set()


def reloading(headers):
    """苹果内核里脚本触发的刷新：它会把引用的文件逐个重下，不如整页给一次。Chromium 刷新照用存好的。"""
    return "max-age=0" in (headers.get("Cache-Control") or "") and "Chrome/" not in (headers.get("User-Agent") or "")


def cut(text, path, secret, have=(), inline=False):
    """整页 HTML -> have 里有的大块换成文件引用，没有的留着并告诉页面空闲时去存；不该动的原样返回。
    inline：这次全部留在页面里（存过的不用再存）。"""
    if not isinstance(text, str) or not _PAGE.fullmatch(path) or "</head>" not in text or local_config.get("TOWER_PAGE_ASSETS", "1") == "0":
        return text
    out, last, pos, link, missing = [], 0, 0, None, []
    while m := _OPEN.search(text, pos):
        kind, attrs = m[1], m[2]
        close = f"</{kind}>"
        end = text.find(close, m.end())
        if end < 0:
            break
        if text.rfind("<", pos, m.start()) > text.rfind(">", pos, m.start()):  # 在别的标签的属性值里，不是真的块
            pos = m.end()
            continue
        pos = end + len(close)
        body = text[m.end():end]
        if m[3] != ">" or len(body) < MIN or (secret and secret in body):
            continue
        name = _put(body, KINDS[kind])
        if not name:
            continue
        if name[:8] not in have:
            missing.append(PREFIX + name)
        if inline or name[:8] not in have:
            continue
        out.append(text[last:m.start()])
        if kind == "style":
            link = len(out)
            out.append(f'<link rel="stylesheet"{attrs} href="{PREFIX}{name}">')
        else:
            out.append(f'<script{attrs} src="{PREFIX}{name}"></script>')
        last = pos
    if not out and not missing:
        return text
    if link is not None:
        out[link] += SETTLE
    out.append(text[last:])
    return re.sub(r"<head\b[^>]*>", lambda m: m[0] + guard(missing), "".join(out), count=1)


def _put(body, ext):
    """存一块，返回文件名；存不下返回 None，那块就留在页面里。"""
    raw = body.encode()
    name = f"{hashlib.sha256(raw).hexdigest()[:20]}.{ext}"
    if name in _mem:
        return name
    with _lock:
        if name in _mem:
            return name
        fresh = False
        try:
            target = folder() / name
            if not target.exists():
                if _state["made"] >= BUDGET:
                    if _state["made"] == BUDGET:
                        print(f"这次运行已新建 {BUDGET} 个页面文件，之后没见过的块留在页面里", flush=True)
                        _state["made"] += 1
                    return None
                fresh = True
            data = gzip.compress(raw, 6, mtime=0)
            safe_save.write(target, data)
        except OSError:
            fail_log.note("页面文件存不下，改回内联")
            return None
        _mem[name] = data
        _state["made"] += fresh
        if _state["pruned"] is None or time.monotonic() - _state["pruned"] > 86400:
            _state["pruned"] = time.monotonic()
            try:
                prune()
            except OSError:
                fail_log.note("清旧页面文件失败")
    return name


def get(path):
    """/_a/<名字> -> (gzip 过的内容, 类型)；没有或已损坏返回 None。"""
    m = _NAME.fullmatch(path.removeprefix(PREFIX))
    if not m:
        return None
    data = _mem.get(m[0])
    if data is None:
        try:
            data = (folder() / m[0]).read_bytes()
            if hashlib.sha256(gzip.decompress(data)).hexdigest()[:20] != m[1]:
                return None
        except (OSError, EOFError, zlib.error):  # 没有这个文件 / 没写完整 / 内容坏了
            return None
        _mem[m[0]] = data
    return data, TYPES[m[2]]


def prune():
    """删掉很久没用的旧版本；这次运行用过的、不是本模块写的都不动。"""
    rows = []
    for p in folder().iterdir():
        if _NAME.fullmatch(p.name) and p.name not in _mem:
            st = p.stat()
            rows.append((st.st_mtime, st.st_size, p))
    total, now = 0, time.time()
    for mtime, size, p in sorted(rows, reverse=True):
        total += size
        if now - mtime > KEEP or total > LIMIT:
            p.unlink(missing_ok=True)


def reply(handler, path):
    """回一个文件；取不到回 404（不缓存），由页面自己退回内联版。"""
    found = get(path)
    if not found:
        return handler.reply(404, "not found", "text/plain; charset=utf-8")
    data, kind = found
    extra = [("Cache-Control", CACHE), ("Vary", "Accept-Encoding")]
    if "gzip" in (handler.headers.get("Accept-Encoding") or ""):
        extra.append(("Content-Encoding", "gzip"))
    else:
        data = gzip.decompress(data)
    return handler.reply(200, data, kind, extra=extra)
