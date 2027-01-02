"""mirror_wdiff.py — diff 的词级高亮：相邻的一组 -/+ 行按下标配对，用 difflib 按字符比较，只标出真正变了的字（中文按字切）。
纯函数：marks 给两行返回变动区间，pair 给一串 (符号, 文字) 返回每行的区间，mark_html 把区间包成 <em>。"""
import difflib, html

MIN_RATIO = 0.35  # 两行像不到这个程度就当整行替换，不逐字标（避免满屏碎片）
MAX_LEN = 600


def marks(old, new):
    """-> (旧行区间, 新行区间)，区间是 [起, 止) 字符下标列表；太长、太不像、或一样时返回两个空列表。"""
    if old == new or not old or not new or len(old) > MAX_LEN or len(new) > MAX_LEN:
        return [], []
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    if sm.ratio() < MIN_RATIO:
        return [], []
    a, b = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            if i2 > i1:
                a.append([i1, i2])
            if j2 > j1:
                b.append([j1, j2])
    return a, b


def pair(lines):
    """[(符号, 文字)] -> 与之等长的区间列表（没有就是 []）；连续的 - 块与紧跟的 + 块按下标一对一配。"""
    out, i, n = [[] for _ in lines], 0, len(lines)
    while i < n:
        if lines[i][0] != "-":
            i += 1
            continue
        j = i
        while j < n and lines[j][0] == "-":
            j += 1
        k = j
        while k < n and lines[k][0] == "+":
            k += 1
        for d in range(min(j - i, k - j)):
            out[i + d], out[j + d] = marks(lines[i + d][1], lines[j + d][1])
        i = k
    return out


def mark_html(text, ranges, shift=0):
    """文字 + 区间 -> 转义后的 HTML，区间内包 <em>；shift 是文字左边被去掉的缩进字符数。"""
    if not ranges:
        return html.escape(text)
    out, pos = [], 0
    for s, e in ranges:
        s, e = max(s - shift, 0), e - shift
        if e <= s or s < pos:
            continue
        out.append(html.escape(text[pos:s]) + "<em>" + html.escape(text[s:e]) + "</em>")
        pos = e
    return "".join(out) + html.escape(text[pos:])
