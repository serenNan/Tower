"""mirror_mdlayout.py — 讲解页的固定版式：会话在 md 里用 `::: 名称` … `:::` 圈一段，这里排成图文并茂的样子（mirror_mdpage 渲染、讲解页检查脚本共用）。
写法见 skills/explainer-page/SKILL.md「版式」一节：
- 对比：每个 `###` 一栏，列表是一行行的情况，引用是结果（第一行加粗，第二行起是说明）；第一栏标题以「以前 / 改前」这类词开头才上红绿色，否则两栏平等。
- 标图：一张图 + 编号说明；说明末尾的 `{左,上,宽,高}`（占图的百分比）在图上画框，点哪条亮哪个。
- 时间条：`- 情况：第一段 | + 好的那段 | ! 急的那段`。
- 并排：几张图挨着放，图注取图片的说明文字。
- 「要你拍的事」里 `事项：甲（建议）/ 乙 —— 理由` 排成带按钮的卡片（页面里用了任一版式才转，旧页照旧）。
只改 markdown-it 的 token，不碰原文件；输出里凡是来自原文的字都经过转义或 md.renderInline。"""
import html
import re

NAMES = ("对比", "标图", "时间条", "并排")
OPEN = re.compile(r":{3,}[ \t]*([^\s:`]+)[ \t]*")
CLOSE = re.compile(r":{3,}")
BEFORE = re.compile(r"(以前|之前|改前|原来|原先|旧|修改前|现状)")
BOX = re.compile(r"\s*\{\s*([\d.]+)\s*[,，]\s*([\d.]+)\s*[,，]\s*([\d.]+)\s*[,，]\s*([\d.]+)\s*\}\s*$")
SEP = r"(?:：|:(?!//)(?!(?<=\d:)\d))"  # 冒号；网址的 :// 和时间 12:30 里的不算
KEY = re.compile(r"((?:[^：:`\[\]<>|｜]|(?<=\d):(?=\d)){1,16})" + SEP + r"\s*(\S.*)", re.S)
OUT = r"(?=(?:[^`]*`[^`]*`)*[^`]*$)"  # 只认反引号外面的分隔符
FENCE = re.compile(r"(?:(?:[-*+]|\d+[.)]|>)\s+)*(`{3,}(?!.*`)|~{3,})")  # 列表里开的围栏也认；一行里成对的是行内代码
ASK = re.compile(r"(.{2,80}?)" + SEP + r"\s*(.+?)(?:\s*(?:——|--|。)\s*(.*))?", re.S)
OPT_MAX, OPT_LEN = 4, 18


def _rule(state, start, end, silent):
    if state.is_code_block(start):
        return False
    line = lambda n: state.src[state.bMarks[n] + state.tShift[n]:state.eMarks[n]].strip()
    m = OPEN.fullmatch(line(start))
    if not m:
        return False
    if silent:
        return True
    stop, closed, fence = end, False, ""
    for n in range(start + 1, end):  # 找收尾：出了所在的列表项、又开了一段新版式，都算没收尾，停在那里，不能把后面的正文吞掉
        s = line(n)
        if s and state.sCount[n] < state.blkIndent or not fence and OPEN.fullmatch(s):
            stop = n
            break
        f = FENCE.match(s)
        if fence:
            fence = "" if not s.strip(fence[0]) and len(s) >= len(fence) else fence
        elif f:
            fence = f[1]
        elif CLOSE.fullmatch(s):
            stop, closed = n, True
            break
    tok = state.push("layout_open", "div", 1)
    tok.meta = {"name": m[1], "closed": closed}
    tok.map = [start, stop]
    old, state.lineMax = state.lineMax, stop
    parent, state.parentType = state.parentType, "layout"
    state.md.block.tokenize(state, start + 1, stop)
    state.lineMax, state.parentType = old, parent
    state.push("layout_close", "div", -1)
    state.line = stop + 1 if closed else stop
    return True


