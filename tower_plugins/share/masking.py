"""masking.py — 分享视图消息净化：把 sess.feed 的气泡 HTML 变成可给外部访客看的版本。
用 HTMLParser 重新生成 HTML（白名单标签 + 白名单属性），不靠正则清洗：
- 标签只留常见排版标签；script/style/iframe/svg 等连内容一起丢；图片一律丢（含内联 data: 图片）；
- 属性只留 class（字符白名单）与 <a> 的 http/https href（带 rel=noopener）；data-*、style、事件属性全部丢弃；
- <button> 默认连内容整个丢掉（站内操作钮对访客无意义，文字还会粘进正文）；只放行折叠/展开类 class（awfold、gph），
  输出成 <button type="button" class="…">，无任何事件属性，交互由访客页自带脚本按 class 委托；
- show_tools=False：整组工具/子代理/后台命令/思考气泡丢弃，工具和「本轮改动」的 <details> 块按嵌套深度整块剥掉（没闭合就剥到消息结尾）；
- native=True（访客原生会话页用）：保留原生前端要用的全部标签与属性（data-*、图片、按钮、svg），只丢 script/iframe/object 等可执行元素、on* 事件属性和 javascript: 链接；
  文本与属性值照样脱敏，工具气泡照样按 show_tools 剥离；
- mask_sensitive：按「连续行内文本」整段脱敏（先还原实体、跨 <span> 拼接后再遮），命中改动则该段退化为纯转义文本；路径 /Users/<name>/ -> ~/。"""
import functools
import html
import re
from html.parser import HTMLParser

import tower_app.features.web.core.mirror_mask as mirror_mask
from tower_app.features.web.core import fail_log

_ROOT = re.compile(r'^<div class="b ([a-z]+)')
_TOOL_ROLES = {"tg", "agt", "bg", "thk"}  # bg：后台命令小字，带命令原文；thk：思考过程
_HOME = re.compile(r"/Users/[^/\s\"'<>]+/")
_DATA_URI = re.compile(r"data:[A-Za-z0-9.+-]+/[A-Za-z0-9.+-]+[;,]\S*", re.I)
_HREF = re.compile(r"^https?://[^\s<>\"'`\\]+$", re.I)
_CLASS_TOKEN = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_BLOCK = {"div", "p", "li", "ul", "ol", "pre", "br", "hr", "details", "summary", "blockquote", "table", "thead", "tbody", "tr", "td", "th",
          "h1", "h2", "h3", "h4", "h5", "h6", "button"}
_INLINE = {"span", "a", "b", "i", "em", "strong", "code", "u", "s", "del", "small", "sub", "sup", "mark"}
_ALLOWED = _BLOCK | _INLINE
_BUTTON_CLASSES = {"awfold", "gph"}  # 唯一放行的按钮：「在等你」卡的收起/展开、任务卡的清单展开
_VOID = {"br", "hr", "img", "input", "meta", "link", "area", "base", "col", "embed", "source", "track", "wbr", "param"}
_NATIVE_SKIP = {"script", "iframe", "object", "embed", "template", "noscript", "title", "head", "math", "base", "link", "meta"}
_UNSAFE_URL = re.compile(r"^\s*(?:javascript|vbscript|data:text/html)", re.I)
_SKIP_CONTENT = {"script", "style", "iframe", "object", "svg", "math", "template", "noscript", "title", "textarea", "select", "head"}


def role(html_s):
    """气泡是哪一类：me / ai / peer / tg …，认不出是空串。"""
    m = _ROOT.match(html_s)
    return m[1] if m else ""


def _text(s, mask_sensitive):
    s = _DATA_URI.sub("[内联数据已隐藏]", s)
    return _HOME.sub("~/", mirror_mask.mask(s)) if mask_sensitive else s


def mask_plain(s, mask_sensitive):
    """原生访客页里的纯文本/属性值/JSON 字符串：只遮密钥并把家目录收成 ~/，不动 data: 图片（原生页的图标要用）。"""
    return _HOME.sub("~/", mirror_mask.mask(s)) if mask_sensitive and isinstance(s, str) else s


