"""handoff 下带讲解页标记的 .md -> 看板配色的 HTML（ui_theme 亮/暗 + 外观 + 配色 Breeze/Aura/Aura Soft，与看板读同一份设置），
供 /f/ 路由走与 .html 讲解页相同的注入与 CSP；各级标题取当前配色的 token 着色。markdown-it-py 缺失时退回 <pre>。
页面里用了 `::: 版式` 的按新样子排（main.ly：第一个 ## 当大标题、图文版式、待拍按钮），见 mirror_mdlayout；没用的旧页结构不变。"""
import html
import re
import sys

import tower_app.features.web.core.mirror_mdlayout as layout
import tower_app.features.web.home.stage_bar as stage_bar
from tower_app.features.web.core.mirror_ui_appearance import HEAD as APPEARANCE
from tower_app.features.web.core.mirror_ui_themes import HEAD as THEMES
from tower_app.features.web.core.ui_theme import TOKENS

try:
    from markdown_it import MarkdownIt
    _MD = layout.install(MarkdownIt("commonmark", {"html": True, "linkify": False}).enable(["table", "strikethrough"]))
    _MD_SAFE = layout.install(MarkdownIt("commonmark", {"html": False, "linkify": False}).enable(["table", "strikethrough"]))
except ImportError:  # 看板解释器没装就照旧给纯文本，不让页面挂掉
    _MD = _MD_SAFE = None
    print("mirror_mdpage: 缺 markdown-it-py，md 讲解页退回纯文本显示", file=sys.stderr)

CSS = TOKENS + """html,body{max-width:100%;overflow-x:hidden}
main{max-width:760px;margin:0 auto;padding:16px 16px 56px;overflow-wrap:anywhere}
h1,h2,h3,h4{line-height:1.4;font-weight:700}
h1{color:var(--acc);font-size:calc(var(--fz)*1.5);margin:0 0 16px;text-wrap:balance}
h2{color:var(--done);font-size:calc(var(--fz)*1.22);margin:32px 0 10px}
h3{color:var(--wait);font-size:1.05em;margin:20px 0 6px}
h4{color:var(--run);font-size:1em;margin:12px 0 4px}
p,ul,ol{margin:0 0 12px;line-height:1.7}li+li{margin-top:5px}a{color:var(--done)}strong{color:var(--acc);font-weight:650}
hr{border:0;border-top:1px solid var(--line);margin:16px 0}
blockquote{margin:0 0 8px;padding:.1em 0 .1em .9em;border-left:3px solid color-mix(in srgb,var(--faint) 70%,transparent);color:var(--mute)}
img{max-width:100%;height:auto;border:1px solid var(--line);border-radius:var(--r-sm)}
em{color:var(--mute)}
table{display:block;max-width:100%;overflow-x:auto;border-collapse:collapse;font-size:var(--fz-c);margin:6px 0 12px}
th,td{border:1px solid var(--line);padding:6px 8px;vertical-align:top;text-align:left}th{background:var(--sunk)}
@media(max-width:600px){th,td{min-width:6em}}
@media(max-width:899px){table{background:linear-gradient(to right,var(--bg) 30%,transparent) 0 0/2.4em 100% no-repeat local,linear-gradient(to left,var(--bg) 30%,transparent) 100% 0/2.4em 100% no-repeat local,linear-gradient(to right,color-mix(in srgb,var(--fg) 22%,transparent),transparent) 0 0/.8em 100% no-repeat scroll,linear-gradient(to left,color-mix(in srgb,var(--fg) 22%,transparent),transparent) 100% 0/.8em 100% no-repeat scroll;background-attachment:local,local,scroll,scroll}}
code{font-family:var(--mono);font-size:.87em;background:var(--code);padding:1px 4px;border-radius:4px}
pre{background:var(--code);border:1px solid var(--line);border-radius:var(--r-sm);padding:10px 12px;overflow-x:auto}pre code{padding:0;background:none}
section.ask{margin:14px 0 10px;padding:2px 14px 8px;border:1.5px solid var(--youline,var(--line));border-radius:var(--r);background:var(--yousoft,var(--card))}
.ask>h2{margin-top:10px;color:var(--you,var(--done))}.ask>ol,.ask>ul{padding-left:1.4em}.ask li{padding:3px 0}
details{background:var(--card);border:1px solid var(--line);border-radius:var(--r);margin:14px 0 8px;padding:0 14px}
details>summary{cursor:pointer;padding:10px 0;font-weight:650}details[open]>summary{border-bottom:1px solid var(--line);margin-bottom:8px}
code,pre,td{cursor:copy}code.cp-ok,pre.cp-ok,td.cp-ok{outline:1.5px solid var(--you,var(--done));outline-offset:1px}
#cp-toast{position:fixed;right:14px;bottom:14px;z-index:9999;padding:6px 12px;border-radius:999px;background:var(--fg);color:var(--bg);font:600 12.5px/1.2 var(--sans);opacity:0;pointer-events:none;transition:opacity .18s}
#cp-toast.on{opacity:.92}""" + layout.CSS

