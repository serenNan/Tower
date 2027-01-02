"""mirror_chat_img.py — 把消息里指向可读根的本地图片路径渲成缩略图（点击复用现有 #lb 全屏看大图）。

「哪些根可读」与统一校验都在 mirror_chat_img_roots（docs 栏目根 + worktree 来源 + 手机上传目录 + 机器本地产物根
tmp/vartmp/usertmp）；这里只负责挑文本里的路径、拼 /i/<根名>/<相对路径> 链接、按需读字节。
根外、不存在、非图片、路径越界（临时根另查属主）的一律原样留成纯文本；GET 时按同一套规则重定位再读字节，
不通过回 404，超 20MB 回 413。缩略图沿用 .shot 类（见 mirror_ui_kit），点击由 mirror_ui_ctl 打开 #lb。
"""
import html
import os
import re
from urllib.parse import unquote

import tower_app.features.web.chat.mirror_chat_img_roots as roots
import tower_app.features.web.chat.mirror_img_size as mirror_img_size
import tower_app.features.web.core.mirror_docs as docs
from tower_app.features.web.core import small_img
from tower_app.features.web.core.mirror_html_scan import CODE, PARTS

EXTS = roots.EXTS
MAX = roots.MAX
TEXT = "text/plain; charset=utf-8"
ROUTE = re.compile(r"/i/([a-z]{1,20})/(.+)")
HINT = re.compile(r"\.(?:png|jpe?g|webp|gif)(?![\w.])", re.I)  # 整段里一个图片后缀都没有就不必往下找
START = re.compile(r"(?<![\w/])~?/")
END = re.compile(r"\.(?:png|jpe?g|webp|gif)(?![\w.])", re.I)
MAXPATH = 512  # 单个候选路径文本上限（超长就当不是路径）
TRIES = 200  # 每个文本段的路径尝试上限：奇形怪状的长段落不能把渲染卡住，超出部分老实当纯文本

# 缩略图跟文字同流（.shot 本身是 block，段内会换行），多张并排靠 inline-block + 换行
CSS = """.in .shot.si{display:inline-block;vertical-align:top;margin:6px 8px 0 0;max-width:min(100%,320px)}
.in .shot.si img{--mh:200px}"""


def _is_img(path):
    return os.path.splitext(path)[1].lower() in EXTS


def _resolve(col, rel):
    """根名 + 相对路径 -> 真实图片路径；根不存在、不在根内、不是图片、属主不符都返回 None。"""
    return roots.locate(col, rel)


def _url(col, rel):
    return roots.url(col, rel)


def _real(text):
    """路径文本 -> (页面链接, 真实路径)；不在任何可读根内、文件不存在、后缀不是图片都返回 None。"""
    p = os.path.expanduser(html.unescape(text))
    if not p.startswith("/") or "\0" in p or not _is_img(p):
        return None
    s = roots.split(p)  # 可读根注册表（栏目根 / worktree / 上传 / 临时目录）；不在这里就没有入口
    if not s:
        return None
    real = roots.locate(*s)
    return (_url(*s), real) if real == os.path.realpath(p) else None


CAP = re.compile(r"^[（(]([^（）()\n<>]{1,36})[）)]")


def _shot(url, real, cap=""):
    a, name = html.escape(url, quote=True), os.path.basename(real)
    try:
        with open(real, "rb") as f:
            look = mirror_img_size.style_stream(f)
    except OSError:  # 刚被删或没权限：照旧出缩略图，只是不提前留位置
        look = ""
    cap_clean = (cap or "").strip()
    cap_attr = f' data-cap="{html.escape(cap_clean, quote=True)}"' if cap_clean else ""
    cap_html = f'<span class="si-cap">{html.escape(cap_clean)}</span>' if cap_clean else ""
    return (f'<a class="shot si" href="{a}"{cap_attr}><img{look} loading="lazy" src="{a}?{small_img.QUERY}" '
            f'alt="{html.escape(name, quote=True)}">{cap_html}</a>')


def _text(seg, seen):
    """普通文本段：可读根内的图片路径换成缩略图（同一张图只画一次），其余原样保留。"""
    if "/" not in seg:
        return seg
    out, pos, tries = [], 0, 0
    for start in START.finditer(seg):
        if start.start() < pos or tries >= TRIES:
            continue
        hit = None
        for end in END.finditer(seg, start.end()):
            tries += 1
            cand = seg[start.start():end.end()]
            if len(cand) > MAXPATH or tries >= TRIES:
                break
            got = _real(cand)
            if got:
                hit = end.end(), got
                break
        if not hit:
            continue
        url, real = hit[1]
        end_pos = hit[0]
        out.append(seg[pos:start.start()])
        if real in seen:  # 同一张图重复出现：只画一次，后面留文件名且不吞括号正文
            out.append(html.escape(os.path.basename(real)))
        else:
            seen.add(real)
            cap = ""
            cm = CAP.match(seg[end_pos:])
            if cm:
                cap = html.unescape(cm.group(1)).strip()
                end_pos += cm.end()
            out.append(_shot(url, real, cap))
        pos = end_pos
    out.append(seg[pos:])
    return "".join(out)


def preview(text):
    """已渲染 HTML -> 可读根内的本地图片路径变缩略图。不碰标签/属性/已有链接；没有图片后缀直接返回原串。"""
    if not text or not HINT.search(text):
        return text
    seen, out = set(), []
    for i, part in enumerate(PARTS.split(text)):
        if not i % 2:
            out.append(_text(part, seen))
            continue
        code = CODE.fullmatch(part)
        got = _real(code[1]) if code else None
        if not got or got[1] in seen:
            out.append(part)
            continue
        seen.add(got[1])
        out.append(_shot(*got))
    return "".join(out)


def locate(path):
    """/i/<根名>/<相对路径> -> 真实路径；不在可读根内、不是图片都给 None。"""
    m = ROUTE.fullmatch(path)
    return _resolve(m[1], unquote(m[2])) if m else None


def get(path, little=False):
    """/i/<根名>/<相对路径> -> (状态码, 字节, Content-Type)：只读可读根内真实存在的图片，其余 404/413；little 要缩略图，压不了就给原图。"""
    real = locate(path)
    if real is None:
        return 404, b"", TEXT
    try:
        if os.path.getsize(real) > MAX:
            return 413, b"", TEXT
        if little and (hit := small_img.of_file(real)):
            return 200, *hit
        with open(real, "rb") as f:
            data = f.read(MAX + 1)
    except OSError:
        return 404, b"", TEXT
    if len(data) > MAX:
        return 413, b"", TEXT
    return 200, data, docs.TYPES[os.path.splitext(real)[1].lower()]