def install(md):
    md.block.ruler.before("fence", "layout", _rule, {"alt": ["paragraph", "reference", "blockquote", "list"]})
    for name in ("layout_open", "layout_close"):  # 没经过 transform 也别报错
        md.add_render_rule(name, lambda self, toks, i, o, e: "<div>\n" if toks[i].nesting > 0 else "</div>\n")
    return md


def used(toks):
    """页面里用到的版式：[(名称, 有没有收尾)]。"""
    return [(t.meta["name"], t.meta["closed"]) for t in toks if t.type == "layout_open"]


def raw(content):
    from markdown_it.token import Token
    t = Token("html_block", "", 0)
    t.content = content
    return t


def _esc(s):
    return html.escape(str(s), quote=True)


def _kv(text, md):
    """「标签：内容」-> 左右两格；不是这个样子就原样一格。"""
    m = KEY.fullmatch(text.strip())
    if not m or m[1].count("**") % 2:
        return f'<span class="v">{md.renderInline(text)}</span>'
    return f'<span class="k">{md.renderInline(m[1])}</span><span class="v">{md.renderInline(m[2])}</span>'


def _images(toks):
    """抽走图片 -> (图片 token 列表, 剩下的 token)；只有图片的段落整段拿掉。"""
    pics, rest, i = [], [], 0
    while i < len(toks):
        t = toks[i]
        if t.type == "paragraph_open" and toks[i + 1].type == "inline":
            kids = toks[i + 1].children or []
            got = [c for c in kids if c.type == "image"]
            if got and not any(c.type not in ("image", "softbreak", "hardbreak") and c.content.strip() for c in kids):
                pics += got
                i += 3
                continue
        rest.append(t)
        i += 1
    return pics, rest


def _img(t):
    return f'<img src="{_esc(t.attrGet("src") or "")}" alt="{_esc(t.content)}">'


def _items(toks, md, fn):
    """最外层列表每一条的第一段交给 fn(原文) -> html；别的照旧。"""
    out, depth, fresh = [], 0, False
    for i, t in enumerate(toks):
        if t.type == "list_item_open":
            depth += 1
            fresh = depth == 1
        elif t.type == "list_item_close":
            depth -= 1
        elif t.type == "inline" and fresh and depth == 1:
            fresh = False
            t = raw(fn(t.content, out))
            out[-1].hidden = toks[i + 1].hidden = True
        out.append(t)
    return out


def _results(toks, md):
    """引用里第一行是结果（加粗），后面是说明；写成 `**结果**说明` 也认（中文标点挨着 ** 时标准写法会失灵）。"""
    for i, t in enumerate(toks):
        if t.type == "blockquote_open" and i + 2 < len(toks) and toks[i + 2].type == "inline":
            text = toks[i + 2].content.strip()
            m = re.fullmatch(r"\*\*(.+?)\*\*\s*(.*)", text, re.S)
            head, rest = m.groups() if m else (text.split("\n", 1) + [""])[:2]
            toks[i + 2] = raw(f"<strong>{md.renderInline(head)}</strong>{md.renderInline(rest)}")
    return toks


def _vs(toks, md):
    heads = [i for i, t in enumerate(toks) if t.type == "heading_open"]
    if not heads:
        return toks
    title = lambda i: toks[i + 1].content.strip()
    tone = " ba" if BEFORE.match(title(heads[0])) else ""
    out = toks[:heads[0]] + [raw(f'<div class="ly-vs{tone}">\n')]
    for n, i in enumerate(heads):
        stop = heads[n + 1] if n + 1 < len(heads) else len(toks)
        out.append(raw(f'<div class="ly-side"><div class="ly-t" role="heading" aria-level="3">{md.renderInline(title(i))}</div>\n'))
        out += _results(_items(toks[i + 3:stop], md, lambda s, _: _kv(s, md)), md) + [raw("</div>\n")]
    return out + [raw("</div>\n")]


