"""mirror_filecard.py — 把已渲染的 AI 消息 HTML 里本机真实存在的 Word/Excel/PPT/PDF/CSV 路径（绝对路径或 ~ 路径）换成文件卡片。

沿用 mirror_doclink 的做法（不碰链接、标签、属性、<script>/<style>；普通文本和整段 <code> 里的路径才认）；不存在、后缀不在 FILE_EXTS 的路径原样保留。
卡片只带路径文本（data-path）；点击由前端 POST /open {"file": 路径}，服务端再校验「已存在 + 白名单后缀」并按「打开方式」配置交给白名单 App，这里不做任何打开。
类型图标走 /open-file-icon/<后缀>.png（WPS 包自带的文档图标），取不到时 CSS 显示后缀字样的通用小标，不自绘图。"""
import html
import os
import re

import tower_app.features.sessions.launch.mirror_open_with as open_with
from tower_app.features.web.core.mirror_html_scan import CODE, PARTS

_EXTS = "|".join(sorted(open_with.FILE_EXTS, key=len, reverse=True))
PATH = re.compile(rf"(?<![\w/~.:])(~?/[^\s<>\"'`，。；、（）()]+?\.(?:{_EXTS}))(?![\w])", re.I)

CSS = """.session-file{display:flex;align-items:flex-end;gap:6px;max-width:100%;width:fit-content;margin:5px 0}
.session-file:has(.sf-file){display:inline-flex;align-items:stretch;gap:0;margin:4px 0;border:1px solid var(--line);border-radius:10px;background:var(--card);vertical-align:middle;overflow:hidden}
.in .session-file a{text-decoration:none}
.sf-file{display:flex;align-items:center;gap:10px;min-height:44px;padding:6px 12px 6px 10px;max-width:100%;min-width:0;box-sizing:border-box;background:none;color:var(--fg)}
.sf-file:hover,.session-file:has(.sf-file) .sf-share:hover{background:var(--sunk)}
.sf-icon{flex:none;width:30px;height:30px;border-radius:8px;display:grid;place-items:center;background:color-mix(in srgb,var(--mute) 12%,transparent);color:var(--mute)}
.sf-icon svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.85;stroke-linecap:round;stroke-linejoin:round}
.sf-icon[data-ak=doc]{background:color-mix(in srgb,#8b5cf6 15%,transparent);color:#8b5cf6}
.sf-icon[data-ak=word]{background:color-mix(in srgb,#2563eb 15%,transparent);color:#2563eb}
.sf-icon[data-ak=excel]{background:color-mix(in srgb,#16a34a 15%,transparent);color:#16a34a}
.sf-icon[data-ak=ppt]{background:color-mix(in srgb,#ea580c 15%,transparent);color:#ea580c}
.sf-icon[data-ak=pdf]{background:color-mix(in srgb,#dc2626 15%,transparent);color:#dc2626}
.sf-info{min-width:0;line-height:1.35}.sf-info b,.sf-info small{display:block}.sf-info b{font-size:14px;font-weight:600;overflow-wrap:anywhere}.sf-info small{margin-top:1px;font-size:11.5px;color:var(--faint)}
.sf-photo{min-width:0;display:block}.chat .in .sf-photo,.chat .in .shots .shot{max-width:min(100%,322px)}.chat .in .sf-photo img,.chat .in .shots .shot img{display:block;max-width:min(100%,320px);--mh:360px;border-radius:12px;object-fit:contain}
.sf-share{display:grid;place-items:center;flex:0 0 32px;height:32px;color:var(--mute);background:var(--sunk);border-radius:50%}.sf-share svg{width:16px;height:16px}
.session-file:has(.sf-file) .sf-share{flex:0 0 38px;height:auto;border-left:1px solid var(--line);border-radius:0;background:none}.session-file:has(.sf-file) .sf-share:hover{color:var(--fg)}
@media (min-width:1100px) and (orientation:landscape){.session-file:has(.sf-file) .sf-share{display:none}}
.fcard{display:inline-flex;align-items:stretch;max-width:100%;margin:4px 0;border:1px solid var(--line);border-radius:10px;background:var(--card);vertical-align:middle;overflow:hidden}
.fcard button{font:inherit;color:inherit;background:none;border:0;cursor:pointer}
.fc-main{display:flex;align-items:center;gap:10px;min-width:0;min-height:44px;padding:6px 12px 6px 10px;text-align:left}.fc-main:hover,.fc-rev:hover{background:var(--sunk)}
.fc-ic{position:relative;flex:none;display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px}
.fc-ic img{width:30px;height:30px;object-fit:contain;display:block}
.fc-ic.noimg img{display:none}.fc-ic.noimg::after{content:attr(data-ext);font:600 9px/1 var(--mono,monospace);text-transform:uppercase;padding:9px 3px;border-radius:8px;background:var(--sunk);color:var(--mute);border:1px solid var(--line)}
.fc-tx{display:flex;flex-direction:column;min-width:0;line-height:1.35}.fc-tx b{font-size:14px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fc-tx small{font-size:11.5px;color:var(--faint);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.fc-rev{flex:none;padding:0 11px;border-left:1px solid var(--line)!important;font-size:12px;color:var(--mute);white-space:nowrap}
.fcard.mb-ok{opacity:.7}.fcard.mb-err{border-color:#d33}"""


def _resolve(text):
    """路径文本 -> (展开后的路径, 后缀)；不是已存在的白名单文件返回 None。"""
    p = os.path.expanduser(text)
    if not p.startswith("/") or "\0" in p:
        return None
    ext = open_with.ext_of(p)
    real = os.path.realpath(p)
    if ext not in open_with.FILE_EXTS or open_with.ext_of(real) not in open_with.FILE_EXTS or not os.path.isfile(real):
        return None
    return p, ext


def _card(raw):
    text = html.unescape(raw)
    hit = _resolve(text)
    if hit is None:
        return None
    p, ext = hit
    home = os.path.expanduser("~")
    where = os.path.dirname(p)
    where = "~" + where[len(home):] if where == home or where.startswith(home + "/") else where
    a = html.escape(text, quote=True)
    return (f'<span class="fcard" data-path="{a}" data-ext="{ext}"><button type="button" class="fc-main" title="{a}">'
            f'<span class="fc-ic" data-ext="{ext}"><img src="/open-file-icon/{ext}.png?s=64" alt="" draggable="false"></span>'
            f'<span class="fc-tx"><b>{html.escape(os.path.basename(p))}</b><small>{html.escape(where)}</small></span></button>'
            '<button type="button" class="fc-rev" title="在 Finder 中显示">在 Finder 中显示</button></span>')


def cards(text):
    if "/" not in text:
        return text
    out = []
    for i, part in enumerate(PARTS.split(text)):
        if i % 2:
            code = CODE.fullmatch(part)
            out.append((_card(code[1]) if code else None) or part)
        else:
            out.append(PATH.sub(lambda m: _card(m[1]) or m[0], part))
    return "".join(out)
