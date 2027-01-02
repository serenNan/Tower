"""guest_files.py — 访客能下哪些文件、下载链接怎么签、下载记录写哪。
能下的只有两类：AI 回复里给出的交付件、这条分享的访客自己上传的文件。访客（或主人）在消息里写到的其它本机路径不给链接——
原生页会把气泡里任何真实路径画成带签名的卡片，照搬给访客就等于「猜中文件名就能下」。主人发的图片仍能看。
沙箱档分享再收一道：访客能哄 AI 复述一个它自己都读不到的路径，所以 AI 给的也只放守卫允许读的（项目目录内、非密钥）和访客自己上传的。
链接用「分享号 + 文件 + 主站签名」再签一次：只在这条分享里有效，不靠进程里的名单，服务重启后照样能用；文件改过、分享撤销即失效。
下载记录 .local/share-files.log：时间、运行号、分享号、结果、文件；不记 token 和签名。"""
import hashlib
import hmac
import html
import os
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import quote, unquote

from tower_app.features.web.chat import mirror_chat_img_roots, session_files
from tower_app.features.web.core import mirror_docs

from .guard import policy, state as guard_state

PREFIX = session_files.PREFIX
LOG_MAX = 1 << 20
_ME = re.compile(r'^<div class="b me([^"]*)"')
_CARD = re.compile(r'<div class="session-file">(.*?)</div>', re.S)
THUMB = re.compile(r'<a class="shot si" href="/i/([^"?]+)".*?</a>', re.S)
_PIC = re.compile(r'(?:src|href)="(/i/[^"?]+)')  # 正文里的引号是转义过的，写不出这个形状
_RES = re.compile(r'/session-file/[0-9a-f]{64}/([^"?]+)')
_LABEL = re.compile(r'<b>([^<]*)</b>|\balt="([^"]*)"')
_mu = threading.Lock()
_RUN = secrets.token_hex(3)


def record_upload(share_id, body):
    """访客上传登记到分享（沙箱守卫和这里共用一份）；登记不上只记日志，文件已经存好了，不让上传跟着失败。"""
    try:
        guard_state.record_upload(share_id, body)
    except OSError as e:
        log(share_id, f"upload-register {type(e).__name__}", "")


def scoped(share, pane):
    """沙箱档分享带上项目目录，供 readable 判断；完全开放的原样返回。"""
    if share.get("access", "full") == "full":
        return share
    return {**share, "root": guard_state.safe_root(pane.get("cwd")) if pane.get("cwd") else ""}


def readable(share, real):
    """这条分享的 AI 给出这个文件时，访客能不能拿：完全开放的都行；沙箱档只有项目内非密钥文件和本分享的上传。"""
    if share.get("access", "full") == "full":
        return True
    if not real:
        return False
    if guard_state.upload_owner(real) == share["id"]:
        return True
    root = share.get("root")
    return bool(root) and policy._check_path("Read", real, {"root": root}, root) is None


def url_readable(share, path):
    """主站地址（/i/ /f/ /session-file/）指向的文件过 readable。"""
    if share.get("access", "full") == "full":
        return True
    path = unquote(path.split("?")[0])
    if path.startswith(PREFIX):
        got = session_files.describe(path[len(PREFIX):].partition("/")[2])
        return readable(share, got and got["path"])
    col, _, rel = path[3:].partition("/")
    return readable(share, (mirror_chat_img_roots if path.startswith("/i/") else mirror_docs).locate(col, rel))


def _name(m):
    label = _LABEL.search(m[0])
    return f'<span class="sf-off">{(label[1] or label[2]) if label else "文件"}</span>'


def _own_upload(share_id, relative):
    return guard_state.upload_owner(str(guard_state.upload_dir() / unquote(relative))) == share_id


