"""仅对 Claude 气泡分节高亮，游离正文保留句子级待拍板标注。"""
import html
import re
from html.parser import HTMLParser

ASK = re.compile(r"要你拍|等你拍|你回|要不要|需要你|你定|你批|待你批|等你批")
RESULT = re.compile(r"改后|结果|效果|结论|验证")
NEG = re.compile(r"[没未不无]")  # 「没验证的」「未验证」这类标题不是结果
ANCHOR_RISK = re.compile(r"^(?:风险|未核|未验证|没验证|未收入|失败|卡住|阻塞|越界|边界)")
ANCHOR_OK = re.compile(r"^(?:已做|已核|已落盘|已修|结论|验证|通过|生效|使用率)")
ANCHOR_ASK = re.compile(r"^(?:待拍|待补|等你拍|下一步)")
SENTENCE = re.compile(r"[^。！？?!.\n]+[。！？?!.]*|[。！？?!.\n]+")
VOID = {"br", "hr", "img"}  # img 是空元素：不放进栈（否则后续子节点被吞），wrap 也不补闭合（浏览器不认 </img>）

CSS = """.b.ai>.in>p:first-child{font-weight:550}
.b.ai>.in>p:first-child:not(.chat-sec-ask){background:color-mix(in srgb,var(--run) 13%,var(--bg));border-left:3px solid var(--run);border-radius:8px;padding:8px 12px}
.b.ai>.in .ask-hl{display:block;background:color-mix(in srgb,var(--wait) 16%,var(--bg));border-left:3px solid var(--wait);border-radius:6px;padding:2px 8px;margin:3px 0}
.b.ai>.in li.ask-hl{display:list-item}
.b.ai>.in strong{color:var(--acc);font-weight:650}
.b.ai>.in li>strong.hl-risk,body .chat .b.ai>.in li>strong.hl-risk{color:var(--old)}
.b.ai>.in li>strong.hl-ok,body .chat .b.ai>.in li>strong.hl-ok{color:var(--run)}
.b.ai>.in li>strong.hl-ask,body .chat .b.ai>.in li>strong.hl-ask{color:var(--you)}
.b.ai>.in .chat-sec{margin:0 0 10px}
.b.ai>.in .chat-sec-title{font-weight:700;color:var(--fg);margin:6px 0 2px}
.b.ai>.in>.chat-sec:first-child>.chat-sec-title:first-child{margin-top:0}  /* 首行顶到头，左边圆点才对得齐 */
.b.ai>.in .chat-sec-title strong{color:inherit;font-weight:inherit}
.b.ai>.in .chat-sec-ok,.b.ai>.in .chat-sec-ask{border:1px solid color-mix(in srgb,var(--sc) 40%,transparent);border-radius:10px;padding:8px 12px;background:color-mix(in srgb,var(--sc) 9%,var(--bg))}
.b.ai>.in .chat-sec-ok{--sc:var(--run)}
.b.ai>.in .chat-sec-ask{--sc:var(--wait);border-color:color-mix(in srgb,var(--sc) 45%,transparent);background:color-mix(in srgb,var(--sc) 10%,var(--bg))}
.b.ai>.in .chat-sec-ok>.chat-sec-title,.b.ai>.in .chat-sec-ask>.chat-sec-title{color:var(--sc);letter-spacing:.04em;margin:0 0 2px}
.b.ai>.in .chat-sec>p:last-child,.b.ai>.in .chat-sec>ul:last-child,.b.ai>.in .chat-sec>ol:last-child{margin-bottom:0}
"""


class _Node:
    def __init__(self, tag="", attrs=()):
        self.tag, self.attrs, self.children = tag, attrs, []

    def wrap(self, body):
        if not self.tag:
            return body
        attrs = "".join(f' {k}' if v is None else f' {k}="{html.escape(v, quote=True)}"' for k, v in self.attrs)
        return f"<{self.tag}{attrs}>" + ("" if self.tag in VOID else body + f"</{self.tag}>")


class _Tree(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.root = _Node()
        self.stack = [self.root]
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, attrs)
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        self.stack.pop()

    def handle_data(self, data):
        self.stack[-1].children.append(data)


def _plain(node, *, include_code=False):
    if isinstance(node, str):
        return node
    if node.tag in VOID:
        return "\n"
    text = "".join(_plain(c, include_code=include_code) for c in node.children)
    return "\0" * len(text) if node.tag == "code" and not include_code else text


def _slice(node, start, end, wrap=True):
    """按可见文字位置切片，跨句的 strong/a 等标签在每片内分别闭合。"""
    if isinstance(node, str):
        return html.escape(node[start:end])
    parts, offset = [], 0
    for child in node.children:
        size = len(_plain(child))
        if start < offset + size and end > offset:
            parts.append(_slice(child, max(0, start - offset), min(size, end - offset)))
        offset += size
    body = "".join(parts)
    return node.wrap(body) if wrap else body


