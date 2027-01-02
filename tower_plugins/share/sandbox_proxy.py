"""sandbox_proxy.py — 把访客的 /share/<token>/s|i/… 请求安全地交给主站现成的会话接口（原生前端用的那一套），再把响应净化后回给访客。
安全靠三道：①子路径白名单（只放原生会话页要用的当前会话接口，其余 404）；②目标 pane 恒为分享绑定的那条——内部路径由这里拼，访客给的路径里不含 pane；
③响应由访客侧自己写（Handler.reply 被临时换成「只抓取」，主站的番茄钟/Bark/重载脚本注入、令牌头都碰不到访客）。
GET 复用 Handler 的 _get_session（含 /s/m 长轮询、图片、diff、gitchanges、gitlog、content、slash、hist、screen）与 _g_chat_img；POST 复用 _post_s。
讲解页：/f/ /v/ 交 Handler._g_file，只放本会话 feed 里出现过的地址（guest_feed.doc_allowed）；交付件：/session-file/ 先核本分享的签名（guest_files），再交 session_files.send。"""
import json
import re
from urllib.parse import parse_qs, quote, unquote, urlsplit

from tower_app.features.web.chat import session_files
from tower_app.features.web.core.mirror_csp import CSP

from . import guest_feed, guest_files, guest_status, past, trace

_AID = r"(?:a[0-9a-f]{6,40}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
_IMG = r"img/[0-9a-f]{12}/\d{1,2}"
GET_SUBS = re.compile(
    rf"^(?:m|todo|diff(?:/\d{{1,5}})?|slash|hist|mode|screen|content|{_IMG}|gitchanges(?:/(?:staged|unstaged|untracked|merged)/[^?#]+)?"
    rf"|gitlog(?:/[^/?#]+(?:/[^?#]+)?)?|a/{_AID}(?:/m|/{_IMG})?)$")
FEED_SUBS = re.compile(rf"^(?:m|a/{_AID}/m)$")
SAFE_ACTS = {"send", "upload"}  # approve 与 direct 都放行
DIRECT_ACTS = SAFE_ACTS | {"send-dismiss", "stop", "choose", "undo", "rewind", "background", "model", "modelcancel", "gitwt"}
KNOWN_ACTS = DIRECT_ACTS | {"close", "park", "handover", "mode", "key", "aw-done", "queue-take"}  # 主人处置、原始按键及会落入默认 send 的 mode 永远 403
DOC_SUB = re.compile(r"^/(?:f|v)/[^/?#]+/[^?#]+$")
FILE_SUB = re.compile(r"^/session-file/[0-9a-f]{64}/[a-z]{1,20}/[^?#]+$")
NOT_FOUND = (404, "not found", "text/plain; charset=utf-8", [], "default-src 'none'")
BAD_QUERY = {"part", "embed"}  # part=main 会带整块主人版对话区，访客不要
PASS_HEADERS = ("X-Send-Id", "X-Send-State", "X-Raw")


def sub_ok(sub, query):
    """GET 子路径（已去掉 /s/ 前缀）是否在白名单；顺带拒掉 .. 与控制字符。"""
    dec = unquote(sub)
    if not GET_SUBS.fullmatch(sub) or ".." in dec.split("/") or any(ord(c) < 0x20 or ord(c) == 0x7F for c in dec):
        return False
    return not (BAD_QUERY & set(parse_qs(query, keep_blank_values=True)))


def _is_tool_detail(rest, query):
    """算「工具详情」的接口：终端原屏、改动文件、提交记录、命令的输入输出（content 只有 kind=text 是对话正文）。"""
    if rest == "content":
        return parse_qs(query, keep_blank_values=True).get("kind") != ["text"]
    return rest.split("/")[0] in ("screen", "diff", "gitchanges", "gitlog")


class _Capture:
    """临时顶替 Handler.reply，只记下要回什么，绝不落 socket。"""

    def __init__(self):
        self.code, self.data, self.ctype, self.extra, self.csp = 502, b"", "text/plain; charset=utf-8", [], CSP

    def __call__(self, code, data, ctype="text/html; charset=utf-8", extra=(), csp=CSP):
        self.code, self.data, self.ctype, self.extra, self.csp = code, data, ctype, list(extra or []), csp


def _run(h, inner, call):
    """在 h 上把 path 换成内部路径、reply 换成抓取器，调 call(path)；无论如何还原。-> _Capture"""
    cap, old_path = _Capture(), h.path
    had, old_reply = "reply" in vars(h), vars(h).get("reply")
    h.path, h.reply = inner, cap
    try:
        call(urlsplit(inner).path)
    finally:
        h.path = old_path
        if had:
            h.reply = old_reply
        else:
            vars(h).pop("reply", None)
    return cap


class Say:
    """原生 _post_s 要的路由匹配对象（只用 group(1)=pane、group(2)=动作）。"""

    def __init__(self, pid, act):
        self._g = (None, pid, act)

    def group(self, i):
        return self._g[i]

    __getitem__ = group


