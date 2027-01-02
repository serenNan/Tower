"""bridge_ops.py — 小软件连接（二期）的操作表：每个操作要哪项能力、等多久、请求怎么校验、回包按什么形状重建。
小软件在访客电脑上还会按访客选的范围再核一次，并对写入、命令、打开软件弹本机同意框；这里只保证进出 Agent 的数据形状。"""
import re

from . import bridge_rules as rules

CONSENT_WAIT = 300          # 访客本机同意框最长等多久
MAX_TEXT_OUT = 64 << 10     # 命令输出每路上限
MAX_TREE = 200 << 10
MAX_IMAGE = 4 << 20         # 截图 base64 上限
RUN_MAX = 600
CAPS = ("files", "write", "run", "open", "control", "web")
# 操作 -> (所需能力, 是否要等访客同意或长时间运行)
OPS = {"list": ("files", False), "search": ("files", False), "read": ("files", False),
       "write": ("write", True), "run": ("run", True), "open": ("open", True),
       "apps": ("control", False), "look": ("control", False), "act": ("control", True), "web": ("web", True)}
ACTS = ("click", "double_click", "right_click", "type", "key", "scroll", "set_value")
WEB = ("open", "state", "navigate", "click", "type", "select", "scroll", "close")
# 小软件回的错误代号；文字由这里给
ERRORS = {**rules.ERRORS, "refused": "访客拒绝了这个操作", "expired": "访客 5 分钟内没有处理，已按拒绝处理",
          "scope": "不在访客开放的范围内", "exists": "文件已存在；要覆盖请加 --overwrite", "notallowed": "访客没有开放这个软件",
          "stopped": "访客按了停止，操作已中止", "notstarted": "访客还没在小软件里开启操控，请在对话里请对方勾选软件后开启", "failed": "访客电脑上执行失败", "busy": "访客电脑正忙，请稍后再试",
          "timeout": "执行超时", "denied": "访客电脑上没有权限", "unsupported": "访客的小软件不支持这个操作"}
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ABS = re.compile(r"^(/|[A-Za-z]:/)")
_URL = re.compile(r"^https?://[^\s]{1,2000}$")


def timeout(op, args):
    if op == "run":
        return CONSENT_WAIT + args["timeout"] + 30
    return CONSENT_WAIT + 60 if OPS[op][1] else 30


def path(p, *, root_ok=True):
    """小软件路径：开放的文件夹名/相对路径，或开放整台电脑时的绝对路径（统一用 /）。最终范围由小软件核。"""
    if not isinstance(p, str) or len(p) > rules.MAX_PATH or rules._CTRL.search(p) or "\\" in p:
        raise rules.BadRequest("路径无效；一律用 / 分隔")
    if p in ("", "."):
        if root_ok:
            return "."
        raise rules.BadRequest("要给出文件路径")
    body = _ABS.sub("", p)
    if any(s in ("", ".", "..") for s in body.split("/")) and body:
        raise rules.BadRequest("路径里不能有空段、. 或 ..")
    if rules.secret(p):
        raise rules.BadRequest("密钥、证书、.env 这类文件不开放")
    return p


def _s(v, n, what, *, empty=False):
    if not isinstance(v, str) or len(v) > n or (not empty and not v.strip()) or "\x00" in v:
        raise rules.BadRequest(f"{what}无效（最多 {n} 字）")
    return v


def _int(v, lo, hi, what, default=None):
    if v is None and default is not None:
        return default
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise rules.BadRequest(f"{what}需在 {lo}-{hi} 之间")
    return v


