"""mirror_ui_lineicon.py — 伪元素里用的线条图标（描边 1.8，和顶栏图标同一套），跟着文字颜色走，代替各端字形不一的表情符号。"""
from urllib.parse import quote

CLOCK = '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>'
PEN = '<path d="M4 20l1-4.2L16.2 4.6a1.7 1.7 0 0 1 2.4 0l.8.8a1.7 1.7 0 0 1 0 2.4L8.2 19z"/><path d="M14.5 6.3l3.2 3.2"/>'
CHEV = '<path d="m9 6 6 6-6 6"/>'
GO = '<path d="M7 17 17 7M9 7h8v8"/>'


def css(shape, size):
    """一段伪元素声明：size 见方，用当前文字色填出线条。"""
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#000" stroke-width="1.8" '
           f'stroke-linecap="round" stroke-linejoin="round">{shape}</svg>')
    mask = f"url(\"data:image/svg+xml,{quote(svg, safe='')}\") center/contain no-repeat"
    return f'content:"";flex:none;width:{size};height:{size};background:currentColor;-webkit-mask:{mask};mask:{mask}'
