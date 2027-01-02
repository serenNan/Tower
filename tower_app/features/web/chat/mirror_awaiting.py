"""AWAITING 显示规则：保留原编号；聊天卡片可按等待对象分组，默认显示不变。"""
import html, json, re

from tower_app.features.web.chat import awaiting_done
from tower_app.features.web.chat.awaiting_items import LINE, PATTERN, split

_CARD = '<div class="aw">'
INDENT_NOTE = re.compile(r"^(?: {2,}|\t)(.*\S)\s*$")
NOTE_BULLET = re.compile(r"^[-*·•]\s+")
NONE = ("", "无", "none", "无。")
EMPTY = '<i class="awend" hidden></i>'  # 写了 AWAITING 但没有等用户的事：mirror_bubbles 换成气泡上的 data-awend，页面靠它知道上一份清单已经了结（见 mirror_ui_awfollow）


def render(text):
    items = split(text)
    return ('<ol class="awaiting-items">' + ''.join('<li>' + html.escape(x) + '</li>' for x in items) + '</ol>') if items else ""


OTHER = re.compile(r"在做|在跑|进行中|跑测试|测试中|待我审|我审|我来审|等\s*(Codex|codex|会话|部署台|总管|客户|测试|CI|构建|对方|别人)|已派|已排")
USER = re.compile(r"等你|你回|要你|^你")
NOACT = re.compile(r"^(?:无需(?:你)?操作|无(?![一-龥A-Za-z0-9]))")  # 不用你拍：留在「在等你」卡里由前端置灰，不当成「在等别人」


def is_other(text):
    """聊天条目是否在等别人；去掉原编号后，要求用户行动的文字优先。"""
    text = LINE.sub("", text, count=1).strip()
    return not NOACT.match(text) and not USER.search(text) and bool(OTHER.search(text))


def _split_notes(text):
    """按行解析带缩进说明的编号项 -> [(题干, [说明行...])]；没有缩进说明行时返回 None（走旧逻辑）。"""
    lines = text.splitlines()
    if not any(INDENT_NOTE.match(ln) for ln in lines):
        return None
    entries = []
    for ln in lines:
        m = INDENT_NOTE.match(ln)
        if m and entries:
            entries[-1][1].append(NOTE_BULLET.sub("", m[1].strip()))
        elif LINE.match(ln):
            entries.append((ln.strip(), []))
        else:
            return None
    return entries or None


def _note_html(notes):
    if not notes:
        return ""
    body = "".join(f'<div class="aw-nl">{html.escape(n)}</div>' for n in notes)
    return f'<button type="button" class="aw-det-btn" aria-expanded="false">详情</button><div class="aw-note" hidden="hidden">{body}</div>'


def _key(item, other):
    """「在等你」的每件带上条目键，页面靠它认哪件已划掉；在等别人的没有「完成」，不带。"""
    return "" if other else f' data-ak="{awaiting_done.key(item)}"'


def _whole(cards):
    """拼起来；只剩在等别人的，补上「清单空了」的标记。"""
    out = "".join(cards)
    return out if '<div class="aw">' in out else out + EMPTY


def chat_cards(text, inline=html.escape):
    """聊天专用分组卡片，保留原序号；单项允许调用方沿用原行内格式；带缩进说明的条目附可展开详情。"""
    text = text.strip()
    if text.lower() in NONE:
        return EMPTY if text else ""  # 只有标头、后面什么都没写的不算清单空了
    noted = _split_notes(text)
    if noted is not None:
        out = []
        for other, cls, title in ((False, "aw", "在等你"), (True, "aw-others", "在等别人")):
            group = [(head, notes) for head, notes in noted if is_other(head) == other]
            if not group:
                continue
            content = ('<ol class="awaiting-items">'
                       + ''.join(f'<li{_key(head, other)}>{html.escape(head)}{_note_html(notes)}</li>' for head, notes in group)
                       + '</ol>')
            fold = '<button type="button" class="awfold" data-awfold="1" aria-expanded="true">收起</button>' if not other else ""
            out.append(f'<div class="{cls}"><b>{title}</b>{fold}{content}</div>')
        return _whole(out)
    items, out = split(text), []
    for other, cls, title in ((False, "aw", "在等你"), (True, "aw-others", "在等别人")):
        group = [x for x in items or [text] if is_other(x) == other]
        if not group:
            continue
        content = ('<ol class="awaiting-items">' + ''.join(f'<li{_key(x, other)}>' + html.escape(x) + '</li>' for x in group)
                   + '</ol>') if items else f'<span{_key(text, other)}>' + inline(text) + '</span>'
        fold = '<button type="button" class="awfold" data-awfold="1" aria-expanded="true">收起</button>' if not other else ""
        out.append(f'<div class="{cls}"><b>{title}</b>{fold}{content}</div>')
    return _whole(out)


def put_away(page):
    """一条回复里的「在等你」卡收起来：页面脚本靠 .aw 认卡，换了名就没有按钮、快捷键和「全部按建议」，不会误触看不见的卡。「在等别人」照旧。
    只有这张卡、没有别的话的回复不收，免得剩一个空气泡。"""
    at = page.find(_CARD)
    if at < 0 or not re.sub(r"<[^>]*>|\s", "", page[:at]):
        return page
    page = page.replace(_CARD, '<div class="aw-away" hidden>')
    return page if " data-awend=" in page[:page.find(">")] else page.replace(" data-id=", ' data-awend="1" data-id=', 1)  # 上一份清单也当了结


CSS = """.awaiting-items.awaiting-items{list-style:none;margin:0;padding:0;white-space:normal;overflow-wrap:anywhere}
.awaiting-items>li{display:list-item;margin:0;padding:0;line-height:1.5}"""

# 同一正则供 Python 和浏览器使用；表驱动测试约束两端拆分结果一致。
JS = "var awaitingPattern=" + json.dumps(PATTERN) + r""";
function awaitingSplit(text){var ms=Array.from(text.matchAll(new RegExp(awaitingPattern,"g"))),out=[];
if(ms.length<2||text.slice(0,ms[0].index).trim())return out;
for(var i=0;i<ms.length;i++){var m=ms[i],mark=m[2],n="①②③④⑤⑥⑦⑧⑨".indexOf(mark)+1||+mark[0];
var s=text.slice(m.index+m[1].length,i+1<ms.length?ms[i+1].index:text.length).replace(/[；\s]+$/,"");
if(n!==i+1||!s.slice(mark.length).trim())return [];out.push(s)}return out}
function awaitingHTML(items,E){return '<ol class="awaiting-items">'+items.map(function(x){return '<li>'+E(x)+'</li>'}).join('')+'</ol>'}
"""