def request(op, a):
    """-> 发给小软件的参数字典；不合规抛 BadRequest。"""
    if op not in OPS or not isinstance(a, dict):
        raise rules.BadRequest("不支持的操作")
    if op in ("list", "search", "read"):
        out = {"path": path(a.get("path", "."), root_ok=op != "read")}
        if op == "search":
            out["query"] = _s(a.get("query"), rules.MAX_QUERY, "搜索词").strip()
        return out
    if op == "write":
        text = _s(a.get("text"), rules.MAX_FILE, "内容", empty=True)
        if len(text.encode("utf-8")) > rules.MAX_FILE:
            raise rules.BadRequest("内容超过 1MB")
        return {"path": path(a.get("path"), root_ok=False), "text": text, "overwrite": a.get("overwrite") is True}
    if op == "run":
        argv = a.get("argv")
        if not (isinstance(argv, list) and 1 <= len(argv) <= 64):
            raise rules.BadRequest("命令需 1-64 个参数")
        argv = [_s(x, 4000, "命令参数", empty=True) for x in argv]
        cwd = a.get("cwd")
        return {"argv": argv, "shell": a.get("shell") is True, "cwd": None if cwd in (None, "") else path(cwd),
                "timeout": _int(a.get("timeout"), 1, RUN_MAX, "超时秒数", 60)}
    if op == "open":
        return {"target": _s(a.get("target"), 2000, "要打开的对象")}
    if op == "apps":
        return {}
    if op == "look":
        return {"app": _s(a.get("app"), 200, "软件名"), "window": _int(a.get("window"), 0, 2 ** 53, "窗口号", 0),
                "query": _s(a.get("query") or "", 200, "筛选词", empty=True), "shot": a.get("shot") is True}
    if op == "act":
        act = a.get("action")
        if act not in ACTS:
            raise rules.BadRequest("动作只能是 " + "/".join(ACTS))
        out = {"app": _s(a.get("app"), 200, "软件名"), "window": _int(a.get("window"), 0, 2 ** 53, "窗口号", 0), "action": act}
        if a.get("element"):
            out["element"] = _s(a["element"], 100, "控件号")
        elif act in ("click", "double_click", "right_click", "scroll"):
            out["x"], out["y"] = _int(a.get("x"), 0, 20000, "x"), _int(a.get("y"), 0, 20000, "y")
        if act in ("type", "set_value"):
            out["text"] = _s(a.get("text"), 4000, "文字", empty=True)
        if act == "key":
            out["key"] = _s(a.get("key"), 40, "按键")
        if act == "scroll":
            out["amount"] = _int(a.get("amount"), -50, 50, "滚动量", 3)
        return out
    act = a.get("action")
    if act not in WEB:
        raise rules.BadRequest("网页动作只能是 " + "/".join(WEB))
    out = {"action": act}
    if act in ("open", "navigate"):
        url = a.get("url")
        if not (isinstance(url, str) and _URL.match(url)):
            raise rules.BadRequest("网址需以 http:// 或 https:// 开头")
        out["url"] = url
    if act in ("click", "type", "select"):
        out["ref"] = _s(a.get("ref"), 100, "页面元素号")
    if act in ("type", "select"):
        out["text"] = _s(a.get("text"), 4000, "文字", empty=True)
    if act == "scroll":
        out["amount"] = _int(a.get("amount"), -50, 50, "滚动量", 3)
    return out


def _txt(v, n):
    return rules.plain(v[:n]) if isinstance(v, str) else ""


def _visible(p):
    try:
        return path(p) != "."
    except rules.BadRequest:
        return False


def response(op, data):
    """小软件回传的数据按固定形状重建；形状不对抛 BadRequest。访客电脑来的文字都由命令行包进不可信标记。"""
    if not isinstance(data, dict):
        raise rules.BadRequest("访客电脑返回的数据无效")
    if op == "read":
        return rules.response("read", data)
    if op == "list":
        rows = data.get("entries")
        if not isinstance(rows, list):
            raise rules.BadRequest("访客电脑返回的数据无效")
        ok = [{"name": rules.label(r["name"]), "kind": "dir" if r.get("kind") == "dir" else "file", "size": rules._num(r.get("size"))}
              for r in rows if isinstance(r, dict) and isinstance(r.get("name"), str) and "/" not in r["name"].strip("/") and not rules.secret(r["name"])]
        return {"entries": ok[:rules.MAX_LIST], "truncated": bool(data.get("truncated")) or len(ok) > rules.MAX_LIST}
    if op == "search":
        rows = data.get("hits")
        if not isinstance(rows, list):
            raise rules.BadRequest("访客电脑返回的数据无效")
        ok = [{"path": rules.label(r["path"], rules.MAX_PATH), "line": rules._num(r.get("line")), "text": _txt(r.get("text"), rules.MAX_LINE)}
              for r in rows if isinstance(r, dict) and _visible(r.get("path"))]
        return {"hits": ok[:rules.MAX_HITS], "truncated": bool(data.get("truncated")) or len(ok) > rules.MAX_HITS}
    if op == "write":
        return {"bytes": rules._num(data.get("bytes")), "created": data.get("created") is True,
                "backup": rules.label(data["backup"], rules.MAX_PATH) if isinstance(data.get("backup"), str) else None}
    if op == "run":
        code = data.get("code")
        return {"code": code if isinstance(code, int) and not isinstance(code, bool) else None,
                "stdout": _txt(data.get("stdout"), MAX_TEXT_OUT), "stderr": _txt(data.get("stderr"), MAX_TEXT_OUT),
                "truncated": data.get("truncated") is True, "timed_out": data.get("timed_out") is True, "ms": rules._num(data.get("ms"))}
    if op == "open":
        return {}
    if op == "apps":
        apps = data.get("apps") if isinstance(data.get("apps"), list) else []
        return {"apps": [{"name": rules.label(a.get("name") or "", 200),
                          "windows": [{"id": rules._num(w.get("id")), "title": rules.label(w.get("title") or "", 200)}
                                      for w in (a.get("windows") or [])[:50] if isinstance(w, dict)]}
                         for a in apps[:100] if isinstance(a, dict)]}
    if op == "look":
        img = data.get("image")
        return {"tree": _txt(data.get("tree"), MAX_TREE), "window": rules._num(data.get("window")),
                "image": img if isinstance(img, str) and len(img) <= MAX_IMAGE and re.fullmatch(r"[A-Za-z0-9+/=]*", img) else None}
    if op == "act":
        return {"summary": _txt(data.get("summary"), 2000), "effect": rules.label(data.get("effect") or "", 40)}
    return {"text": _txt(data.get("text"), MAX_TREE), "url": rules.label(data.get("url") or "", 2000)}
