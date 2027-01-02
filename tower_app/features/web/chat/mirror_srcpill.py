"""mirror_srcpill.py — 用户气泡里行首的来源前缀〔等你〕/〔引用〕/〔任务〕渲成灰色小胶囊（样式同待发小条的 .pdtag）。
前缀由前端 pdCompose 拼进消息，只认这三个且只在行首（引文行 `> 〔…〕`、正文中间的〔…〕不动，``` 代码块里也不动）。
服务端：mark() 把行首前缀换成私用区哨兵 → mirror_md 照常渲染（引用块、换行）→ pills() 把哨兵换成 <span class="src">；
前端乐观气泡（刚发出还没回流）用同样规则的 srcFill() 画，两边显示一致。
胶囊里的〔〕用 display:none 留在 textContent 里，上一问/下一问、预览这类读 textContent 的地方仍是原文。"""
import re

NAMES = ("等你", "引用", "任务", "讲解页")
_CLS = {"等你": "src-wait", "引用": "src-quote", "任务": "src-task", "讲解页": "src-doc"}
_LINE = re.compile(r"^〔(等你|引用|任务|讲解页)〕", re.M)
_MARK = re.compile("(等你|引用|任务|讲解页)")


def mark(text):
    """行首前缀 -> 哨兵（跳过 ``` 代码块）。没有前缀原样返回。
    入口先去掉用户自己带的哨兵字符，这样渲染后的 HTML 里出现的哨兵一定是我们放的，pills() 不会把 span 塞进 href/data-raw 属性。"""
    text = text.replace("", "").replace("", "")
    if "〔" not in text:
        return text
    out, fenced = [], False
    for ln in text.split("\n"):
        if ln.strip().startswith("```"):
            fenced = not fenced
        out.append(ln if fenced else _LINE.sub(lambda m: f"{m[1]}", ln))
    return "\n".join(out)


def pills(html_text):
    return _MARK.sub(lambda m: f'<span class="src {_CLS[m[1]]}"><i>〔</i>{m[1]}<i>〕</i></span>', html_text)


SRC_CSS = """.src{display:inline-block;margin-right:6px;padding:0 7px;border:1px solid var(--line);border-radius:999px;background:var(--sunk);color:var(--mute);font-size:11px;font-weight:600;line-height:1.7;vertical-align:1px}
.src i{display:none}
.src-wait{background:color-mix(in srgb,var(--wait) 10%,var(--bg))!important;border-color:color-mix(in srgb,var(--wait) 24%,var(--line))!important;color:color-mix(in srgb,var(--wait) 76%,var(--fg))!important}
.src-quote{background:color-mix(in srgb,var(--done) 10%,var(--bg))!important;border-color:color-mix(in srgb,var(--done) 24%,var(--line))!important;color:color-mix(in srgb,var(--done) 76%,var(--fg))!important}
.src-task{background:color-mix(in srgb,var(--run) 10%,var(--bg))!important;border-color:color-mix(in srgb,var(--run) 24%,var(--line))!important;color:color-mix(in srgb,var(--run) 76%,var(--fg))!important}
.src-doc{background:color-mix(in srgb,var(--acc) 10%,var(--bg))!important;border-color:color-mix(in srgb,var(--acc) 24%,var(--line))!important;color:color-mix(in srgb,var(--acc) 76%,var(--fg))!important}"""

SRC_JS = r"""
// 乐观气泡：规则同服务端 mirror_srcpill（行首〔等你〕/〔引用〕/〔任务〕/〔讲解页〕→ 彩色胶囊；「> 」连续行 → 引用块；空行分段）；没有前缀就还是纯文本
var SRC_RE=/^〔(等你|引用|任务|讲解页)〕/,SRC_CLS={"等你":"src-wait","引用":"src-quote","任务":"src-task","讲解页":"src-doc"};
function srcLine(p,l){var m=SRC_RE.exec(l);if(m){var s=document.createElement("span");s.className="src "+SRC_CLS[m[1]];
[["i","〔"],[null,m[1]],["i","〕"]].forEach(function(x){if(x[0]){var i=document.createElement("i");i.textContent=x[1];s.appendChild(i)}else s.appendChild(document.createTextNode(x[1]))});p.appendChild(s);l=l.slice(m[0].length)}
p.appendChild(document.createTextNode(l))}
function srcPara(el,lines){var p=document.createElement("p");lines.forEach(function(l,i){if(i)p.appendChild(document.createElement("br"));srcLine(p,l)});el.appendChild(p)}
function srcFill(el,v){if(!/(^|\n)〔(等你|引用|任务|讲解页)〕/.test(v)){el.textContent=v;return}
el.textContent="";v.split(/\n[ \t]*\n/).forEach(function(blk){var ls=blk.split("\n"),buf=[],q=[];
function flush(){if(buf.length)srcPara(el,buf);buf=[];if(q.length){var b=document.createElement("blockquote");srcPara(b,q);el.appendChild(b)}q=[]}
ls.forEach(function(l){if(/^>/.test(l)){if(buf.length){srcPara(el,buf);buf=[]}q.push(l.replace(/^> ?/,""))}else{if(q.length){var b=document.createElement("blockquote");srcPara(b,q);el.appendChild(b);q=[]}buf.push(l)}});flush()})}
"""
