"""mirror_question_marks.py — 提问轮次的业务语义（左侧刻度条着色用，不改正文渲染）。

只给「用户这一问有据地回了上一张在等你卡」的轮次上色，两个来源两种颜色，都点回本人原文：

- ``quote``（橙 ``--wait``）：**明确引用了卡里的事项再追问**——引用块里有一行与卡的某一项逐字相同，
  且引用以外还有自己的话。讲解页入口发的就是「〔引用〕+ 原事项 + 追问」这种。
- ``reply``（蓝 ``--oth``）：**正式回了卡**——待发链路的合成格式 ``〔等你〕第N条「题干」：批复``
  （``mirror_ui_pending.pdCompose``），或整句就是卡里给过的某个备选（``先不合`` / ``方案 B`` / ``选 B，先不合``）。
  ``〔等你〕`` 里是自由输入，未必是决定，所以标签只说「回应」，不说已批准。

AI 后面出过卡不回头给上一问染色；一张卡只归紧接的那一问，用掉就作废；碰上 ``peer`` 转达就断（可能是在聊别的会话）；
代码块、引述里提到的写法、以及随后的普通闲聊一律不算。标记走 tooltip / aria，不加文字、图标或星标。
"""
import re

import tower_app.features.sessions.ai as ai
import tower_app.features.web.chat.mirror_awaiting as awaiting
import tower_app.features.web.chat.mirror_md as mirror_md
import tower_app.features.web.chat.mirror_source as mirror_source
import tower_app.features.web.chat.mirror_srcpill as mirror_srcpill

QUOTE = "quote"  # 明确引用原项再追问（橙）
REPLY = "reply"  # 通过选项/卡片正式回复（蓝）

# 待发链路合成出来的真实格式：〔等你〕第2条「题干」：批复（题干是可选的，编号 + 冒号才是硬条件）
_SENTINEL = ("\uE000", "\uE001")  # srcpill.mark 把「〔」「〕」换成这两个私用字符
_ECHO_HEAD = re.compile(r"^[ \t]*[〔\uE000]等你[〕\uE001][ \t]*第([1-9]\d*)条[ \t]*(?:「[^」\n]*」[ \t]*)?[：:]")
_AWAIT_LINE = re.compile(r"^(?:[⏺●]\s*)?AWAITING[:：]", re.M)
# 备选写法：A／B、方案 A（建议）／方案 B、[甲|乙]——与 mirror_ui_awbtn.awOpts 同一批格式
_SLASH = re.compile(r"\s*[／/]\s*")
_BRACKET = re.compile(r"\[([^\[\]|]+(?:\|[^\[\]|]+)+)\]")
_NUMBER = re.compile(r"^\s*(?:[1-9]\d*[.、）)]|[①-⑨])\s*")
_PAREN = re.compile(r"[（(][^）)]*[）)]")
_CHOICE = re.compile(r"^选\s*([A-D])\s*[，,、.．)）:：]?\s*")  # 「选 B，先不合」
_CHOICE_BARE = re.compile(r"^([A-D])(?![A-Za-z])")  # 「B 方案」「B」都算；「Btw」不算
_TRAIL = " \t；;。.,，"
_SOURCE_LINE = re.compile(r"^〔(?:等你|引用|任务)〕$")
_DOC_LEAD = re.compile(r"^(?:\[[^\]\n]*\]\n)+")
_LABELS = {QUOTE: "引用了在等你的事项追问", REPLY: "回应了在等你的卡"}


def _fenced(lines):
    """逐行标出「是否在代码块里」（``` 或 ~~~ 各自成对翻转）。"""
    out, deep = [], False
    for ln in lines:
        if ln.lstrip().startswith(("```", "~~~")):
            deep = not deep
            out.append(True)
            continue
        out.append(deep)
    return out


def _squash(x):
    return re.sub(r"\s+", " ", x or "").strip()


def _body(text):
    """``AWAITING:`` 之后的正文行：去掉代码块、引述行，缩进说明行原样留着（复用 awaiting 的拆分要用）。

    标头所在行之后如果还有同一行的内容（``AWAITING: 1. …``）就算第一行。"""
    m = _AWAIT_LINE.search(text)
    if not m:
        return []
    head = text[:m.start()].split("\n")  # 标头自己落在代码块里就不算（示例里抄的 AWAITING）
    if _fenced(head + [text[m.start():].split("\n")[0]])[-1]:
        return []
    raw = text[m.end():].split("\n")
    if raw:
        raw[0] = raw[0].lstrip()
    out = []
    for ln, deep in zip(raw, _fenced(raw)):
        if deep or not ln.strip() or ln.lstrip().startswith(">"):
            continue
        out.append(ln)
    return out


