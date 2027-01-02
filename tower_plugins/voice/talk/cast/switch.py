"""用户嘴上说换成谁的声音：当场换，不经过前台。选了谁由每台设备自己记着。"""
import re

from . import CAST

SOUND = '(?:声音|音色|嗓音|嗓子)'                  # 不收「语音」「人设」：「把语音改回原来的」是在派活
LEAD = '(?:你|请|麻烦|帮我|给我|能不能|可不可以|可以|能|我想|我要|想|要|那|就|还是|再|现在|以后|把|将|嗯|好的|好)*'
TAIL = '(?:吧|啊|呀|呗|嘛|吗|了|一下|行吗|好吗|可以吗|好不好|行不行|谢谢)*'
MINE = f'(?:你的|你|这个|播报的?)?{SOUND}(?:给我|帮我)?'
SWAP = '(?:切换|更换|换|切|改)(?:一下)?(?:成|为|回)|换(?:回)?(?:到)?'        # 「切到谁」多半是去看那个会话，要带上「的声音」才算
TURN = f'{SWAP}|(?:变|调)(?:一下)?(?:成|为|回)'                            # 「声音调成小小的」是嫌大，不是要换成晓晓
DEFAULT = 'xiaoyi'
WHICH = '换成谁？有'
PLAIN = '(?:原来|平常|平时|默认|正常|之前|本来)'
ANY = re.compile(f'{LEAD}(?:换|切换|更换|改)(?:一?个|别的|其他的?|另一?个)*{SOUND}{TAIL}')


def _names():
    """每个声音的叫法：名字；连着听写常听成的字；默认那个还能叫「原来的」。"""
    for voice, head in CAST.items():
        heard = [re.escape(name) for name in head.get('heard', '').split()]
        yield voice, re.escape(head['name']), '|'.join([re.escape(head['name']), *heard, *([PLAIN] if voice == DEFAULT else [])])


def wanted(words, choosing=False, strict=False):
    """整句就是在换声音才算：说了「声音」的，听错字也认；没说的只认本名，strict 时干脆不认。choosing 是刚问过换成谁，只答个名字也行。"""
    for voice, name, names in _names():
        who = f'(?:{names})(?:的|那个|这个)*'
        ways = [f'(?:{MINE})?(?:{TURN}|切到|切换到|换个|用|选){who}{SOUND}(?:来?(?:说话?|念|播报?|讲))?', f'{MINE}(?:{SWAP}){who}', f'{MINE}(?:{TURN})(?:{name})的?']
        if not strict:
            ways += [f'(?:{TURN})(?:{name})(?:的人设)?', f'(?:让|叫|由|用)(?:{name})(?:来|去|给我|跟我)+(?:说话?|念|播报?|讲话?|聊)']
        if choosing:
            ways.append(f'{who}{SOUND}?')
        if re.fullmatch(f'{LEAD}(?:{"|".join(ways)}){TAIL}', words):
            return voice
    return None


def choices():
    return '、'.join(head['name'] for head in CAST.values())


def named(name):
    """前台写来的名字是名册里的谁：它听懂了才写的，听常错的字、代号都认。"""
    words = re.sub(r'\W', '', name)
    return next((voice for voice, _, names in _names() if words == voice or re.fullmatch(f'(?:{names})(?:的|那个|这个)*{SOUND}?', words)), None)


def handle(text, last='', now=None, ready=lambda voice: True, strict=False):
    """当场换好返回 dict(spoken=要念的话, voice=换成谁)；now 是正用着的，ready 问这会儿能不能马上念；strict 是有话正等他确认，没说「声音」的可能是在改那句。"""
    words = re.sub(r'[\s，,。.！!？?、~～…「」“”]', '', text)
    voice = wanted(words, last.startswith(WHICH), strict)
    if voice is None:
        return dict(spoken=WHICH+choices()) if ANY.fullmatch(words) else None
    name = CAST[voice]['name']
    if voice == now:
        return dict(spoken=f'现在选的就是{name}'+('' if ready(voice) else '，还在启动，好了自动换过去'))
    return dict(spoken=f'好，换成{name}了' if ready(voice) else f'好，{name}要启动半分钟左右，好了自动换过去', voice=voice)