def _pins(toks, md):
    pics, rest = _images(toks)
    if not pics:
        return toks
    boxes, n = [], 0

    def note(text, out):
        nonlocal n
        n += 1
        m = BOX.search(text)
        if m:
            vals = [min(100.0, float(x)) if x.count(".") < 2 and x != "." else 0.0 for x in m.groups()]
            boxes.append((n, vals))
            text = text[:m.start()]
            out[-2].attrSet("data-pin", str(n))  # 列表项本身（前一个是它的段落）
            out[-2].attrSet("tabindex", "0")
        return _kv(text, md)
    notes = _items(rest, md, note)
    for t in notes:
        if t.type == "ordered_list_open" and t.level == rest[0].level:
            t.attrJoin("class", "ly-notes")
    pins = "".join(f'<span class="ly-pin" data-n="{i}" style="left:{v[0]:g}%;top:{v[1]:g}%;width:{v[2]:g}%;height:{v[3]:g}%"></span>' for i, v in boxes)
    cap = f'<p class="ly-cap">{_esc(pics[0].content)}</p>' if pics[0].content.strip() else ""
    return [raw(f'<div class="ly-pair"><div class="ly-fig"><div class="ly-shot">{_img(pics[0])}{pins}</div>{cap}</div>\n<div class="ly-side2">\n'),
            *notes, raw("</div></div>\n"), *([raw(_row(pics[1:], md))] if pics[1:] else [])]


def _row(pics, md):
    figs = "".join(f'<figure>{_img(t)}<figcaption>{_kv(t.content, md) if t.content.strip() else ""}</figcaption></figure>' for t in pics)
    return f'<div class="ly-row">{figs}</div>\n'


def _time(toks, md):
    def line(text, _):
        m = KEY.fullmatch(text.strip())
        key, rest = (m[1], m[2]) if m else ("", text)
        segs = []
        for s in filter(None, (x.strip() for x in re.split(r"[|｜]" + OUT, rest))):
            tone = {"+": "ok", "!": "hot", "！": "hot"}.get(s[0], "")
            s = s[1:].strip() if tone else s
            segs.append(f'<div class="sg {tone}" style="flex-grow:{max(4, min(len(s), 24))}">{md.renderInline(s)}</div>')
        return (f'<div class="k">{md.renderInline(key)}</div>' if key else "") + f'<div class="ly-bar">{"".join(segs)}</div>'
    return [raw('<div class="ly-time">\n'), *_items(toks, md, line), raw("</div>\n")]


def _group(toks, md):
    pics, rest = _images(toks)
    return [raw(_row(pics, md)), *rest] if pics else toks


MAKE = {"对比": _vs, "标图": _pins, "时间条": _time, "并排": _group}


def transform(toks, md):
    """把每段版式换成排好的样子；名字不认识的当普通一段显示。"""
    out, i = [], 0
    while i < len(toks):
        if toks[i].type != "layout_open":
            out.append(toks[i])
            i += 1
            continue
        depth, j = 1, i + 1
        while depth:
            depth += {"layout_open": 1, "layout_close": -1}.get(toks[j].type, 0)
            j += 1
        inner = transform(toks[i + 1:j - 1], md)
        make = MAKE.get(toks[i].meta["name"])
        out += make(inner, md) if make else inner
        i = j
    return out


def ask_parts(text):
    """「事项：甲（建议）/ 乙 —— 理由」-> (事项, [选项], 理由)；不是这个写法返回 None。"""
    m = ASK.fullmatch(text.replace("**", "").strip())
    if not m:
        return None
    opts = [x.replace("`", "").strip() for x in re.split(r"\s*/\s*" + OUT, m[2])]
    clear = "（建议）" in m[2] or re.search(r"\s/\s", m[2])  # 路径、网址里的斜杠不算选项
    if not clear or not 2 <= len(opts) <= OPT_MAX or any(not x or len(x) > OPT_LEN or re.search(r"[，；|]", x) for x in opts):
        return None
    return m[1].strip(), opts, (m[3] or "").strip()


