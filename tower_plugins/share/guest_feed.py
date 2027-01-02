"""guest_feed.py — 访客代理接口的响应净化：把原生 /s/<pane>/... 的 JSON 变成「只含本会话、已按分享开关脱敏」的版本。
- feed（/s/m）先剥掉非本会话/主人专属字段（左栏、会话列表、待你指示、提醒、停放、接管），气泡与 HTML 字段走 masking 的 native 模式；
- 所有字符串里的 /s/<本会话pid>/ 改写成 /share/<token>/s/，/i/<根>/<图> 改写成 /share/<token>/i/…，并把画成缩略图的 /i/ 地址记进该分享的白名单，
  访客只能取自己在页面里见过的图片，不能借 /i/ 枚举白名单目录里的其它文件；
- /f/<栏目>/<文件>（讲解页）同理：改写到 /share/<token>/ 下并登记进 doc_allowed 白名单（/v/ 版本探针跟随同一份 /f/ 登记），
  访客的讲解页抽屉 iframe 只能打开本会话里出现过的文档；
- /session-file/<签名>/…（交付件）换成只在本分享有效的签名（guest_files），不登记名单；
- 非 feed 的 JSON（diff/gitchanges/gitlog/content…）只做纯文本脱敏与地址改写，不当 HTML 解析（代码里的 < > 不能被吃掉）。"""
import html
import re
import threading
from collections import OrderedDict
from urllib.parse import quote, unquote

from . import guest_files, guest_files_ui, guest_status, masking

# 原样保留 tok：它只是 transcript 戳的 sha1 摘要，原生前端靠它做长轮询；没有它会退化成不停全量重拉。
FEED_DENY = {"side", "panes", "sessions", "waitlist", "wlcount", "wlidle", "wlhot", "items", "counts", "wrec", "reminders",
             "park", "park_dialog", "handover", "handover_dialog", "awdone", "quota_tip"}
RAW_KEYS = {"tok", "order", "history_rev", "send_identity", "send_receipts", "id", "v", "cursor", "next", "ref", "kind"}
_IMG = re.compile(r"""(?<=["'(=\s])/i/([a-z]{1,20}/[^"'\s<>)?]+)""")
_DOC = re.compile(r"""(?:^|(?<=["'(=\s]))(/f/[^/"'\s<>)?#]+/[^"'\s<>)?#]+|/session-file/[0-9a-f]{64}/[^"'\s<>)?#]+)""")
MAX_IMGS, MAX_SHARES = 2000, 200
_mu = threading.Lock()


class _Seen:
    """按分享 id 记「本会话里出现过的地址」：每个分享最多 MAX_IMGS 条、最多 MAX_SHARES 个分享，超了丢最旧的。"""

    def __init__(self):
        self.by_share = OrderedDict()

    def add(self, share_id, path):
        path = unquote(path)  # 浏览器会把地址重新编码，统一按解码后的比
        with _mu:
            seen = self.by_share.setdefault(share_id, OrderedDict())
            seen[path] = True
            seen.move_to_end(path)
            while len(seen) > MAX_IMGS:
                seen.popitem(last=False)
            self.by_share.move_to_end(share_id)
            while len(self.by_share) > MAX_SHARES:
                self.by_share.popitem(last=False)

    def has(self, share_id, path):
        with _mu:
            return unquote(path) in self.by_share.get(share_id, ())


_imgs, _docs, _bubbles, _primed = _Seen(), _Seen(), _Seen(), {}


def scope(share):
    """名单按「分享 + 访问档 + 对话风格」分开存：收紧成沙箱档后旧名单不再算数，切换前挂着的长轮询回来也只会写进旧档位。"""
    return ":".join((share["id"], share.get("access", "full"), guest_status.style_of(share)))


def remember_img(share, path):
    _imgs.add(scope(share), path)


def img_allowed(share, path):
    return _imgs.has(scope(share), path)


def bubble_allowed(share, ref):
    """这条消息真给访客看过，才能取它的全文和图片。"""
    return _bubbles.has(scope(share), ref)


def remember_doc(share, path):
    _docs.add(scope(share), path)


def doc_allowed(share, path):
    """/f/ 须是本会话出现过的地址；/v/<栏目>/<文件> 跟随同一份 /f/ 登记。"""
    return _docs.has(scope(share), "/f/" + path[3:] if path.startswith("/v/") else path)


def reset():
    with _mu:
        _imgs.by_share.clear()
        _docs.by_share.clear()
        _bubbles.by_share.clear()
        _primed.clear()


def prime(share, read):
    """服务刚重启、名单还空着时，每个分享补读一次会话；同时来的几张图等第一个读完，之后没登记的就是真没有。"""
    key = scope(share)
    with _mu:
        done, mine = _primed.get(key), key not in _primed
        if mine:
            done = _primed[key] = threading.Event()
    if not mine:
        done.wait(10)
        return
    try:
        read()
    finally:
        done.set()