def waits(text):
    """这一条 AI 正文有没有真正可操作的在等你卡：``AWAITING:`` 后跟着能拆出来的编号项，
    且正文渲染出来确实有 ``class="aw"``（无 / 空 / 引述 / 代码块 / 只在等别人 都渲染不出卡）。"""
    if not text or "AWAITING" not in text:
        return False
    if not _entries(_body(text)):
        return False
    try:
        return 'class="aw"' in mirror_md.render(text, chat=True)
    except (ValueError, TypeError):
        return False


def _entries(body):
    """复用 awaiting 的拆分拿「项 + 缩进说明」，再按等谁分组：只留「在等你」那组。

    带缩进说明的卡走 ``awaiting._split_notes``（说明行只挂到上一项、不中断后续编号项）；
    没说明的走 ``awaiting.split``；只有一项（split 要求至少两件）时退回逐行认编号。
    等别人的（``等 Codex``/``待我审`` 之类）不是用户要拍的事，不算卡里的事项。"""
    body = "\n".join(body)
    entries = awaiting._split_notes(body)
    if entries is None:
        items = awaiting.split(body)
        entries = [(x, []) for x in items] if items else [(ln.strip(), []) for ln in body.split("\n") if awaiting.LINE.match(ln.strip())]
    return [(head, notes) for head, notes in entries if not awaiting.is_other(head)]


def items(text):
    """卡里的事项原文（去掉编号）：只含「在等你」那组；缩进说明不中断后续项，也不当成单独一项。

    ``turn_marks`` 的入参叫 ``rows`` 不叫 ``items``：同名局部变量会把本函数遮住。"""
    if not text or "AWAITING" not in text:
        return []
    return [_NUMBER.sub("", head.strip()).rstrip() for head, _ in _entries(_body(text))]


def _choices(item):
    """一项里给过的备选，把各种写法都摊开：

    - ``方案 A（建议）／方案 B`` -> 方案 A / A / 方案 B / B（括号说明不算选项正文，末尾字母单独留一份）
    - ``你拍方案：甲／乙`` -> 甲 / 乙（「你拍方案：」只是前缀，冒号后面才是备选）
    - ``你拍 方案 A`` -> 方案 A / A（空格隔开的末端词也单独留一份，回复常只报后半截）
    - ``[甲|乙]`` -> 甲 / 乙
    """
    if not (_BRACKET.search(item) or re.search(r"[/／]", item)):
        return []
    if re.match(r"^你做[：:]", item):
        return []
    out = []
    for m in _BRACKET.finditer(item):
        out.extend(x.strip() for x in m.group(1).split("|") if x.strip())
    for part in _SLASH.split(_BRACKET.sub(" ", item)):
        part = _NUMBER.sub("", _PAREN.sub("", part)).strip(_TRAIL)
        if not part:
            continue
        out.append(part)
        tail = re.split(r"[：:]", part)[-1].strip(_TRAIL)  # 冒号后面才是备选正文
        if tail != part:
            out.append(tail)
        words = part.split()
        for n in (2, 1):  # 空格分隔的末端词：方案 A / A
            if len(words) >= n:
                out.append(" ".join(words[-n:]))
    seen, uniq = set(), []
    for x in out:
        x = x.strip(_TRAIL)
        if x and len(x) <= 24 and x not in seen and x != item:
            seen.add(x)
            uniq.append(x)
        m = re.fullmatch(r"(?:\S+ )?([A-D])", x or "")  # 「方案 A」也能只报 A
        if m and m.group(1) not in seen:
            seen.add(m.group(1))
            uniq.append(m.group(1))
    return uniq[:10]


def _unfenced(text):
    """代码块整段去掉（里面的引用/选项不算）。"""
    out, deep = [], False
    for ln in (text or "").split("\n"):
        if ln.lstrip().startswith(("```", "~~~")):
            deep = not deep
            continue
        if not deep:
            out.append(ln)
    return "\n".join(out)


def _compose(text):
    """行首〔等你〕第N条[「题干」]：批复 —— 待发链路真实格式；代码块与引述行里不算。"""
    if not text or "等你" not in text:
        return False
    if _SENTINEL[0] not in text and "〔等你〕" not in text:
        return False
    marked = mirror_srcpill.mark(text)  # 与正文渲染同口径：代码块里的前缀不会被换成哨兵
    for ln, deep in zip(marked.split("\n"), _fenced(text.split("\n"))):
        if not deep and not ln.lstrip().startswith(">") and _ECHO_HEAD.match(ln):
            return True
    return False