def ask_items(toks, md):
    """「要你拍的事」那一节的 token：能认出选项的每条排成问题 + 理由 + 按钮（拍板卡接管 .decide）。"""
    def item(text, _):
        got = ask_parts(text)
        if not got:
            return f"<p>{md.renderInline(text)}</p>"
        q, opts, why = got
        btns = "".join(f'<button type="button" class="ao{" rec" if "建议" in o else ""}">{_esc(o)}</button>' for o in opts)
        return (f'<p class="aq">{md.renderInline(q)}</p>' + (f'<p class="aw">{md.renderInline(why)}</p>' if why else "")
                + f'<div class="decide" data-inline data-q="{_esc(q)}" data-opts="{_esc("|".join(opts))}">{btns}</div>')
    return _items(toks, md, item)


CSS = """
main.ly{max-width:1000px;padding-top:26px}
.ly>p,.ly>ul,.ly>ol{max-width:44em}
.ly>h1{margin:0 0 8px;color:var(--mute);font-size:var(--fz-s);font-weight:500}
.ly>h2{margin:3em 0 .3em;font-size:calc(var(--fz)*1.36);line-height:1.38;font-weight:650;text-wrap:balance}
.ly>h2.hero{margin:0 0 .4em;max-width:22em;color:var(--fg);font-size:calc(var(--fz)*1.9);line-height:1.3;letter-spacing:-.01em}
.ly>h2.hero+p{max-width:38em;color:var(--mute);font-size:calc(var(--fz)*1.06)}
.ly>h2:not(.hero)+p:not(:has(img)){margin-bottom:16px;color:var(--mute)}
.ly section.ask{margin:22px 0 0;padding:14px 16px;border-width:1px;border-radius:var(--r-lg)}
.ly section.ask>h2{margin:0 0 8px;font-size:1em}.ly section.ask>h2+p{margin:0}
.ly .ask>ol,.ly .ask>ul{margin:0;padding:0;list-style:none}.ly .ask li{padding:0}.ly .ask li+li{margin-top:12px;padding-top:12px;border-top:1px solid var(--youline,var(--line))}
.ly .ask li>p{margin:0}.ly .aq{font-weight:600}.ly .aw{color:var(--mute);font-size:var(--fz-s)}
.ly .decide{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}.ly .decide .dc-card{flex:1;margin:0;padding:0;border:0;background:none}
.ly .ao,.ly .dc-o{display:inline-flex;align-items:center;justify-content:center;min-height:34px;padding:0 14px;border:0;border-radius:var(--r-sm);background:color-mix(in srgb,var(--fg) 9%,transparent);color:var(--fg);font:500 var(--fz-s)/1.3 var(--sans);cursor:pointer}
.ly :is(.ao,.dc-o):hover:not(:disabled,.on){background:color-mix(in srgb,var(--fg) 16%,transparent)}
.ly .decide:not(:has(.on)) .rec:not(:disabled),.ly .decide:not(:has(.on)) .dc-o[data-v*="建议"]:not(:disabled){background:var(--fg);color:var(--bg);font-weight:600}
.ly .ao.on,.ly .dc-o.on{background:var(--you);color:var(--you-fg,var(--bg));font-weight:600}.ly .ao:disabled{cursor:default}
.ly-vs,.ly-pair,.ly-row,.ly-time{margin:6px 0 14px}.ly>h2+div{margin-top:14px}
.ly-vs{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:16px}
.ly-side{display:flex;flex-direction:column;min-width:0;padding:16px;border:1px solid var(--line);border-radius:var(--r-lg);background:var(--card)}
.ly-t{margin:0 0 12px;font-weight:650}
.ly-side>p{margin:0 0 8px}.ly-side>p>img{display:block;margin:0 auto}
.ly-side>ul,.ly-side>ol{margin:0;padding:0;list-style:none}
.ly-side li{display:flex;flex-wrap:wrap;gap:0 14px;margin:0 0 8px;padding:9px 12px;border-radius:var(--r);background:color-mix(in srgb,var(--fg) 5%,transparent)}
.ly-side li>.k{font-weight:500}.ly-side li>.k+.v{margin-left:auto;color:var(--mute);font-size:var(--fz-s);line-height:1.85}
.ly-side blockquote{position:relative;margin:auto 0 0;padding:11px 12px;border:0;border-radius:var(--r);background:color-mix(in srgb,var(--fg) 7%,transparent);color:var(--fg)}
.ly-side :is(ul,ol):has(+blockquote){margin-bottom:26px}
.ly-side :is(ul,ol)+blockquote::before{content:"";position:absolute;left:50%;top:-20px;width:8px;height:8px;border:solid var(--faint);border-width:0 2px 2px 0;transform:translateX(-50%) rotate(45deg)}
.ly-side blockquote p{margin:0}.ly-side blockquote strong{display:block;color:inherit}
.ba>.ly-side:first-child .ly-t{color:var(--mute)}.ba>.ly-side:first-child blockquote{background:var(--del-bg)}.ba>.ly-side:first-child blockquote strong{color:var(--del-fg)}
.ba>.ly-side:last-child{border-color:color-mix(in srgb,var(--run) 50%,var(--line))}.ba>.ly-side:last-child .ly-t,.ba>.ly-side:last-child blockquote strong{color:var(--add-fg)}.ba>.ly-side:last-child blockquote{background:var(--add-bg)}
.ly-pair{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:30px;align-items:center}
.ly-fig{justify-self:center;max-width:100%}.ly-shot{position:relative;width:fit-content;max-width:100%}.ly-shot img{display:block;max-height:640px;width:auto}
.ly-pin{position:absolute;border:2px solid transparent;border-radius:var(--r-sm);pointer-events:none;transition:border-color .15s}
.ly-pin::before{content:attr(data-n);position:absolute;right:-12px;top:-10px;width:22px;height:22px;border-radius:50%;background:var(--fg);color:var(--bg);font:600 13px/22px var(--sans);text-align:center;box-shadow:0 0 0 2px var(--bg)}
.ly-pin.on{z-index:1;border-color:var(--you)}.ly-pin.on::before{background:var(--you);color:var(--you-fg,var(--bg))}
.ly-cap,.ly-row figcaption{margin:8px 2px 0;color:var(--mute);font-size:var(--fz-s)}
.ly-notes{counter-reset:n;display:grid;gap:4px;margin:0;padding:0;list-style:none}
.ly-notes>li{counter-increment:n;position:relative;margin:0;padding:10px 12px 10px 48px;border-radius:var(--r)}
.ly-notes>li::before{content:counter(n);position:absolute;left:12px;top:11px;width:24px;height:24px;border-radius:50%;background:var(--fg);color:var(--bg);font:600 13px/24px var(--sans);text-align:center}
.ly-notes>li>.k{display:block;font-weight:600}.ly-notes>li>.k+.v{color:var(--mute)}
.ly-notes>li[data-pin]{cursor:pointer}.ly-notes>li.on,.ly-notes>li[data-pin]:hover{background:var(--sunk)}.ly-notes>li:focus-visible{outline:2px solid var(--done);outline-offset:2px}
.ly-row{display:flex;flex-wrap:wrap;justify-content:center;gap:18px 26px}.ly-row figure{flex:0 1 auto;min-width:0;max-width:calc(50% - 13px);margin:0}.ly-row figure:only-child{max-width:100%}
.ly-row img{display:block;max-height:560px;width:auto}.ly-row .k{margin-right:.6em;color:var(--fg);font-weight:600}
.ly-time{padding:4px 18px;border:1px solid var(--line);border-radius:var(--r-lg);background:var(--card)}.ly-time>ul,.ly-time>ol{margin:0;padding:0;list-style:none}
.ly-time li{display:grid;grid-template-columns:9em minmax(0,1fr);gap:16px;align-items:center;margin:0;padding:13px 0}.ly-time li+li{border-top:1px solid var(--line)}.ly-time .k{font-weight:600}.ly-time .ly-bar:only-child{grid-column:1/-1}
.ly-bar{display:flex;overflow:hidden;border-radius:var(--r-sm);font-size:var(--fz-s);line-height:1.4}.ly-bar .sg{flex:1 1 0;min-width:4.5em;padding:9px 11px;background:color-mix(in srgb,var(--fg) 6%,transparent);color:var(--mute)}
.ly-bar .ok{background:var(--add-bg);color:var(--add-fg);font-weight:600}.ly-bar .hot{background:var(--del-bg);color:var(--del-fg);font-weight:600}
#ly-say{position:fixed;left:50%;bottom:20px;z-index:9999;transform:translateX(-50%);width:max-content;max-width:calc(100% - 32px);padding:9px 14px;border-radius:var(--r);background:var(--fg);color:var(--bg);font-size:var(--fz-s)}
@media(max-width:680px){main.ly{padding-top:18px}.ly>h2{margin-top:2.3em;font-size:calc(var(--fz)*1.25)}.ly>h2.hero{font-size:calc(var(--fz)*1.55)}.ly-vs,.ly-pair{grid-template-columns:minmax(0,1fr)}.ly-pair{gap:12px}.ly-time li{grid-template-columns:minmax(0,1fr);gap:8px}
.ly .ao,.ly .dc-o{flex:1 1 40%;min-height:42px}.ly-row{gap:12px}.ly-row figure{max-width:calc(50% - 6px)}.ly-row.wide figure{max-width:100%}}
@media(prefers-reduced-motion:reduce){.ly-pin{transition:none}}"""

