"""气泡用的极简 Markdown：先整体 html.escape，再在转义文本上换标签，只产出白名单标签。"""
import html, re
from itertools import groupby
from urllib.parse import unquote

import tower_app.features.web.chat.mirror_wdiff as mirror_wdiff
import tower_app.features.web.chat.mirror_widget as mirror_widget
import tower_app.features.web.chat.mirror_awaiting as awaiting

INLINE = re.compile(r'`([^`\n]+)`|\[([^\]\n]+)\]\((&lt;[^\n]*?&gt;|[^\s)]+)\)|(?<!\*)\*\*(?!\*)(.+?)(?<!\*)\*\*(?!\*)|~~(?=\S)(.+?)(?<=\S)~~')  # 三个以上连星（遮码的 ***）不当粗体
WEB = re.compile(r'https?://', re.I)
LOCAL = re.compile(r'/(?!/)|\.{1,2}/|~/|[A-Za-z]:[\\/]')
FILE_URI = re.compile(r'file://(/[^\s#?)]+)(?:[#?][^\s)]*)?$', re.I)
HANDOFF = re.compile(r'/(?:[^\s<>]*/)?\.local/handoff/[^\n<>]*?\.(?:html|md)$', re.I)
RELFILE = re.compile(r'[\w.@%+\-~]+(?:/[\w.@%+\-~]+)+\.\w{1,8}(?::\d{1,7}){0,2}(?:#L\d{1,7}(?:C\d{1,7})?)?$')  # 带 / 和扩展名的相对路径：只留文字，不做链接
URL = re.compile(r'https?://(?:(?!&(?:lt|gt|quot|#x27);)[^\s`，。！？；：、（）【】《》“”‘’])+', re.I)
LI = re.compile(r'( *)([-*]|\d+\.) +(.*)')
SEP = re.compile(r'^\|?[\s:|-]+\|?$')
QUOTE = re.compile(r' {0,3}&gt; ?(.*)')  # render 先整体转义，所以引用符是 &gt;
HR = re.compile(r' {0,3}([-*_])( *\1){2,} *$')
HEAD = re.compile(r'(#{1,4}) +(.*)')


def _anchor(url, label):
    return f'<a href="{url}" target="_blank" rel="noopener noreferrer">{label}</a>'


def _urls(s):
    """只在已转义的普通文本里识别网址，避开引号实体，尾标点留在链接外。"""
    def sub(m):
        url = m[0].rstrip('.,!?)]}…')
        return _anchor(url, url) + m[0][len(url):]
    return URL.sub(sub, s)


def _inline(s, links=True):
    def sub(m):
        if m[1] is not None:
            return f"<code>{m[1]}</code>"
        if m[2] is not None:
            dest = m[3][4:-4] if m[3].startswith('&lt;') and m[3].endswith('&gt;') else m[3]
            if WEB.match(dest):
                label = _inline(m[2], False)  # 标签里的裸网址不能再套一层 <a>
                return _anchor(dest, label) if links else label
            if fm := FILE_URI.match(dest):
                path = unquote(html.unescape(fm[1]))
                if HANDOFF.match(path):
                    return f"<code>{html.escape(path)}</code>"  # 交由 mirror_doclink.cards 校验并转成可点卡片
                return _inline(m[2], False)
            return _inline(m[2], False) if LOCAL.match(dest) or RELFILE.match(dest) else m[0]  # 本地/相对路径链接只留文字：不可点，也不留半截 markdown
        if m[4] is not None:
            return f"<strong>{_inline(m[4], links)}</strong>"
        return f"<del>{_inline(m[5], links)}</del>"
    out, pos = [], 0
    for m in INLINE.finditer(s):
        text = s[pos:m.start()]
        out.extend((_urls(text) if links else text, sub(m)))
        pos = m.end()
    return "".join(out) + (_urls(s[pos:]) if links else s[pos:])


def _lists(items):
    out = []
    for t, g in groupby(items, key=lambda i: i[0]):
        g = list(g)
        start = f' start="{g[0][3]}"' if t == "ol" and g[0][3] != 1 else ""  # 中间隔了段落的编号接着排
        out.append(f"<{t}{start}>" + "".join(f"<li>{_inline(x)}{_lists(sub)}</li>" for _, x, sub, _n in g) + f"</{t}>")
    return "".join(out)


def _list(lines):
    tops = []
    for ln in lines:
        ind, mark, text = LI.match(ln).groups()
        item = ("ol" if mark[0].isdigit() else "ul", text, [], int(mark[:-1]) if mark[0].isdigit() else 0)
        if len(ind) >= 2 and tops:
            tops[-1][2].append(item)
        else:
            tops.append(item)
    return _lists(tops)


