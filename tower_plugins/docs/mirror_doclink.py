"""将已渲染 HTML 中绝对路径 /.local/handoff/*.html|*.md（md 须带讲解页标记）转为阅读器卡片，须经 mirror_materials.info 校验。"""
import html
import re
from urllib.parse import quote

import tower_app.features.web.chat.mirror_materials as mirror_materials
import tower_app.features.web.home.stage_bar as stage_bar


from tower_app.features.web.core.mirror_html_scan import CODE, PARTS

SVG = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 2H6v20h12V6zM14 2v5h5M9 12h6M9 16h6"/></svg>'
PATH = re.compile(r'(?<![\w/])/(?:[^\s<>]*/)?\.local/handoff/[^\n<>]*?\.(?:html|md)(?![\w.])', re.I)


KEY_ATTR = re.compile(r'<a\b[^>]*\bclass="doclink"[^>]*\bdata-doc-key="([^"]+)"', re.I)


def _card(path, frm):
    path = html.unescape(path)
    if not path.startswith("/") or "/.local/handoff/" not in path or not path.lower().endswith((".html", ".md")) or not stage_bar.is_page(path):
        return None
    d = mirror_materials.info(path)
    if not d:
        return None
    url = f'/docs/r?doc={quote(d["key"], safe="")}&from={quote(frm, safe="")}'
    return (f'<a class="doclink" href="{url}" data-doc-key="{html.escape(d["key"], quote=True)}" '
            f'data-doc-url="{html.escape(d["url"], quote=True)}" '
            f'data-doc-title="{html.escape(d["title"], quote=True)}">'
            f'{SVG}<span>讲解页 · {html.escape(d["title"])}</span></a>')


def extract_keys(rendered_html):
    """从已渲染气泡 HTML 中提取合法 doclink 卡片的栏目/相对路径 key（保持去重顺序）。"""
    if not rendered_html or "data-doc-key=" not in rendered_html:
        return []
    seen, out = set(), []
    for raw in KEY_ATTR.findall(rendered_html):
        key = html.unescape(raw)
        if key and key not in seen:
            seen.add(key)
            out.append(key)
    return out


def cards(text, frm="/"):
    """只替换普通文本或完整 code 中的有效 HTML 讲解页路径，保留其余 HTML。"""
    out = []
    for i, part in enumerate(PARTS.split(text)):
        if i % 2:
            code = CODE.fullmatch(part)
            out.append((_card(code[1], frm) if code else None) or part)
        else:
            out.append(PATH.sub(lambda m: _card(m[0], frm) or m[0], part))
    return "".join(out)