# 标图点说明亮框；并排的横图在手机上改成上下放；拍板按钮：阅读页由拍板卡接管，会话页左侧阅读区放进待发列表，别处（单独打开、分享）只看不点。
JS = r"""<script>(function(){
function all(s,r){return[].slice.call((r||document).querySelectorAll(s))}
all(".ly-pair").forEach(function(p){var ls=all("li[data-pin]",p);function on(li){ls.forEach(function(x){x.classList.toggle("on",x===li);if(x===li)x.setAttribute("aria-current","true");else x.removeAttribute("aria-current")});
all(".ly-pin",p).forEach(function(x){x.classList.toggle("on",!!li&&x.dataset.n===li.dataset.pin)})}
ls.forEach(function(li){li.addEventListener("click",function(){on(li)});li.addEventListener("keydown",function(e){if(e.target===li&&(e.key==="Enter"||e.key===" ")){e.preventDefault();on(li)}})});if(ls[0])on(ls[0])});
all(".ly-row").forEach(function(r){function f(){r.classList.toggle("wide",all("img",r).some(function(i){return i.naturalWidth>i.naturalHeight}))}f();all("img",r).forEach(function(i){i.addEventListener("load",f)})});
var tip,tm;function say(s){if(!tip){tip=document.createElement("div");tip.id="ly-say";tip.className="dv-ui";tip.setAttribute("role","status");document.body.appendChild(tip)}tip.textContent=s;tip.hidden=false;clearTimeout(tm);tm=setTimeout(function(){tip.hidden=true},3500)}
var C=null,R=false;try{if(parent!==window){C=parent.tnComposer||null;R=!!parent.Decide}}catch(e){}
if(!R)all(".decide[data-inline]").forEach(function(d){var bs=all(".ao",d);if(!C){bs.forEach(function(b){b.disabled=true;b.title="在会话页或讲解页列表里打开才能选"});return}
bs.forEach(function(b){b.addEventListener("click",function(){var had=d.querySelector(".on"),t=Date.now();if(had===b&&t-(d.at||0)<2000)return;d.at=t;if(had===b)had=null;  // 连点算一次；隔一会儿再点同一个：可能在待发列表里删掉了，重新放进去
if(!C.addQuote(d.dataset.q,(had?"改选：":"选：")+b.textContent+(had?"（以这条为准）":""),document.title)){say("没放进去：这个会话现在不能输入");return}
bs.forEach(function(x){x.classList.toggle("on",x===b)});say("已放进输入框上方的待发列表，你看过再发")})})})})();</script>"""
