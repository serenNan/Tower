#!/usr/bin/env python3
"""讲解页交付前检查：check_page.py "<页面绝对路径>"（只认 .md；传 .html 判不通过），有「不通过」退出码 1。

.md 按看板同样的方式（markdown-it-py + 看板的版式模块）解析后再查；方案页、结果页要用上至少一种版式，问题单页（首屏有「本单问题」）不强求。手机首屏要另外实测（脚本查不了布局），
用无界面 Chrome 截看板里渲染好的页面：
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --hide-scrollbars \
    --user-data-dir="$TMPDIR/explainer-check" --window-size=375,812 --screenshot="$TMPDIR/p375.png" "http://127.0.0.1:8792/f/<栏目>/<文件名URL编码>"
再按 390,844 截一张，自己看图。
"""
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

LIMIT = 800
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tower_app.features.web.core import mirror_mdlayout as layout  # noqa: E402  跟看板用同一份版式规则

OLD_HEADS = re.compile(r'结论|关键图|背景|改前\s*[/／、和]?\s*改后')  # 栏目名，不是一句看得懂的话


class Page(HTMLParser):
    """收集：标题、折叠外的可见正文、折叠外的小标题、图片地址。关闭的 details 里只算 summary。"""
    VOID = {'meta', 'link', 'img', 'br', 'hr', 'input', 'source', 'col', 'wbr'}

    def __init__(self):
        super().__init__()
        self.stack, self.title, self.text, self.heads, self.images = [], '', [], [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'img' and attrs.get('src'):
            self.images.append(attrs['src'])
        if tag not in self.VOID:
            self.stack.append((tag, tag == 'details' and 'open' not in attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        tags = [t for t, _ in self.stack]
        if 'title' in tags:
            self.title += data
            return
        if 'style' in tags or 'script' in tags or 'body' not in tags:
            return
        folded = any(closed for _, closed in self.stack)
        if folded and 'summary' not in tags:
            return
        self.text.append(data)
        if not folded and tags and tags[-1] in ('h1', 'h2', 'h3', 'strong', 'b', 'summary'):
            self.heads.append(data.strip())


MARK = re.compile(r'\ufeff?\s*<!--\s*讲解页\s*-->')
H1 = re.compile(r'^#[ \t]+(.+?)[ \t#]*$', re.M)


def _md(raw):
    """md -> (可解析的 HTML, 首个 # 标题, 版式问题列表, 用了几处版式, 折叠外的二级标题)；解析规则同看板 mirror_mdpage。"""
    from markdown_it import MarkdownIt
    md = layout.install(MarkdownIt('commonmark', {'html': True}).enable(['table', 'strikethrough']))
    toks = md.parse(raw)
    bad, name, start, heads, fold = [], '', 0, [], 0
    for i, t in enumerate(toks):
        if t.type == 'html_block':
            fold += len(re.findall(r'<details\b', t.content)) - t.content.count('</details>')
        elif t.type == 'heading_open' and t.tag == 'h2' and not fold:
            heads.append(toks[i + 1].content.strip())
        elif t.type == 'layout_open':
            name, start = t.meta['name'], i
            if name not in layout.NAMES:
                bad.append(f'不认识的版式「{name}」，只有：' + '、'.join(layout.NAMES))
            if not t.meta['closed']:
                bad.append(f'「{name}」没有用单独一行 ::: 收尾')
        elif t.type == 'layout_close':
            bad += _layout(name, toks[start + 1:i])
    used = len(layout.used(toks))
    bad += _asks(toks) if used else []
    body = md.renderer.render(layout.transform(toks, md), md.options, {})
    m = H1.search(raw)
    return f'<html><body>{body}</body></html>', (m[1].strip() if m else ''), bad, used, heads


def _asks(toks):
    """待拍里看着像选项、但排不成按钮的。"""
    out, on = [], False
    for i, t in enumerate(toks):
        if t.type in ('heading_open', 'layout_open', 'html_block'):
            on = t.type == 'heading_open' and '要你拍' in toks[i + 1].content
        elif on and t.type == 'inline' and toks[i - 2].type == 'list_item_open' and not layout.ask_parts(t.content) \
                and re.search(r'（建议）|[\u4e00-\u9fff）`]\s*/\s*[\u4e00-\u9fff（`]', t.content):
            out.append(f'待拍「{t.content[:20]}」排不成按钮，写成 事项：选项一（建议）/ 选项二 —— 理由（2–{layout.OPT_MAX} 个，每个 ≤{layout.OPT_LEN} 字）')
    return out


def _layout(name, inner):
    """一段版式里的内容够不够、坐标对不对。"""
    pics = sum(c.type == 'image' for t in inner for c in t.children or [])
    heads = sum(t.type == 'heading_open' for t in inner)
    items = [inner[i + 2].content for i, t in enumerate(inner) if t.type == 'list_item_open' and inner[i + 1].type == 'paragraph_open']
    out = []
    if name == '对比' and heads < 2:
        out.append('「对比」至少两栏，每栏用 ### 开头')
    if name == '标图':
        boxes = [m for m in map(layout.BOX.search, items) if m]
        out += [f'「标图」的框写错了：{m[0]}，要写四个数 {{左,上,宽,高}}' for m in (re.search(r'\{[^{}]*\}\s*$', x) for x in items) if m and not layout.BOX.search(m[0])]
        if pics != 1 or not boxes:
            out.append('「标图」要一张图，加带 {左,上,宽,高} 的编号说明')
        for m in boxes:
            try:
                x, y, w, h = map(float, m.groups())
            except ValueError:
                x = y = w = h = 999
            if x + w > 100.5 or y + h > 100.5 or not w or not h:
                out.append(f'「标图」的框 {m[0].strip()} 超出图片，四个数是占图的百分比')
    if name == '时间条' and not items:
        out.append('「时间条」里要有列表：- 情况：第一段 | 第二段')
    if name == '并排' and pics < 2:
        out.append('「并排」至少两张图')
    return out


def check(path):
    raw = path.read_text(encoding='utf-8')
    is_md = path.suffix.lower() == '.md'
    doc, md_title, bad, used, h2 = _md(raw) if is_md else (raw, '', [], 0, [])
    page = Page()
    page.feed(doc)
    if is_md:
        page.title = md_title
    visible = re.sub(r'\s+', '', ''.join(page.text))
    heads = ' '.join(page.heads)
    css = ' '.join(re.findall(r'<style[^>]*>(.*?)</style>', doc, re.S))
    outside = re.findall(r'(?:src|href)\s*=\s*["\'](https?:)?//[^"\']+', re.sub(r'<a\b[^>]*>', '', doc)) + re.findall(r'@import|url\(\s*["\']?https?:', css)
    missing = [s for s in page.images if not s.startswith(('data:', 'http:', 'https:', '//'))
               and not (path.parent / unquote(s.split('#')[0].split('?')[0])).exists()]
    theme = (('看板讲解页标记', bool(MARK.match(raw)), '第一行要写 <!-- 讲解页 -->，否则看板不当讲解页') if is_md else
             ('固定深色主题', 'color-scheme:dark' in css.replace(' ', '') and 'prefers-color-scheme' not in css, '要有 color-scheme:dark，且不写 prefers-color-scheme'))
    ticket = bool(re.search(r'^[\s>#*\-\d.]*本单问题', raw, re.M))  # 单独一行写的才算，正文里顺口提到不算
    hero = h2[0] if h2 else ''
    stale = [h for h in h2 if OLD_HEADS.fullmatch(h)]
    say = [('结论在折叠外', '结论' in heads, '折叠外没有找到「结论」小标题')] if ticket or not is_md else [
        ('大标题就是结论', bool(hero) and not stale and '要你拍' not in hero, '第一个 ## 直接写结论，别的 ## 各写一句看得懂的话' + ('；现在是栏目名：' + '、'.join(stale) if stale else '')),
        ('用了版式', used > 0, '方案页、结果页至少用一种版式（::: 对比 / 标图 / 时间条 / 并排）')]
    return [
        ('格式是 .md', is_md, '讲解页一律写 .md，不生成 HTML（用 assets/template.md 起稿）'),
        ('标题与文件名一致', page.title.strip() == path.stem, f'{"首个 # 标题" if is_md else "title"}「{page.title.strip()}」，文件名「{path.stem}」'),
        *say,
        ('版式写对了', not bad, '；'.join(bad[:5])),
        ('要你拍的事在折叠外', bool(re.search(r'要你拍|待拍|要拍', heads)), '折叠外没有找到「要你拍的事」；没有也要写「无」'),
        (f'正文不超过 {LIMIT} 字', len(visible) <= LIMIT, f'折叠外可见字 {len(visible)} 个'),
        theme,
        ('没有外链资源', not outside, f'{len(outside)} 处外链脚本、样式、图片或字体'),
        ('图片文件都在', not missing, '找不到：' + '、'.join(missing[:5])),
        ('没有残留占位', '【' not in visible, '折叠外还有【…】占位没填'),
    ]


def main(argv):
    if len(argv) != 2:
        print(__doc__)
        return 2
    path = Path(argv[1])
    try:
        results = check(path)
    except (OSError, UnicodeError, ImportError) as exc:
        print(f'读不了页面：{exc}')
        return 2
    for name, ok, detail in results:
        print(('通过    ' if ok else '不通过  ') + name + ('' if ok else f'：{detail}'))
    return int(any(not ok for _, ok, _ in results))


if __name__ == '__main__':
    sys.exit(main(sys.argv))