def rewrite(s, share, base, pid, *, register=True, owner=False):
    """字符串里的本会话 /s/<pid>/ 与 /i/ 地址改写到 /share/<token>/ 下；没登记过的 /i/ /f/ 原样留着。
    register=True（仅服务端结构化 docs/arts/docbody 等）才登记图片和讲解页白名单；气泡文字与纯文本禁登记，防访客发消息自填地址去取别的文件。
    owner=True：主人发的气泡，里面的照片沙箱档也给看。"""
    share_id = share["id"]
    for form in {quote(pid, safe=""), pid}:
        s = s.replace(f"/s/{form}/", f"{base}/s/")

    def img(m):
        path = "/i/" + m[1]
        if register and guest_files.url_readable(share, html.unescape(path)):
            remember_img(share, html.unescape(path))
        return base + path if img_allowed(share, html.unescape(path)) else m[0]

    def doc(m):
        raw = html.unescape(m[1])
        if raw.startswith("/f/"):
            if register and guest_files.url_readable(share, raw):
                remember_doc(share, raw)
            return base + m[1] if doc_allowed(share, raw) else m[0]
        return base + html.escape(guest_files.share_path(share_id, raw, owner)) if owner or guest_files.url_readable(share, raw) else ""
    s = _IMG.sub(img, s) if "/i/" in s else s
    return _DOC.sub(doc, s) if "/f/" in s or "/session-file/" in s else s


def _walk(v, ctx, key=""):
    if isinstance(v, str):
        if key in RAW_KEYS:
            return v
        if ctx["html"] and v.lstrip().startswith("<"):
            v = masking.native_fragment(v, ctx["ms"], ctx["st"])
        else:
            v = masking.mask_plain(v, ctx["ms"])
        return rewrite(v, ctx["share"], ctx["base"], ctx["pid"], register=ctx["reg"])
    if isinstance(v, list):
        return [_walk(x, ctx, key) for x in v]
    if isinstance(v, dict):
        return {k: _walk(x, ctx, k) for k, x in v.items()}
    return v


def _ctx(share, base, pid, html, reg=False):
    return {"ms": bool(share["mask_sensitive"]), "st": bool(share["show_tools"]), "share": share, "base": base, "pid": pid, "html": html, "reg": reg}


DOC_KEYS = {"docs", "arts", "docbody", "mat"}


def _hide_steps(data, share):
    """没开「工具详情」：正在跑的命令只留「正在执行命令」这类说法，原文不给；改动、任务、子会话由 guest_status.trim 整项拿掉。"""
    out = dict(data)
    if isinstance(data.get("act"), dict):
        out["act"] = {**data["act"], "v": ""}
    if isinstance(data.get("arts"), list):  # 网址是从整条气泡里抽的，会带出「本轮改动」代码行里的地址
        out["arts"] = [x for x in data["arts"] if not (isinstance(x, dict) and x.get("kind") == "link")]
    can_choose = share["mode"] == "interactive" and share["exec_policy"] == "direct" and share.get("access", "full") == "full" and not share["paused"]
    if "appr" in data and not can_choose:  # 确认框带命令原文；只有主人放行「直接操作」、要替主人点的访客才看得到
        out.update(appr=None, can_approve=False)
    return out


def clean_feed(data, share, base, pid, pending=0):
    """/s/m 与 /s/a/<aid>/m 的 JSON：剥主人/他会话字段 + 净化 + 改写地址；加 share 元信息驱动访客页权限徽章与输入区显隐。"""
    ctx_doc = _ctx(share, base, pid, True, reg=True)
    ctx_plain = _ctx(share, base, pid, True)
    if isinstance(data, dict) and not ctx_plain["st"]:
        data = _hide_steps(data, share)
    data = guest_status.trim(data, share)
    out = {}
    for k, v in (data or {}).items():
        if k in FEED_DENY or k == "msgs":
            continue
        out[k] = _walk(v, ctx_doc if k in DOC_KEYS else ctx_plain, k)
    if isinstance(data, dict) and isinstance(data.get("msgs"), list):
        data = {**data, "msgs": [m for m in data["msgs"] if guest_status.keep(share, masking.role(m.get("html") or ""))]}
        kept = [guest_files.scrub(m.get("html") or "", share) for m in data["msgs"]]
        for path in (p for h in kept for p in guest_files.images(h, share)):
            remember_img(share, path)
        raw = [{**m, "html": guest_files_ui.label(h)} for m, h in zip(data["msgs"], kept)]
        msgs = masking.sanitize_native(raw, mask_sensitive=ctx_plain["ms"], show_tools=ctx_plain["st"])
        for m in msgs:
            _bubbles.add(scope(share), str(m.get("id") or ""))
        mine = {m.get("id") for m, h in zip(data["msgs"], kept) if guest_files.owner_said(h)}
        out["msgs"] = [{**m, "html": rewrite(m.get("html") or "", share, base, pid, register=False, owner=m.get("id") in mine)} for m in msgs]
    elif isinstance(data, dict) and "msgs" in data:
        out["msgs"] = data["msgs"]
    out["share"] = {"mode": share["mode"], "exec_policy": share["exec_policy"], "paused": bool(share["paused"]), "pending": pending,
                    "bridge": bool(share.get("bridge")), **guest_status.meta(share)}
    return out


def clean_json(data, share, base, pid):
    """其余只读接口的 JSON：纯文本脱敏 + 地址改写（不登记白名单）。"""
    return _walk(data, _ctx(share, base, pid, False))