def pane_path(pane_id, rest=""):
    return "/s/" + quote(pane_id, safe="") + ("/" + rest if rest else "")


def get(h, share, pane, sub, query, base, *, pending=0):
    """GET /share/<token>/s/<sub> | /i/<path> -> (code, body bytes/str, content-type, extra headers)。"""
    share = guest_files.scoped(share, pane)
    if sub.startswith("/i/"):
        if not _known(h, share, pane, base, lambda: guest_feed.img_allowed(share, sub)):
            return 404, "not found", "text/plain; charset=utf-8", []
        cap = _run(h, sub + ("?" + query if query else ""), lambda p: h._g_chat_img(p, ""))
        return _shape(cap, share, base, pane["id"], feed=False, pending=pending, image=True)
    rest = sub[3:]
    if not sub.startswith("/s/") or not sub_ok(rest, query):
        return 404, "not found", "text/plain; charset=utf-8", []
    if not share["show_tools"] and _is_tool_detail(rest, query):
        return 403, "这条分享没有开放工具详情", "text/plain; charset=utf-8", []
    if rest == "screen" and (share.get("past") or share.get("swap")):  # 终端原屏没法逐条去掉交接来回
        return 403, "换过助手的分享不提供终端原屏", "text/plain; charset=utf-8", []
    if guest_status.refused(share, rest):
        return 403, "这条分享没有开放这项内容", "text/plain; charset=utf-8", []
    ref = guest_status.bubble_ref(share, rest, query)
    if ref and not _known(h, share, pane, base, lambda: guest_feed.bubble_allowed(share, ref)):
        return 404, "not found", "text/plain; charset=utf-8", []
    inner = pane_path(pane["id"], rest) + ("?" + query if query else "")
    cap = _run(h, inner, lambda p: h._get_session(p, ""))
    now = guest_status.current(share)
    if not now and FEED_SUBS.fullmatch(rest) and (moved := guest_status.moved(share)):  # 挂着的时候换了会话：让页面自己重来
        return 200, json.dumps({"tok": "", "share": moved}, ensure_ascii=False), "application/json; charset=utf-8", []
    if not now:
        return 410, "分享已失效", "text/plain; charset=utf-8", []
    if now["show_tools"] != share["show_tools"] and _is_tool_detail(rest, query):
        return 403, "这条分享没有开放工具详情", "text/plain; charset=utf-8", []
    share = now
    if cap.code != 200 and share.get("past"):
        _from_past(cap, share, rest, query)
    return _shape(cap, share, base, pane["id"], feed=bool(FEED_SUBS.fullmatch(rest)), pending=pending, query=query, pane=pane)


def _from_past(cap, share, rest, query):
    """现在的会话里没有这条：到换工具之前的会话里找全文或图片。"""
    if rest == "content" and (body := past.content(share, query)):
        cap.code, cap.data, cap.ctype = 200, body, "application/json"
    elif rest.startswith("img/") and (hit := past.image(share, *rest.split("/")[1:3])):
        cap.code, cap.ctype, cap.data = 200, *hit


def _known(h, share, pane, base, allowed):
    """地址在本会话出现过吗；服务重启后名单是空的，先补读一次会话再判。"""
    if allowed():
        return True
    guest_feed.prime(share, lambda: get(h, share, pane, "/s/m", "", base))
    return allowed()


def _doc_sub_ok(sub, pattern):
    dec = unquote(sub)
    return bool(pattern.fullmatch(sub)) and ".." not in dec.split("/") and not any(ord(c) < 0x20 or ord(c) == 0x7F for c in dec)


def _doc(h, share, pane, sub, query, base):
    """GET /share/<token>/f|v/<栏目>/<文件> -> (code, body, ctype, extra, csp)；交主站 _g_file，只放本会话出现过的文档。
    ?dl=1 给原文件下载；?embed=1（iframe 内嵌）时把主站回的 frame-ancestors 'none' 放开成 'self'，同源页面才能嵌；其余响应保留主站原 CSP。"""
    if not _doc_sub_ok(sub, DOC_SUB) or not _known(h, share, pane, base, lambda: guest_feed.doc_allowed(share, sub)):
        return NOT_FOUND
    q = parse_qs(query, keep_blank_values=True)
    if "dl" in q and sub.startswith("/f/"):
        return guest_files.doc_original(sub)
    cap = _run(h, sub + ("?" + query if query else ""), lambda p: h._g_file(p, ""))
    csp = cap.csp.replace("frame-ancestors 'none'", "frame-ancestors 'self'") if "embed" in q else cap.csp
    return cap.code, cap.data, cap.ctype, [(k, v) for k, v in cap.extra if k.lower() == "cache-control"], csp