def _table(lines):
    cells = lambda ln: [c.strip() for c in ln.strip().strip("|").split("|")]
    row = lambda ln, t: "<tr>" + "".join(f"<{t}>{_inline(c)}</{t}>" for c in cells(ln)) + "</tr>"
    body = "".join(row(ln, "td") for ln in lines[2:])
    return f'<div class="tw"><table><thead>{row(lines[0], "th")}</thead><tbody>{body}</tbody></table></div>'


def _kind(ln):
    if not ln.strip():
        return "blank"
    if HEAD.match(ln):
        return "head"
    if QUOTE.match(ln):
        return "quote"
    if HR.match(ln):
        return "hr"
    return "li" if LI.match(ln) else "tbl" if ln.lstrip().startswith("|") else "p"


AWAIT = re.compile(r"^(?:[⏺●]\s*)?AWAITING[:：]\s*(.*)$", re.S)
KEYPOINT = re.compile(r"^(?:[⏺●]\s*)?重点[:：]\s*(.*)$", re.S)
KP_ITEM = re.compile(r"^\s*(?:[-*·•]\s+|\d+(?:\.\s+|[、)]\s*))(.*\S)\s*$")
NONE = awaiting.NONE


def _kp_html(text):
    lines = [x for x in text.splitlines() if x.strip()]
    if not lines:
        return ""
    if len(lines) == 1 and not KP_ITEM.match(lines[0]):
        return f'<div class="kp"><b>重点</b><span>{_inline(lines[0].strip())}</span></div>'
    items = [KP_ITEM.match(x)[1] if KP_ITEM.match(x) else x.strip() for x in lines]
    return '<div class="kp"><b>重点</b><ul>' + "".join(f'<li>{_inline(x)}</li>' for x in items) + '</ul></div>'


def _para(lines, chat=False):
    """一段文字 -> <p>；独立成行的 AWAITING: 抽出来做「在等你」小卡片，chat 模式下独立成行的 重点: 做「重点」卡片。"""
    out, cur = [], []
    for ln in lines:
        if chat:
            km = KEYPOINT.match(ln.strip())
            if km and km[1].strip():
                if cur:
                    out.append("<p>" + "<br>".join(_inline(x) for x in cur) + "</p>")
                    cur = []
                out.append(_kp_html(km[1].strip()))
                continue
        m = AWAIT.match(ln.strip())
        if not m:
            cur.append(ln)
            continue
        if cur:
            out.append("<p>" + "<br>".join(_inline(x) for x in cur) + "</p>")
            cur = []
        text = m[1].strip()
        if chat:
            out.append(awaiting.chat_cards(html.unescape(text), inline=lambda x: _inline(html.escape(x))))
            continue
        if text.lower() not in NONE:
            content = awaiting.render(html.unescape(text)) or f'<span>{_inline(text)}</span>'
            out.append(f'<div class="aw"><b>在等你</b>{content}</div>')
    if cur:
        out.append("<p>" + "<br>".join(_inline(x) for x in cur) + "</p>")
    return "".join(out)


def _await_lines(lines, chat=False):
    """空 AWAITING 标头收进紧跟的全部编号行（chat 模式同时保留紧跟编号行的缩进说明行）；chat 模式的 重点: 收进紧跟的要点行。"""
    out, i = [], 0
    while i < len(lines):
        ln = lines[i]
        i += 1
        m = AWAIT.match(ln.strip())
        if m and not m[1].strip():
            items = []
            while i < len(lines):
                if awaiting.LINE.match(lines[i]):
                    items.append(lines[i].strip())
                    i += 1
                elif chat and items and awaiting.INDENT_NOTE.match(lines[i]):
                    items.append(lines[i].rstrip())
                    i += 1
                else:
                    break
            if not items and i < len(lines) and lines[i].strip() and lines[i].strip().lower() in NONE:  # 「无」写在下一行
                items.append(lines[i].strip())
                i += 1
            ln += "\n" + "\n".join(items) if items else ""
            out.append(ln)
            continue
        if chat:
            km = KEYPOINT.match(ln.strip())
            if km and not km[1].strip():
                kitems = []
                while i < len(lines) and lines[i].strip() and not AWAIT.match(lines[i].strip()) and not HEAD.match(lines[i]):
                    kitems.append(lines[i].strip())
                    i += 1
                if kitems:
                    ln += "\n" + "\n".join(kitems)
        out.append(ln)
    return out


def _text(lines, chat=False):
    return _blocks(_await_lines(lines, chat=chat), chat, _kind, _text)


