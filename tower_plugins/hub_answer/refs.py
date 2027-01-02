"""refs.py — 一条问题带着哪些能点开看的东西：讲解页、预览页、文件、图片、网址。

识别和放行全沿用会话页那套（气泡渲染 + 产物归集）：会话里点得开的这里才有，不新开任何可读路径。
写在某条问题和它说明里的跟着那条走；正文里的放在最后一条的 also。"""
import os
import re
import time
from urllib.parse import parse_qs, quote, unquote, urlsplit

from tower_app.features.web.chat import mirror_artifacts as arts
from tower_app.features.web.chat import mirror_bubbles
from tower_app.features.web.core import mirror_docs
from tower_app.features.web.core.mirror_mask import mask

EACH = 6  # 一条问题最多放几个，再多去原会话看
TTL = 60  # 文件会新出、会删，网址的端口会停：隔一会儿重认
FIELDS = ("id", "kind", "title", "url", "reader_url", "ext")
_LOCAL = re.compile(r"(?<![\w/.~-])\.local/[^\s`\"'<>()，。；、]+")
_START = re.compile(r"(?<![\w/.~-])(?:~/|/)")
_PAGE_END = re.compile(r"\.(?:md|html?)(?![\w.])", re.I)
_LINK = re.compile(r"\[([^\]\n]*)\]\(([^)\n]*)\)")
# 整行只是「预览：某某」才省；「省地方：某某」「不要用旧版：某某」这种话里有意思，留着
_BARE = re.compile(r"(?:(?:可交互)?(?:预览|讲解页|文件|截图|图片|链接|网址|地址|文档|附件)(?:页|图|链接|地址)?\s*[：:])?\s*(?:《[^》]*》[\s、，,。]*)+")
_seen = {}  # (会话, 文字) -> (何时认的, 认出来的)


def _expand(text, cwd):
    """`.local/…` 这种相对写法补成完整路径；那里没有这个文件就不动。"""
    cwd, main = str(cwd or ""), str(mirror_docs.main_repo())
    roots = [r for r in (cwd, cwd.split("/.claude/worktrees/")[0], main if (cwd + "/").startswith(main + "/") else "") if r]  # 别的项目不拿 Tower 的同名文件顶

    def full(m):
        return next((p for p in (os.path.join(r, m[0]) for r in roots) if os.path.isfile(p)), m[0])
    return _LOCAL.sub(full, text)


def _chunks(text):
    """气泡渲染只画前面 CUT 个字：长的按行分几段认，不从路径中间切开。"""
    out, size = [[]], 0
    for line in text.split("\n"):
        if size + len(line) >= mirror_bubbles.CUT and out[-1]:
            out.append([])
            size = 0
        out[-1].append(line)
        size += len(line) + 1
    return ["\n".join(x) for x in out]


def _page(key, real, raw):
    col, _, rel = key.partition("/")
    return {"id": "d:" + key, "kind": "doc", "title": os.path.basename(real), "url": f"/f/{col}/{quote(rel)}", "reader_url": arts.reader_url(key),
            "ext": os.path.splitext(real)[1].lstrip("."), "real": os.path.realpath(real), "raw": raw}


def _pages(text):
    """文字里写着的讲解页。产物归集只认 Tower 自己目录里的，别的栏目（各项目的交付目录）在这里补；放不放行仍由 mirror_docs 定。"""
    out, tries = [], 0
    for line in text.split("\n"):
        for m in _START.finditer(line):
            tail = line[m.start():m.start() + 1024]
            for end in reversed([x.end() for x in _PAGE_END.finditer(tail)]):  # 文件名里可以有空格：先试最长的
                tries += 1
                if tries > 200:
                    return out
                raw = tail[:end]
                at = mirror_docs.split(os.path.expanduser(raw))
                real = mirror_docs.locate(*at) if at else None
                if real:
                    out.append(_page("/".join(at), real, raw))
                    break
    return out


def _own_page(item):
    """链接指的是 Tower 自己的讲解页：换成站内条目，手机上才点得开。"""
    u = urlsplit(item["url"])
    if (u.hostname or "").lower() not in arts.LOOPBACK_HOST:
        return item
    key = unquote(u.path[3:]) if u.path.startswith("/f/") else (parse_qs(u.query).get("doc") or [""])[0] if u.path == "/docs/r" else ""
    col, _, rel = key.partition("/")
    real = mirror_docs.locate(col, rel) if rel else None
    if not real:
        return item
    return _page(key, real, item["url"])


def find(text, pane):
    """一段文字里能点开的 -> 条目（含 real / raw，给去重和收拾文字用）。"""
    key = pane["id"], text
    hit = _seen.get(key)
    if hit and 0 <= time.monotonic() - hit[0] < TTL:
        return hit[1]
    full, got, has = _expand(text, pane.get("cwd")), [], set()
    if "/" in full:
        bubbles = [mirror_bubbles._bubble("ai", "", chunk, pane=pane["id"]) for chunk in _chunks(full)]
        for item in _pages(full) + [_own_page(x) for x in arts.file_items(bubbles)]:
            if item["real"] not in has:
                has.add(item["real"])
                got.append(item)
    if len(_seen) > 300:
        _seen.clear()
    _seen[key] = time.monotonic(), got
    return got


def _public(item):
    title = os.path.splitext(item["title"])[0] if item["kind"] == "doc" else item["title"]
    return {**{k: item[k] for k in FIELDS}, "title": mask(title)}


def _spellings(item):
    real = item.get("raw") or ("" if item["real"].startswith("u:") else item["real"])
    return [s for s in {real, item["url"] if item["kind"] == "link" else "", arts.tilde(item["real"])} if len(s) > 3]


def tidy(note, items, pane):
    """说明里已经做成小卡的路径、网址换成《标题》；整行就是「预览：某某」的不再列一遍。"""
    known = {s for i in items for s in _spellings(i)}
    out = _LINK.sub(lambda m: m[1] if m[2].strip("<> ") in known else m[0], _expand(note, pane.get("cwd")))
    for s, title in sorted(((s, _public(i)["title"]) for i in items for s in _spellings(i)), key=lambda x: -len(x[0])):
        out = out.replace(f"`{s}`", s).replace(s, f"《{title}》")
    return note if out == note else "" if _BARE.fullmatch(out.strip()) else out.strip()


def attach(asks, parts, body, pane):
    """asks 是要给页面的问题，parts 是每条的原文 (条目, [说明])，body 是 AWAITING 前面的正文。就地补 refs / also，并收拾说明。"""
    used = set()
    for ask, (item, notes) in zip(asks, parts):
        items = find("\n".join([item, *notes]), pane)
        used |= {i["real"] for i in items}
        ask["notes"] = [x for x in (mask(tidy(n, items[:EACH], pane)) for n in notes) if x] if items else ask["notes"]
        ask["refs"] = [_public(i) for i in items[:EACH]]
        if len(items) > EACH:
            ask["left"] = len(items) - EACH
    rest = [i for i in find(body, pane) if i["real"] not in used] if asks and body else []
    rest.sort(key=lambda i: ("doc", "image", "file", "link").index(i["kind"]))  # 网址最容易只是顺口一提，放最后
    if rest:
        asks[-1]["also"] = [_public(i) for i in rest[:EACH]]
        if len(rest) > EACH:
            asks[-1]["more"] = len(rest) - EACH