def _session_file(h, share, sub, query):
    """GET /share/<token>/session-file/<签名>/<组>/<文件>：签名须是给本分享签的；校验与流式回包都由 session_files.send 自己做。
    -> None（send 已把文件写给访客）或 (code, body, ctype, extra, csp)（要回给访客的错误）。"""
    inner = guest_files.main_path(share, sub) if _doc_sub_ok(sub, FILE_SUB) else None
    if not inner:
        return NOT_FOUND
    cap = _run(h, inner + ("?" + query if query else ""), lambda p: session_files.send(h, p, session_files.read_key()))
    return None if cap.code == 502 and not cap.data else (cap.code, cap.data, cap.ctype, [], "default-src 'none'")


def file(h, share, pane, sub, query, base):
    """讲解页、交付件统一入口；下载和所有失败都留一行记录（看图、页内阅读成功不记）。"""
    share = guest_files.scoped(share, pane)
    res = _session_file(h, share, sub, query) if sub.startswith("/session-file/") else _doc(h, share, pane, sub, query, base)
    code = res[0] if res else 200
    if code >= 400 and not sub.startswith("/v/"):  # /v/ 是阅读页自己定时探版本，不算一次打开
        guest_files.log(share["id"], "refused" if code == 404 else f"error {code}", sub)
    elif h.command == "GET" and ("dl=" in query or sub.startswith("/session-file/") and "preview" not in query):
        guest_files.log(share["id"], "ok", sub)
    return res


def gate(share, act, allowed):
    """权限闸门最后一步 -> None 或 (code, 说明)。沙箱分享：不许访客替主人点确认框、改模型、回退对话；发消息前复查守卫还在。"""
    if share.get("access", "full") != "full":
        allowed = allowed & (SAFE_ACTS | {"stop"})
        from . import api as share_api
        if act == "send" and share_api.deliver_block(share):
            return 409, "主人这边的沙箱守卫暂时不可用，消息未送达"
    return None if act in allowed else (403, "这条分享没有开放这个操作")


def post(h, share, pane, act, base, match_cls):
    """POST /share/<token>/s/<act> 交给原生 _post_s（body 由它自己读）。match_cls(pid_enc, act) 造一个带 group(1)/group(2) 的匹配对象。
    upload 的回包是服务器上的文件路径，原样回（客户端要拿它拼进消息），其余 JSON 照常净化。"""
    cap = _run(h, pane_path(pane["id"], act), lambda p: h._post_s(match_cls(quote(pane["id"], safe=""), act)))
    if act == "upload" and cap.code == 200:
        guest_files.record_upload(share["id"], cap.data)  # 登记给本分享：访客只能下自己传的；沙箱守卫也只放读登记过的
    return _shape(cap, share, base, pane["id"], feed=False, pending=0, raw=act == "upload", hide_code=act == "rewind" and not share["show_tools"])


def _shape(cap, share, base, pid, *, feed, pending, image=False, raw=False, hide_code=False, query="", pane=None):
    ctype = (cap.ctype or "").split(";")[0].strip().lower()
    if image or ctype.startswith("image/"):
        extra = [(k, v) for k, v in cap.extra if k.lower() == "cache-control"]
        return cap.code, cap.data, cap.ctype, extra
    if ctype == "application/json":
        try:
            data = json.loads(cap.data if isinstance(cap.data, str) else bytes(cap.data).decode())
        except (ValueError, TypeError):
            return 502, "bad gateway", "text/plain; charset=utf-8", []
        if isinstance(data, dict) and isinstance(data.get("items"), list):  # 回退菜单里的交接提示词
            data["items"] = [x for x in data["items"] if not past.is_prompt(json.dumps(x, ensure_ascii=False))]
        if hide_code and isinstance(data, dict) and isinstance(data.get("items"), list):  # 回退菜单每条下面那行「改了哪个文件 +3 -1」
            data["items"] = [{**x, "code": ""} if isinstance(x, dict) and "code" in x else x for x in data["items"]]
        if feed and isinstance(data, dict):
            data = past.stitch(data, share, query, pane)
        elif isinstance(data, dict) and isinstance(data.get("h"), list):  # 输入历史里的交接提示词
            data["h"] = [x for x in data["h"] if not past.is_prompt(str(x))]
        elif not raw and (share.get("past") or share.get("swap")) and trace.leaks(json.dumps(data, ensure_ascii=False)):  # 改动、命令详情里带着交接文件
            return 403, "这部分是换助手时的内部记录，不对外显示", "text/plain; charset=utf-8", []
        out = data if raw else guest_feed.clean_feed(data, share, base, pid, pending) if feed and isinstance(data, dict) else guest_feed.clean_json(data, share, base, pid)
        return cap.code, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8", []
    if ctype.startswith("text/plain"):
        body = cap.data if isinstance(cap.data, str) else bytes(cap.data).decode("utf-8", "replace")
        return cap.code, body[:300], "text/plain; charset=utf-8", [(k, v) for k, v in cap.extra if k in PASS_HEADERS]
    return 404, "not found", "text/plain; charset=utf-8", []  # 其它（HTML 页等）一律不给访客
