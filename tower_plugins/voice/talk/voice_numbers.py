"""润色前后数字对不对得上：「二十八」写成「28」算一样；少了、多了、变了、换了先后都算不一样。拿不准的宁可算不一样，那时发原话。"""
import re

_DIGIT = dict(zip('零〇一二两三四五六七八九幺', (0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 1)))
_UNIT = {'十': 10, '百': 100, '千': 1000, '万': 10**4, '亿': 10**8}
_SIGN = ''.join(_DIGIT)+''.join(_UNIT)
_COUNT = '个条点件号项份张行字块元分秒天周月年次遍位处句页版倍人票箱家台套步层吨斤度'      # 后面跟着这些，单个字才当真是数目
_FIND = re.compile(rf'(?P<below>负|(?<![\w.])[-−])?(?P<part>百分之)?(?:(?P<arabic>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>[十百千万亿]*)|(?P<chinese>[{_SIGN}]+))(?P<percent>\s*[%％])?'
                   rf'|(?P<half>(?<=[{_COUNT}一])半|半(?=[个年月斤]|小时))')
_IDIOM = re.compile('千万|万一|十分')      # 整个就是这两个字时多半不是数目
_BEFORE = re.compile('(?:第|之|点|星期|周|礼拜)$')
_ONE = re.compile('(?:第|之|点|星期|周|礼拜|成|到|选|留|只|剩)$')      # 「一」说得太随便，前面有这些才非对上不可
_SPAN = re.compile('小时|分钟|公里|[米号天年月周块斤秒]')
_AFTER = re.compile(rf'[{_COUNT}]|$|[^\w]|[吧啊呀的了呢就和跟]')      # 别的单字多半是名字里的


def _chinese(word):
    if not any(char in _UNIT for char in word):      # 一个个念的：二零二七
        return int(''.join(str(_DIGIT[char]) for char in word))
    total = part = digit = 0
    last = 1
    for char in word:
        if char in _DIGIT:
            digit, last = _DIGIT[char], 1 if char in '零〇' else last
        elif _UNIT[char] >= 10**4:
            total, part, digit, last = total+(part+digit or 1)*_UNIT[char], 0, 0, _UNIT[char]
        else:
            part, digit, last = part+(digit or 1)*_UNIT[char], 0, _UNIT[char]
    return total+part+digit*(last//10 if last > 10 else 1)      # 一百二是 120，一百零二是 102


def _read(text):
    """按先后 -> [(数目, 少了要不要紧)]。"""
    text = text.replace('廿', '二十').replace('零下', '负').replace('点半', '点三十')
    text = re.sub('[零〇]点([零〇一二三四五六七八九]+)', lambda hit: '0.'+''.join(str(_DIGIT[char]) for char in hit[1]), text)
    found = []
    for hit in _FIND.finditer(text):
        if hit['half']:
            found.append(('半', True))
            continue
        before, after, word = text[:hit.start()], text[hit.end():], hit['chinese']
        if word:
            value = float(_chinese(word))
            counted = bool(_ONE.search(before) or _SPAN.match(after)) if word == '一' else not _IDIOM.fullmatch(word) if len(word) > 1 else bool(_BEFORE.search(before) or _AFTER.match(after))
            if word == '十' and after[:1] == '分':      # 十分好看
                counted = after[1:2] == '钟' or before[-1:] in tuple('过等差打得')
        else:
            value, counted = float(hit['arabic'].replace(',', '')), True
            for unit in hit['unit']:
                value *= _UNIT[unit]
        found.append((f'{"-" if hit["below"] else ""}{round(value, 6)}{"%" if hit["part"] or hit["percent"] else ""}', counted or bool(hit['below'] or hit['part'])))
    return found


def same(before, after):
    """逐个对：原话里拿不准是不是数目的可以少，改完只许多出随口的「一」，别的都得对上。"""
    was, now = _read(before), _read(after)
    spots = {0}      # 原话对到第几个了
    for value, counted in now:
        reach = set()
        for at in spots:
            if value == '1.0' and not counted:
                reach.add(at)
            while at < len(was):
                if was[at][0] == value:
                    reach.add(at+1)
                if was[at][1]:
                    break
                at += 1
        spots = reach
    return any(not any(counted for _, counted in was[at:]) for at in spots)
