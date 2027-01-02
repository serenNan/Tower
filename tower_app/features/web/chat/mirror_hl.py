"""mirror_hl.py — diff 行的轻量语法着色：按文件后缀选语言，只染 注释 / 字符串 / 数字 / 关键字 / 函数名，
和 mirror_wdiff 的词级变动标记（<em>）叠加。每行单独染，不跨行（多行字符串、块注释只染到本行为止）；不认识的后缀退回纯文字。"""
import html
import re
from pathlib import Path

from tower_app.features.web.chat.mirror_wdiff import mark_html

MAX_LEN = 1500
STR = r"\"(?:\\.|[^\"\\])*\"?|'(?:\\.|[^'\\])*'?|`(?:\\.|[^`\\])*`?"
NUM = r"\b\d[\d_]*(?:\.\d+)?(?:px|em|rem|%|s|ms)?\b"
CALL = r"\b[A-Za-z_]\w*(?=\()"


def _kw(words):
    return r"\b(?:" + "|".join(words.split()) + r")\b"


PY = _kw("def class return if elif else for while in not and or is import from as with try except finally raise pass break continue lambda yield async await global del assert True False None self cls")
JS = _kw("const let var function return if else for while of in import from export default class new await async try catch finally throw typeof instanceof switch case break continue this null undefined true false")
SH = _kw("if then else elif fi for do done while case esac function in export local return")


def _spec(comment, kw, extra=""):
    parts = [("hc", comment), ("hs", STR), ("hn", NUM)]
    if extra:
        parts.append(("hb", extra))
    parts += [("hk", kw), ("hf", CALL)]
    return re.compile("|".join(f"(?P<{k}>{p})" for k, p in parts))


SPECS = {
    "py": _spec(r"#.*", PY, r"@\w+"),
    "js": _spec(r"//.*", JS),
    "sh": _spec(r"#.*", SH, r"\$\{?\w+\}?"),
    "css": _spec(r"/\*.*?(?:\*/|$)", r"@[\w-]+|\b(?:important|var|calc)\b", r"--[\w-]+|#[0-9a-fA-F]{3,8}\b"),
    "json": re.compile(r"(?P<hf>\"(?:\\.|[^\"\\])*\"(?=\s*:))|(?P<hs>\"(?:\\.|[^\"\\])*\"?)|(?P<hn>-?\d[\d.]*)|(?P<hk>\b(?:true|false|null)\b)"),
    "html": re.compile(r"(?P<hc><!--.*?(?:-->|$))|(?P<hs>" + STR + r")|(?P<hk></?[A-Za-z][\w-]*|/?>)"),
    "md": re.compile(r"(?P<hk>^\s*#{1,6}\s.*|^\s*[-*]\s)|(?P<hs>`[^`]*`?)|(?P<hn>\*\*[^*]+\*\*)"),
}
EXT = {"py": "py", "js": "js", "jsx": "js", "ts": "js", "tsx": "js", "mjs": "js", "sh": "sh", "zsh": "sh", "bash": "sh", "css": "css",
       "json": "json", "html": "html", "htm": "html", "md": "md", "yml": "sh", "yaml": "sh", "toml": "sh"}


def lang_of(path):
    return EXT.get(Path(str(path)).suffix.lower().lstrip("."))


def render(text, ranges, shift, lang):
    """文字 + 词级区间 + 语言 -> 转义后的 HTML；认不出语言或太长就退回 mark_html。"""
    spec = SPECS.get(lang)
    if not spec or len(text) > MAX_LEN:
        return mark_html(text, ranges, shift)
    cls = [""] * len(text)
    for m in spec.finditer(text):
        if m.end() > m.start():
            cls[m.start():m.end()] = [m.lastgroup] * (m.end() - m.start())
    inm = [False] * len(text)
    for s, e in ranges or []:
        for i in range(max(s - shift, 0), min(e - shift, len(text))):
            inm[i] = True
    out, i, em = [], 0, False
    while i < len(text):
        j = i
        while j < len(text) and cls[j] == cls[i] and inm[j] == inm[i]:
            j += 1
        if inm[i] != em:
            out.append("<em>" if inm[i] else "</em>")
            em = inm[i]
        seg = html.escape(text[i:j])
        out.append(f'<b class="hl-{cls[i][1]}">{seg}</b>' if cls[i] else seg)
        i = j
    return "".join(out) + ("</em>" if em else "")