COPY_JS = """<script>(function(){var t=0,el=null;
function toast(s){if(!el){el=document.createElement("div");el.id="cp-toast";document.body.appendChild(el)}el.textContent=s;el.classList.add("on");clearTimeout(t);t=setTimeout(function(){el.classList.remove("on")},1200)}
function cp(text){if(navigator.clipboard&&navigator.clipboard.writeText)return navigator.clipboard.writeText(text).catch(function(){return fb(text)});return fb(text)}
function fb(text){var a=document.createElement("textarea");a.value=text;a.setAttribute("readonly","");a.style.cssText="position:fixed;top:-9999px;opacity:0";document.body.appendChild(a);a.select();try{document.execCommand("copy")}finally{a.remove()}return Promise.resolve()}
document.addEventListener("click",function(e){if(e.target.closest&&e.target.closest("a,button,summary,input,textarea,select"))return;
var sel=window.getSelection&&String(window.getSelection()).trim();if(sel)return;
var hit=e.target.closest&&e.target.closest("code,pre,td");if(!hit)return;
var h=hit;if(hit.querySelector("del.dv")){h=hit.cloneNode(true);h.querySelectorAll("del.dv,.dv-ui").forEach(function(x){x.remove()})}  // 改动对比划掉的旧字不进剪贴板
var txt=(h.innerText||h.textContent||"").trim();if(!txt)return;
cp(txt).then(function(){hit.classList.add("cp-ok");setTimeout(function(){hit.classList.remove("cp-ok")},400);toast("已复制")})})})();</script>"""


def slug(t, seen):
    """标题 -> 稳定 id：小写、去标点（中文保留）、空白变 -，重名加 -2/-3；全是标点返回空（不给 id）。"""
    s = re.sub(r"\s+", "-", re.sub(r"[^\w\s-]", "", t.lower(), flags=re.U).strip()).strip("-")
    if not s:
        return ""
    seen[s] = seen.get(s, 0) + 1
    return s if seen[s] == 1 else f"{s}-{seen[s]}"


def _body(text, md):
    """markdown-it 渲染前过一遍 token：每个标题补 id；「要你拍的事」这一节（到下一个 h1/h2 或版式）包进 <section class="ask">；版式换成排好的样子。
    返回 (html, 是否用了版式)。"""
    toks, seen = md.parse(text), {}
    ly = bool(layout.used(toks))
    out, ask, depth, heads = [], None, 0, []  # ask：待拍那一节的 token，None = 不在这一节里

    def close():
        nonlocal ask
        if ask is not None:
            out.extend([*(layout.ask_items(ask, md) if ly else ask), layout.raw("</section>\n")])
        ask = None
    for i, t in enumerate(toks):
        if t.type == "layout_open":
            close()
            depth += 1
        elif t.type == "layout_close":
            depth -= 1
        elif ly and ask is not None and (t.type == "html_block" and t.content.lstrip().startswith("<details")
                                         or t.type == "paragraph_open" and t.level == 0 and any(c.type == "image" for c in toks[i + 1].children or [])):
            close()  # 折叠块、配图不算待拍的内容
        elif t.type == "heading_open" and not depth:
            if t.tag in ("h1", "h2"):
                close()
                heads.append(t.tag)
                if ly and heads == ["h1", "h2"]:
                    t.attrSet("class", "hero")
            plain = "".join(c.content for c in (toks[i + 1].children or []) if c.type in ("text", "code_inline"))
            if sid := slug(plain, seen):
                t.attrSet("id", sid)
            if t.tag == "h2" and "要你拍" in plain:
                out.append(layout.raw('<section class="ask">\n'))
                ask = []
        (out if ask is None else ask).append(t)
    close()
    return md.renderer.render(layout.transform(out, md), md.options, {}), ly


def render(data, *, allow_html=True):
    """bytes(.md) -> bytes(完整 HTML 文档)。allow_html=False 时转义原文内嵌 HTML，供普通报告安全阅读。"""
    text = data.decode("utf-8", "replace")
    md = _MD if allow_html else _MD_SAFE
    body, ly = _body(text, md) if md else (f"<pre>{html.escape(text)}</pre>", False)
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">'
            f'<title>{html.escape(stage_bar.md_title(text))}</title>{APPEARANCE}{THEMES}<style>{CSS}</style></head>'
            f'<body><main{" class=ly" if ly else ""}>{body}</main>{COPY_JS}{layout.JS if ly else ""}</body></html>').encode()
