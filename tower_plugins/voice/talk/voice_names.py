"""听写里的会话名：同音字按现有会话名纠正，说半截或漏字也能找到。只用系统自带的转拼音，没有就按字面比。"""
import ctypes
import difflib
import functools
import re
import sys

from . import voice_risk as risk

ENGLISH = 'Tower', 'Claude', 'Codex', 'Telegram', 'DeepSeek', 'HTML'      # 常提的英文名：改错字时读音像才许换成它们
LIKE = .7
HINTS = '会话', 'Codex', 'DeepSeek', 'Claude', 'Tower', 'Telegram', '灵动岛', '语音助手', 'HTML', 'token', \
    'Opus', '千问', 'agent', 'worktree', 'main', '语音前台', '思考程度', '小程序', '停放', '收尾', '分支', '合并', '部署', '推送', '润色', '听写', '播报', '待办', '额度', \
    '界面', '介入', '审核', '开源模型', '上下文', '提示词', '重启', '预览', '截单', '货代', '个人管家', '记账管家', '健康管家', '独立管家'      # 给听写的提示：不提醒就听不出这些；自己常说的写进 TOWER_VOICE_HINTS。Codex 要排在 DeepSeek 前面，不然会被听成它
NUMBER = re.compile(r'^#(?:[a-zA-Z]+|\d+)\s+')
TOKEN = re.compile(r'[\u4e00-\u9fff]|[a-z0-9]+', re.I)