def _lines(text):
    """去代码块、去讲解页出处前缀后的行。"""
    return _DOC_LEAD.sub("", _unfenced(text)).split("\n")


def _quoted(text, card):
    """引用卡里的事项再追问：引用块里整行等于卡的某一项，且引用以外还有自己的话。"""
    lines = _lines(text)
    quoted = [_squash(ln.lstrip()[1:]) for ln in lines if re.match(r"^\s*>\s?", ln)]
    rest = [_squash(ln) for ln in lines if not re.match(r"^\s*>\s?", ln)]
    rest = [x for x in rest if x and not _SOURCE_LINE.match(x)]  # 〔引用〕/〔等你〕/〔任务〕只是出处，不算自己的话
    if not quoted or not rest or not card:
        return False
    return any(q and any(q == _squash(c) for c in card) for q in quoted)


def _option(text, card):
    """正式回卡：整句就是卡里给过的某个备选，或按卡里给过的字母选（``选 B``）。

    字母后面还跟着对不上的话（``B 我觉得再等等``）不算——那是普通聊天，不是选项。"""
    s = _squash(_unfenced(text))
    if not s or not card:
        return False
    m = _CHOICE.match(s) or _CHOICE_BARE.match(s)
    letter = m.group(1) if m else ""
    body = _squash(s[m.end():]) if m else s
    if not m:  # 「选 方案 A」：去掉开头的「选」再对，字母选项与文字选项都认
        body = _squash(re.sub(r"^选\s*", "", s))
    for item in card:
        opts = _choices(item)
        if body and body in opts:
            return True
        if letter and letter in opts and not body:  # 「选 B」：卡里真有 B 这一档，且没有多余的话
            return True
    return False


def kind(text, card):
    """这一问是在回上一张卡的哪种方式：``reply``（正式回了卡）/ ``quote``（引用原项追问）/ 空（普通聊天）。"""
    if _compose(text) or _option(text, card):
        return REPLY
    return QUOTE if _quoted(text, card) else ""


def links(text, card):
    """这一问是不是在回上一张卡（任意一种可靠关联）；普通聊天一律不算。"""
    return bool(kind(text, card))


def item_id(m, pane=None):
    """条目 id —— 与气泡同一个口径（``mirror_bubbles.message_id``）：记录不是普通文件的用第 5 项的稳定 id，
    其余用 ``mirror_source.item_id``。两边必须同源，否则语义标记的键对不上任何一条气泡。

    ``peer`` 的第 5 项是发送方 pane、不是稳定 id，不拿它算。"""
    stable = m[5] if (ai.apart(pane) and _role(m) != "peer"
                      and isinstance(m, (tuple, list)) and len(m) > 5 and m[5]) else None
    if stable:
        import tower_app.features.web.chat.mirror_img as mirror_img
        return mirror_img.bid("opencode", stable, "")
    return mirror_source.item_id(m)


def _text(m):
    """条目正文在第 3 项（``peer`` 的第 6 项是发送方 pane，不是正文）。"""
    return m[2] if isinstance(m, (tuple, list)) and len(m) > 2 else ""


def _role(m):
    return m[0] if isinstance(m, (tuple, list)) else ""


def turn_marks(rows, pane=None, start=0):
    """一轮一轮判标记 -> ``{提问 id: {"mark": "quote"|"reply"}}``（点击一律回本人原文，不带回答 id）。

    ``rows`` 是 ``_parse`` 的输出（与气泡同一份条目，``item_id`` 就是气泡 id）。
    一张卡只归它后面那一问用（``pending``），用过就作废：隔着别的问答、碰上 ``peer`` 转达都不再算。
    同一轮里出卡的 ``ai`` 不回头给这一问染色，只留给下一问。
    ``start`` 给「只算最近 N 轮」用：从第 start 个条目开始，之前的不参与判定。"""
    out, pending, card, cur, cur_text, live = {}, [], [], "", "", False

    def flush():
        got = kind(cur_text, card) if live else ""
        if got:
            out[cur] = {"mark": got}

    for i, m in enumerate(rows):
        if i < start:
            continue
        role = _role(m)
        if role == "peer":
            pending = []  # 转达把上下文断开：中间可能是在聊别的会话
        elif role == "me":
            flush()
            cur, cur_text, live, card, pending = item_id(m, pane), _text(m), True, pending, []
        elif role == "ai" and waits(_text(m)):
            pending = items(_text(m))
    flush()
    return out


def label(kind_):
    """tooltip 用的短说明：只解释颜色来源，不断言「已批准」这种处理状态。"""
    return _LABELS.get(kind_, "")