def _html(node):
    return html.escape(node) if isinstance(node, str) else node.wrap("".join(_html(c) for c in node.children))


def _mark_anchors(node):
    """给列表项首部的语义锚点 <strong> 标红/绿/橙，不触碰句子级 ask-hl。"""
    if isinstance(node, str):
        return
    if node.tag == "li":
        first_el = next((c for c in node.children if not (isinstance(c, str) and not c.strip())), None)
        if isinstance(first_el, _Node) and first_el.tag == "strong":
            lbl = _plain(first_el, include_code=True).strip().rstrip("：:")
            acls = ("hl-risk" if ANCHOR_RISK.match(lbl) else "hl-ok" if ANCHOR_OK.match(lbl)
                    else "hl-ask" if ANCHOR_ASK.match(lbl) else "")
            if acls:
                attrs = dict(first_el.attrs)
                cur = attrs.get("class", "").split()
                if acls not in cur:
                    attrs["class"] = " ".join([*cur, acls])
                    first_el.attrs = list(attrs.items())
    if node.tag in ("", "ul", "ol", "li"):
        for c in node.children:
            _mark_anchors(c)


def _render(node):
    if isinstance(node, str):
        return html.escape(node)
    if node.tag == "p":
        text = _plain(node)
        if not ASK.search(text):
            return _html(node)
        body = []
        for match in SENTENCE.finditer(text):
            part = _slice(node, match.start(), match.end(), wrap=False)
            body.append(f'<span class="ask-hl">{part}</span>' if ASK.search(match[0]) else part)
        return node.wrap("".join(body))
    if node.tag == "li":
        _mark_anchors(node)
        own = "".join(_plain(c) for c in node.children if isinstance(c, str) or c.tag not in ("ul", "ol"))
        if ASK.search(own):
            node.attrs = [*node.attrs, ("class", "ask-hl")]
    if node.tag not in ("", "ul", "ol", "li"):
        return _html(node)
    return node.wrap("".join(_render(c) for c in node.children))


def _title(node):
    """认顶层标题、独立粗体段落，以及至多 16 字的普通冒号短段落。"""
    if isinstance(node, str):
        return None
    if node.tag in ("h4", "h5", "h6"):
        return node.children
    if node.tag != "p":
        return None
    tags = [c for c in node.children if not isinstance(c, str)]
    if not tags:
        text = _plain(node).strip()
        if 1 < len(text) <= 16 and text.endswith((":", "：")):
            return node.children
    if len(tags) != 1 or tags[0].tag != "strong":
        return None
    suffix = "".join(c for c in node.children if isinstance(c, str)).strip()
    if suffix not in ("", ":", "："):
        return None
    return [x for c in node.children for x in ([c] if isinstance(c, str) else c.children)]


def _card(node):
    return not isinstance(node, str) and bool(set(dict(node.attrs).get("class", "").split()) & {"aw", "aw-others", "kp"})


def _section(title, nodes):
    text = "\n".join(_plain(n, include_code=True) for n in nodes if not _card(n))
    head = _plain(nodes[0], include_code=True)
    negative = RESULT.search(head) and NEG.search(head)  # 标题是「没验证的」这类：说的是没做到的，不当结果卡
    cls = "chat-sec-ask" if ASK.search(text) else "chat-sec-ok" if RESULT.search(text) and not negative else ""
    body = '<div class="chat-sec-title">' + "".join(_html(c) for c in title) + '</div>'
    for n in nodes[1:]:
        _mark_anchors(n)
    return f'<div class="chat-sec{(" " + cls) if cls else ""}">' + body + "".join(_html(n) for n in nodes[1:]) + '</div>'


def highlight(source):
    out, nodes, title = [], [], None
    children = _Tree(source).root.children
    first = next((n for n in children if not isinstance(n, str)), None)
    for node in children:
        if _card(node):
            if nodes:
                out.append(_section(title, nodes))
            nodes, title = [], None
            out.append(_html(node))
            continue
        heading = _title(node)
        if heading is not None:
            if nodes:
                out.append(_section(title, nodes))
                nodes = []
            title = heading
        if title is not None:
            nodes.append(node)
        elif node is first and node.tag == "p":
            if ASK.search(_plain(node)):
                attrs = dict(node.attrs)
                attrs["class"] = (attrs.get("class", "") + " chat-sec-ask").strip()
                node.attrs = list(attrs.items())
            out.append(_html(node))
        else:
            out.append(_render(node))
    if nodes:
        out.append(_section(title, nodes))
    return "".join(out)
