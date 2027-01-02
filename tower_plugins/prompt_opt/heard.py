"""heard.py — 语音听写来的话多带一段纠错资料：会话名单，和按读音列出的「原话里的词像对话里哪个名字」。只备资料，换不换由模型照 rules/voice.md 判断。"""
import re
from pathlib import Path

RULES = Path(__file__).resolve().parent / "rules" / "voice.md"
MAX_SESSIONS = 40
MAX_HINTS = 8
# 系统转拼音只给一个音，这几个字另一个音也常用
OTHER_SOUND = {"乐": "yue", "行": "han", "长": "zan", "重": "cong", "调": "tiao", "藏": "zan"}
_HAN = re.compile(r"[\u4e00-\u9fff]+")
_QUOTED = re.compile(r"「([\u4e00-\u9fff]{2,6})」")
_COMMON = re.compile(r"^常用词：(.+)$", re.M)
_NUMBER = re.compile(r"^#(?:[A-Za-z]+|\d+)\s+")


def _sounds():
    """单字 -> 读音；语音插件不在，或系统不带转拼音，就没有对照。"""
    try:
        from tower_plugins.voice.talk import voice_names
    except ImportError:
        return None
    return voice_names.sound if voice_names.sound("一") == "yi" else None


def _alike(left, right):
    """声母或韵母有一个一样。"""
    return left == right or left[:1] == right[:1] or left[1:] == right[1:]


def _match(word, name, sound):
    """每个字都像，且至少一半完全同音。"""
    exact = 0
    for char, want in zip(word, name):
        said = {sound(char), OTHER_SOUND.get(char, sound(char))}
        target = sound(want)
        if not any(_alike(one, target) for one in said):
            return False
        exact += target in said
    return exact * 2 >= len(name)


def near(draft, context_text, sessions=(), common=()):
    """-> [(原话里的词, 读音相近的名字)]：名字取自最近对话里用「」括起来的，和至少三个字的会话名；common 里的常用词本身就是对的，不列。"""
    sound = _sounds()
    if not sound:
        return []
    names = _QUOTED.findall(str(context_text or "")) + [s for s in sessions if len(s) >= 3 and _HAN.fullmatch(s)]
    found, known = [], {*names, *common}      # 原话说的就是名单里另一个名字，不算听错
    for name in dict.fromkeys(names):
        if name in draft:
            continue
        for run in _HAN.finditer(draft):
            text = run[0]
            found += [(text[at:at + len(name)], name) for at in range(len(text) - len(name) + 1)
                      if text[at:at + len(name)] not in known and _match(text[at:at + len(name)], name, sound)]
    return list(dict.fromkeys(found))[:MAX_HINTS]


def _names(sessions):
    return list(dict.fromkeys(filter(None, (_NUMBER.sub("", str(s)).strip() for s in sessions))))


def swapped(draft, out, sessions=()):
    """原话点了一个会话名，改完没了、却冒出另一个：找错人比没改顺严重，整句作废。"""
    names = _names(sessions)
    return any(n in draft and n not in out for n in names) and any(n in out and n not in draft for n in names)


def section(draft, context_text="", sessions=()):
    """语音专用的那一段规则；规则文档读不到就不加。"""
    try:
        text = RULES.read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    names = _names(sessions)[:MAX_SESSIONS]
    common = _COMMON.search(text)
    hints = "；".join(f"「{said}」读音像「{name}」" for said, name in near(draft, context_text, names, common[1].split("、") if common else ()))
    return text.replace("{sessions}", "、".join(names) or "（没有）").replace("{near}", hints or "（没有）")