def _latin():
    """macOS 自带的汉字转拼音；别的系统返回 None。"""
    if sys.platform != 'darwin':
        return None
    lib = ctypes.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')

    class Range(ctypes.Structure):
        _fields_ = [('start', ctypes.c_long), ('size', ctypes.c_long)]
    pointer, size = ctypes.c_void_p, ctypes.c_long
    for name, result, args in (('CFStringCreateMutable', pointer, [pointer, size]), ('CFStringGetLength', size, [pointer]),
                               ('CFStringAppendCharacters', None, [pointer, pointer, size]), ('CFRelease', None, [pointer]),
                               ('CFStringTransform', ctypes.c_bool, [pointer, pointer, pointer, ctypes.c_bool]),
                               ('CFStringGetCharacters', None, [pointer, Range, pointer])):
        function = getattr(lib, name)
        function.restype, function.argtypes = result, args
    steps = [pointer.in_dll(lib, 'kCFStringTransform'+name) for name in ('MandarinLatin', 'StripCombiningMarks')]

    def convert(text):
        data, buffer = text.encode('utf-16-le'), lib.CFStringCreateMutable(None, 0)
        try:
            lib.CFStringAppendCharacters(buffer, data, len(data)//2)
            for step in steps:
                lib.CFStringTransform(buffer, None, step, False)
            length = lib.CFStringGetLength(buffer)
            out = ctypes.create_string_buffer(length*2)
            lib.CFStringGetCharacters(buffer, Range(0, length), out)
            return out.raw.decode('utf-16-le')
        finally:
            lib.CFRelease(buffer)
    return convert


pinyin = _latin() or (lambda text: text)


@functools.lru_cache(maxsize=8192)
def sound(char):
    """读音；平翘舌、前后鼻音、n 和 l 不分，听写最容易错在这里。"""
    plain = re.sub(r'^([zcs])h', r'\1', pinyin(char).lower())
    return re.sub(r'(?<=[aei])ng$', 'n', re.sub(r'^n(?=.)', 'l', plain))


def _tokens(text):
    return [(sound(part[0]) if len(part[0]) == 1 else part[0].lower(), part.start(), part.end()) for part in TOKEN.finditer(text)]


def _near(one, two, least=5):
    """读音全对得上；least 个字以上允许中间错一个，但开头两个音要一样（「见」和「界」，不能是「删」和「输」）。"""
    wrong = [at for at, (left, right) in enumerate(zip(one, two)) if left != right]
    return not wrong or (len(one) >= least and len(wrong) == 1 and 0 < wrong[0] < len(one)-1
                         and one[wrong[0]][:2] == two[wrong[0]][:2])


def _pieces(title):
    """用户可能说到的会话名片段：每一小段从头说起至少四个字，或整段说全；中间截出来的字太容易撞上普通话。"""
    for part in re.finditer(r'[\u4e00-\u9fff]+', NUMBER.sub('', title)):
        size = len(part[0])
        yield from (part[0][:end] for end in range(min(4, size), size+1) if end >= 3)


def _spoken_names(text, titles):
    """用户一字不差说出的整个会话名占了哪些位置：这些字不动。"""
    words, spots = [part[0].lower() for part in TOKEN.finditer(text)], set()
    for title in titles:
        name = [part[0].lower() for part in TOKEN.finditer(NUMBER.sub('', title))]
        for at in range(len(words)-len(name)+1 if name else 0):
            if words[at:at+len(name)] == name:
                spots |= set(range(at, at+len(name)))
    return spots


WORK = '工作·'      # 给前台的现状里，工作会话的名字前写着它；念和显示时去掉


def spoken(title):
    """会话名里真会念出来的部分，不带前面的编号。"""
    return NUMBER.sub('', title).strip()


def _titled(heard, titles):
    """有会话名里就这么写（DS、google cloud）：用户说的是它，照它的写法，不算听错。"""
    names = [[part[0].lower() for part in TOKEN.finditer(spoken(title))] for title in titles]
    return any(''.join(words[at:at+size]) == _bare(heard) for words in names for at in range(len(words)) for size in (1, 2, 3))


def misheard(name, text, part, titles):
    """模型说 part（几个连着的字）里有一处是把英文名 name 听错了：读音像它多过像别的、是单独一个词、会话名里又没这么写，才认；返回（起, 止）。"""
    if name.lower() not in {one.lower() for one in ENGLISH} or risk.hits(text):      # 要删、要发的话，对象不许猜
        return None
    spots = []
    for at in range(len(part)):
        for end in range(at+1, min(at+3, len(part))+1):
            start, stop = part[at][1], part[end-1][2]
            heard, foreign = ''.join(one[0] for one in part[at:end]), {text[one[1]].isascii() for one in part[at:end]}
            score = {one.lower(): difflib.SequenceMatcher(None, heard, one.lower()).ratio() for one in ENGLISH}
            like = score[name.lower()]
            if len(foreign) == 1 and like >= LIKE and like == max(score.values()) and not re.search(r'[a-z0-9_.#&/-]$', text[:start], re.I) and not re.match(r'[a-z0-9_/-]|\.[a-z0-9]', text[stop:], re.I) and not _titled(text[start:stop], titles):
                spots.append((like, start, stop))
    return max(spots)[1:] if spots else None


def fix(text, titles):
    """把听错的会话名换回来：读音对得上才换，原文已经是会话名的不动。"""
    said = _tokens(text)
    grams = {piece: [sound(char) for char in piece] for title in titles for piece in _pieces(title)}
    found = {}                                 # （长的先, 更像的先, 位置）-> 像的名字
    for name, keys in grams.items():
        for at in range(len(said)-len(keys)+1):
            window = said[at:at+len(keys)]
            heard, sounds = _bare(text[window[0][1]:window[-1][2]]), [part[0] for part in window]
            if _near(keys, sounds):
                rank = -len(keys), 0 if heard == name else 1 if keys == sounds else 2, at
                found.setdefault(rank, []).append((window[0][1], window[-1][2], name))
    taken, edits = _spoken_names(text, titles), []
    for (size, _, at), options in sorted(found.items()):
        spot = set(range(at, at-size))
        if not taken & spot:                   # 两个名字一样像就不替用户挑
            taken |= spot
            edits += options if len(options) == 1 else []
    for start, end, name in sorted(edits, reverse=True):
        if _bare(text[start:end]) != name:
            text = text[:start]+name+text[end:]
    return text


def _bare(text):
    return ''.join(part[0] for part in TOKEN.finditer(text)).lower()


def find(query, titles):
    """按宽松程度逐档找：字面包含、读音包含、按顺序漏了字；返回第一档里命中的全部标题。"""
    plain, keys = _bare(query), [part[0] for part in _tokens(query)]
    if not plain:
        return []

    def heard(title):
        parts = [part[0] for part in _tokens(title)]
        return len(keys) > 1 and any(_near(keys, parts[at:at+len(keys)], 4) for at in range(len(parts)-len(keys)+1))

    def skipped(title):
        rest = iter(_bare(title))
        return len(plain) > 2 and all(char in rest for char in plain)
    for matches in (lambda title: query.strip().casefold() in title.casefold(), heard, skipped):
        found = [title for title in titles if matches(title)]
        if found:
            return found
    return []