class _Clean(HTMLParser):
    def __init__(self, mask_sensitive, show_tools, native=False):
        super().__init__(convert_charrefs=True)
        self.ms, self.st, self.native = mask_sensitive, show_tools, native
        self.out, self.run, self.stack, self.skip = [], [], [], None  # run: 当前连续行内段 [(kind, 内容)]；skip: [标签名, 嵌套深度]

    def _flush(self):
        if not self.run:
            return
        joined = "".join(v for k, v in self.run if k == "t")
        new = _text(joined, self.ms)
        if new != joined:  # 有改动：整段退化为纯转义文本，丢掉段内行内标签，避免密钥被标签拆开漏遮
            self.out.append(html.escape(new, quote=False))
            for k, v in self.run:
                if k == "o":
                    v[1] = False
        else:
            self.out.extend(html.escape(v, quote=False) if k == "t" else v[2] if k == "o" else v for k, v in self.run)
        self.run = []

    def _emit(self, tag, markup, entry=None):
        if tag in _BLOCK:
            self._flush()
            self.out.append(markup)
        else:
            self.run.append(("o", entry) if entry else ("c", markup))

    def _native_markup(self, tag, attrs):
        out = f"<{tag}"
        for k, v in attrs:
            if k.lower().startswith("on") or not re.fullmatch(r"[A-Za-z_:][-A-Za-z0-9_:.]*", k):
                continue
            v = "" if v is None else v
            if k.lower() in ("href", "src", "xlink:href", "action", "formaction") and _UNSAFE_URL.match(v):
                continue
            out += f' {k}="{html.escape(mask_plain(v, self.ms), quote=True)}"'
        return out + ">"

    def _open_markup(self, tag, attrs):
        if self.native:
            return self._native_markup(tag, attrs)
        d = dict(attrs)
        cls = " ".join(t for t in (d.get("class") or "").split() if _CLASS_TOKEN.match(t))
        out = f'<{tag}' + (' type="button"' if tag == "button" else "") + (f' class="{html.escape(cls)}"' if cls else "")
        if tag == "a":
            href = (d.get("href") or "").strip()
            if not _HREF.match(href):
                return None
            out += f' href="{html.escape(mirror_mask.mask(href) if self.ms else href)}" rel="noopener noreferrer nofollow" target="_blank"'
        return out + ">"

    def handle_starttag(self, tag, attrs):
        if self.skip:
            if tag == self.skip[0]:
                self.skip[1] += 1
            return
        cls = (dict(attrs).get("class") or "").split()
        drop = tag in _NATIVE_SKIP if self.native else tag in _SKIP_CONTENT or (tag == "button" and not _BUTTON_CLASSES & set(cls))
        if drop or (tag == "details" and not self.st and any(t.startswith("tool") or t == "turn-changes" for t in cls)):
            self.skip = [tag, 1]
            return
        if tag in _VOID:
            if self.native:
                self._emit(tag, self._native_markup(tag, attrs))
            elif tag in ("br", "hr"):
                self._emit(tag, f"<{tag}>")
            return
        markup = self._open_markup(tag, attrs) if tag in _ALLOWED or self.native else None
        entry = [tag, markup is not None, markup]
        self.stack.append(entry)
        if markup is not None:
            self._emit(tag, markup, entry)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[0]:
                self.skip[1] -= 1
                if self.skip[1] <= 0:
                    self.skip = None
            return
        idx = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i][0] == tag), None)
        if idx is None:
            return
        closing = self.stack[idx:]
        del self.stack[idx:]
        for name, emitted, _ in reversed(closing):
            if emitted:
                self._emit(name, f"</{name}>")

    def handle_data(self, data):
        if not self.skip:
            self.run.append(("t", data))

    def result(self):
        self.close()
        self._flush()
        for name, emitted, _ in reversed(self.stack):  # 补齐没闭合的标签，输出始终成对
            if emitted:
                self._emit(name, f"</{name}>")
        self._flush()
        return "".join(self.out)


@functools.lru_cache(maxsize=4096)  # 轮询每次都重发同一批气泡，按（原文, 开关）缓存；返回 str 不可变
def _clean_one(html_s, mask_sensitive, show_tools, native=False):
    try:
        p = _Clean(mask_sensitive, show_tools, native)
        p.feed(html_s)
        return p.result()
    except Exception:  # 解析异常一律丢弃该条内容，不降级放行原文
        fail_log.note()
        return ""


def sanitize(msgs, *, mask_sensitive=True, show_tools=False):
    """msgs: [{"id","html","v"}]；返回新列表（只留 id/html/v），不改入参。"""
    out = []
    for m in msgs or []:
        html_s = m.get("html") or ""
        root = _ROOT.match(html_s)
        if not show_tools and root and root[1] in _TOOL_ROLES:
            continue
        out.append({"id": m.get("id"), "v": m.get("v"), "html": _clean_one(html_s, mask_sensitive, show_tools)})
    return out


def sanitize_native(msgs, *, mask_sensitive=True, show_tools=False):
    """原生访客页的气泡：保留 id/v/html 以及原生脚本要用的其它字段（只对 html 净化）；工具气泡按 show_tools 剥离。"""
    out = []
    for m in msgs or []:
        html_s = m.get("html") or ""
        root = _ROOT.match(html_s)
        if not show_tools and root and root[1] in _TOOL_ROLES:
            continue
        out.append({**m, "html": _clean_one(html_s, mask_sensitive, show_tools, True)})
    return out


def native_fragment(html_str, mask_sensitive=True, show_tools=False):
    """原生右栏/卡片等 HTML 片段的净化（保留交互属性）。"""
    return _clean_one(html_str or "", mask_sensitive, show_tools, True)


def sanitize_fragment(html_str, mask_sensitive=True, show_tools=False):
    """右侧面板等 HTML 片段（任务/改动/产物）：同一套白名单净化 + 脱敏，返回净化后的 HTML 字符串。"""
    return _clean_one(html_str or "", mask_sensitive, show_tools)


def mask_text(text, mask_sensitive=True):
    """纯文本脱敏（不含 HTML），给标题/状态这类单行字段用。"""
    return _text(str(text or ""), mask_sensitive)