def scrub(markup, share):
    """气泡里不该给访客的文件卡片和缩略图换成纯文件名；完全开放的分享里 AI 气泡原样返回。"""
    share_id, root = share["id"], _ME.match(markup)
    if not root:
        if share.get("access", "full") == "full":
            return markup
        markup = _CARD.sub(lambda m: m[0] if (r := _RES.search(m[1])) and url_readable(share, r[0]) else _name(m), markup)
        return THUMB.sub(lambda m: m[0] if url_readable(share, "/i/" + m[1]) else _name(m), markup)
    guest = "guest" in root[1].split() or "[外部访客" in markup  # 投递时前面拼上了主人没发完的字，也按访客算

    def card(m):
        res = _RES.search(m[1])
        group, _, rel = (res[1] if res else "").partition("/")
        ok = group == "uploads" and _own_upload(share_id, rel) if guest else 'class="sf-photo' in m[1]
        return m[0] if ok else _name(m)

    def thumb(m):
        group, _, rel = m[1].partition("/")
        return m[0] if group == "up" and _own_upload(share_id, rel) else _name(m)
    markup = _CARD.sub(card, markup)
    return THUMB.sub(thumb, markup) if guest else markup


def images(markup, share):
    """scrub 之后的气泡里真画出来的图片地址（才登记给访客）；文字里写的 /i/ 地址不算，访客气泡只认放行的缩略图。"""
    if _ME.match(markup):
        return ["/i/" + html.unescape(m[1]) for m in THUMB.finditer(markup)]
    return [p for p in (html.unescape(m[1]) for m in _PIC.finditer(markup)) if url_readable(share, p)]


def owner_said(markup):
    """主人自己发的气泡：scrub 之后只剩他贴的照片，沙箱档也给看。"""
    root = _ME.match(markup)
    return bool(root) and "guest" not in root[1].split() and "[外部访客" not in markup


def _sign(share_id, resource, sig, owner=False):
    kind = "share-owner-photo-v1" if owner else "share-file-v1"
    return hmac.new(session_files.read_key().encode(), f"{kind}\0{share_id}\0{resource}\0{sig}".encode(), hashlib.sha256).hexdigest()


def share_path(share_id, path, owner=False):
    """主站的 /session-file/<签名>/<文件> -> 只在这条分享里有效的同形地址。"""
    sig, _, res = path[len(PREFIX):].partition("/")
    return f"{PREFIX}{_sign(share_id, unquote(res), sig, owner)}/{res}"


def main_path(share, path):
    """访客请求的地址 -> 主站地址；签名不对、文件没了或改过、分享后来收紧成沙箱档读不到的，返回 None。"""
    share_id = share["id"]
    sig, _, res = path[len(PREFIX):].partition("/")
    inner = session_files.link(unquote(res))
    if not inner:
        return None
    main_sig = inner[len(PREFIX):].partition("/")[0]
    if hmac.compare_digest(sig, _sign(share_id, unquote(res), main_sig, owner=True)):
        return inner
    return inner if hmac.compare_digest(sig, _sign(share_id, unquote(res), main_sig)) and url_readable(share, inner) else None


def doc_original(path):
    """/f/<栏目>/<文件> -> 原文件下载包 (code, body, ctype, extra, csp)；调用方已核过这份讲解页属于本会话。"""
    col, _, rel = path[3:].partition("/")
    real = mirror_docs.locate(col, unquote(rel))
    try:
        data = Path(real).read_bytes() if real else None
    except OSError:
        data = None
    if data is None:
        return 404, "not found", "text/plain; charset=utf-8", [], "default-src 'none'"
    name = quote(os.path.basename(real), safe="")
    return 200, data, "application/octet-stream", [("Content-Disposition", f"attachment; filename*=UTF-8''{name}")], "sandbox; default-src 'none'"


def log(share_id, result, path):
    """一次下载一行；写不进日志不影响下载。"""
    f = Path(os.environ.get("TOWER_SHARE_FILES_LOG") or guard_state.main_root() / ".local/share-files.log")
    name = "".join(c if c.isprintable() else "?" for c in unquote(path.rsplit("/", 1)[-1]))[:120]
    try:
        with _mu:
            f.parent.mkdir(parents=True, exist_ok=True)
            if f.exists() and f.stat().st_size > LOG_MAX:
                os.replace(f, f.with_name(f.name + ".1"))
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}\t{_RUN}\t{share_id}\t{result}\t{name}\n")
    except OSError:
        pass
