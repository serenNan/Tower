"""念给用户听的短句：确认、已发送、会话结果，都由程序拼，不靠模型概括。"""
import re
from urllib.parse import quote

from . import voice_risk as risk
from .voice_web_audio import clean_for_speech

WHO = re.compile(r'^用户(?:刚才|刚刚)?(?:说(?![明话过的])|(?:想|希望)?让你|要你|希望你|要求(?=你|把))(?:一下)?[，,：:\s]*')
WHOLE = 60       # 这么长以内整条念


def shorten(text, limit):
    """去掉排版只留第一句；还是太长就在逗号处断开。"""
    first = re.split(r'(?<=[。！？!?；;])', clean_for_speech(str(text or '')).strip())[0].rstrip('。；; ')
    if len(first) <= limit:
        return first
    end = max(first.rfind(mark, 0, limit) for mark in '，,、：:')
    return first[:end if end >= limit//2 else limit].rstrip()


def where(pane_id):
    """会话页的网址。冒号要转义，和左栏的写法一致，不然页面当成另一页、整页重开。"""
    return '/s/'+quote(pane_id, safe='')


def name(title):
    return re.sub(r'^#(?:[a-zA-Z]+|\d+)\s+', '', title).strip()[:14] or '那个会话'


def gist(text):
    """要用户点头的指令：一般整条念；太长的念开头和每一处要紧的字，不能有哪样没念到就让他点头。"""
    text = ' '.join(text.split())
    text = (WHO.sub('', text) or text).rstrip('。；; ')
    spots = risk.where(text)
    if len(text) <= WHOLE or not spots:
        return text
    kept = [[0, 16]]
    for start, end in spots:
        if start-8 <= kept[-1][1]:
            kept[-1][1] = max(kept[-1][1], end+8)
        else:
            kept.append([start-8, end+8])
    return '……'.join(text[start:end] for start, end in kept)+('……' if kept[-1][1] < len(text) else '')


def bare(text):
    return re.sub(r'[\s_#]', '', text)


def confirm_prompt(title, text, reason):
    prompt = f'给{name(title)}发「{gist(text)}」，{reason}，确认吗？'
    # 太长会截掉后半句，路径、网址也念不出来：没念全就不让口头确认
    return prompt if bare(clean_for_speech(prompt)) == bare(prompt) and len(prompt) < 120 else f'给{name(title)}的这条念不全，{reason}，请在 Tower 里看过再点确认'


def todo(awaiting):
    """在等用户拍板、等用户做事时是哪一件；没在等是空的。"""
    return re.match(r'\s*你(拍|做)\s*[:：]?\s*(.*)', re.split('[；;\n]', awaiting or '')[0])


def choices(text):
    """「甲（建议）/乙/丙」念成「甲、乙，还是丙」；不是两到四个短选项就不念。"""
    parts = [shorten(re.sub(r'[（(]建议[）)]', '', part), 16) for part in re.split(r'\s*/\s*', text.strip())]
    return '、'.join(parts[:-1])+'，还是'+parts[-1] if 2 <= len(parts) <= 4 and all(parts) else ''


def result(title, last_line, awaiting, full=True, earlier=()):
    """full：把等他拍的几个选项也念出来，光念个题目他不知道要选什么；几个会话一起念时不念选项。earlier：前面还没念过的几句回复。"""
    said = '。'.join(part for one in [*earlier, last_line] if (part := shorten(one, 40)))
    if want := todo(awaiting):
        topic, _, rest = re.sub('[:：]', '：', want[2]).partition('：') if want[1] == '拍' else (want[2], '', '')
        pick = choices(rest) if full else ''
        said = '，'.join(part for part in (said, f'等你{want[1]}{shorten(topic, 18)}'+(pick and '：'+pick)) if part)
    return f'{name(title)}：{said or "停下了，可以去看看"}'