def _blocks(lines, chat, kind, nested_text):
    out = []
    for k, g in groupby(lines, key=kind):
        g = list(g)
        if k == "blank":
            continue
        if k == "head":
            for ln in g:
                m = HEAD.match(ln)
                n = min(len(m[1]) + 3, 6)  # # ~ #### 对应 h4~h6，四级及以上并入 h6
                out.append(f"<h{n}>{_inline(m[2])}</h{n}>")
        elif k == "quote":
            out.append("<blockquote>" + nested_text([QUOTE.match(x)[1] for x in g], chat).replace(awaiting.EMPTY, "") + "</blockquote>")  # 递归：>> 嵌套；引用别处的「无」不算这条回复说的
        elif k == "hr":
            out.append("<hr>" * len(g))
        elif k == "li":
            out.append(_list(g))
        elif k == "tbl" and len(g) >= 2 and SEP.match(g[1].strip()) and "-" in g[1]:
            out.append(_table(g))
        else:
            out.append(_para(g, chat))
    return "".join(out)


def _is_diff(lang, lines):
    """围栏语言是 diff/patch，或没标语言且每行都以 + - 空格 @@ 开头、两种符号都有。"""
    if lang in ("diff", "patch"):
        return True
    body = [x for x in lines if x.strip()]
    return (not lang and len(body) >= 2 and all(x[:1] in "+- " or x.startswith("@@") for x in body)
            and any(x[:1] == "+" for x in body) and any(x[:1] == "-" for x in body))


def _diff(lines):
    """已转义的 diff 行 -> <pre class="df">：每行一个 div，符号走 data-s（CSS 画在左列，复制不带），改动的字包 <em>。"""
    raw = [html.unescape(x) for x in lines]
    head = [x.startswith(("@@", "+++", "---")) for x in raw]
    syms = [(x[:1], x[1:]) if x[:1] in ("+", "-") and not h else (" ", x) for x, h in zip(raw, head)]
    rows = []
    for x, (c, t), r, h in zip(raw, syms, mirror_wdiff.pair(syms), head):
        if h:
            rows.append(f'<div class="r h"><span>{html.escape(x)}</span></div>')
            continue
        cls = "p" if c == "+" else "m" if c == "-" else ""
        rows.append(f'<div class="r {cls}" data-s="{c.strip()}"><span>{mirror_wdiff.mark_html(t[1:] if c == " " and t[:1] == " " else t, r)}</span></div>')
    return '<pre class="df">' + "".join(rows) + "</pre>"


HS_SEC = re.compile(r"\d+\. ")
HS_STRIP = re.compile(r"\*\*|`")


def _hs(lines):
    """```话术 块 -> 话术卡片：每行一个 div；行首「N. 」到下一个「N. 」是一节，标题行右侧带「复制」。复制原文放 data-raw（已转义），**、反引号去掉。"""
    ls = [HS_STRIP.sub("", x) for x in lines]
    while ls and not ls[-1].strip():
        ls.pop()
    secs = [[]]
    for x in ls:
        if HS_SEC.match(x):
            secs.append([])
        secs[-1].append(x)
    raw = lambda xs: html.escape("\n".join(xs), quote=True)
    row = lambda x: f'<div class="hs-l">{x}</div>' if x.strip() else '<div class="hs-l">&nbsp;</div>'
    body = ""
    for i, sec in enumerate(secs):
        if i == 0:
            body += "".join(row(x) for x in sec)
        else:
            body += (f'<div class="hs-s" data-raw="{raw(sec)}"><div class="hs-h"><span>{sec[0]}</span>'
                     '<button type="button" class="hsb">复制</button></div>' + "".join(row(x) for x in sec[1:]) + "</div>")
    return (f'<div class="hs" data-raw="{raw(ls)}"><div class="hs-t">话术</div>'
            f'<button type="button" class="hsb hs-all">复制</button>{body}</div>')


def _pre(lang, code, widgets=False):
    head = lang.split(None, 1)[0].lower() if lang else ""
    if head == "话术":
        return _hs(code)
    if widgets and head == "tower-widget":
        card = mirror_widget.render_fenced(lang, code)
        if card:
            return card
    return _diff(code) if _is_diff(head, code) else "<pre><code>" + "\n".join(code) + "</code></pre>"


def render(text, *, chat=False, widgets=False):
    return _render(text, chat, _text, lambda lang, code: _pre(lang, code, widgets=widgets))


def _render(text, chat, text_block, fenced_block):
    out, buf, code, lang = [], [], None, ""
    for ln in html.escape(text).split("\n"):
        if ln.strip().startswith("```"):
            if code is None:
                out.append(text_block(buf, chat)); buf, code, lang = [], [], ln.strip()[3:].strip()
            else:
                out.append(fenced_block(lang, code)); code = None
        elif code is not None:
            code.append(ln)
        else:
            buf.append(ln)
    if code is not None:
        out.append(fenced_block(lang, code))
    out.append(text_block(buf, chat))
    return "".join(out)
