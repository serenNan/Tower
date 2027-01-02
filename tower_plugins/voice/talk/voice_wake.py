"""两种说话方式：直接说就回，或者叫了「小克」「小白」才理。触发词和切换的说法跟电话那边一样，每台设备自己记着用哪种。"""
import re
import time

from .voice_tune import BIT, HEAD

# 电话那边定的：「只要是小克这个发音的都算」，同音、近音字都认
WORD = r'[小晓筱][克可柯科客课刻渴壳咳磕苛]|[小晓筱](?:白(?![菜鼠兔领板鞋脸楼狗猫旗])|百(?![货科])|柏)|小[Cc]|[Cc]laude|克劳德'
LEAD, REST = r'^[\s，。！？,.!?、嗯啊呃哎诶喂嘿嗨对]*', r'[\s，。！？,.!?、:：…]*(.*)$'
CALL = rf'{LEAD}(?:{WORD}){REST}'      # 网页也用这两条
PLAIN = rf'{LEAD}(?:小克|(?:{WORD})(?=[\s，。！？,.!?、:：…]|$)){REST}'      # 不用叫的时候说的：近音字后面要有停顿才算在叫，免得「小课题」被剪掉半截
NO = r'^[\s，,。嗯啊哦呃哎诶那好的]*(?:不是的?|不要了?|不用了?|不了|别|不)[，,。！!、\s]+'      # 「不要，直接说」：前半句是在否掉别的，连起来就成反的了
TURN = r'(?:切换?|换|改|转|调|开启?|打开|启用|用|进入|回)(?:一下)?(?:到|成|回|为|上|用)*'
OFF = r'(?:关掉?|关闭|退出|取消|不用|不要|别用)(?:了)?'
YOU = rf'(?:你|{WORD})(?:的)?(?:名字)?'
WAY = r'(?:的)?(?:那种|那个)?(?:的)?(?:模式|方式|功能)'
TALK = r'(?:(?:语音|说话|讲话|对话|开口)(?:助手)?(?:的)?)'
# 两种方式各自的叫法；「唤醒」常被听成换醒、叫醒
LIVE = r'(?:实时(?:对话)?|自由对话|直接(?:说话|讲话|对话|开口|说|讲)|免(?:唤醒|换醒)词?)'
CALLED = rf'(?:(?:唤醒|换醒|叫醒|触发)词?|(?:要|得|需要)?先?(?:叫|喊)(?:一声|一下)?{YOU}(?:了)?(?:你|我)?(?:(?:才|再|就)(?:能|会)?(?:理|回|应|听|说话|说|回答)(?:我)?)?)'
CALL_WORD = r'(?:唤醒|换醒|叫醒|触发)词?'
SOON = r'(?:以后|接下来|现在|从现在开始|我|你|要|想|得|都|就)*'
PUT = rf'{HEAD}(?:{TALK}?(?:模式|方式)?)?{HEAD}'      # 「把说话方式……」
CLOSE = r'(?:关掉?|关闭|关了|取消|退出)(?:掉)?'


def _switch(to, other, *more):
    '''整句就是在说「换成 to」或「关掉 other」。'''
    return re.compile('|'.join([rf'{PUT}{TURN}{to}(?:{WAY})?{BIT}', rf'{HEAD}{to}(?:的)?(?:模式|方式){BIT}', rf'{HEAD}{to}(?:{WAY})?(?:打开|开启|启用){BIT}',
                                rf'{HEAD}{OFF}(?!(?:叫醒|实时)了?$){other}(?:{WAY})?{BIT}', rf'{HEAD}(?!叫醒(?:取消|关)){other}(?:{WAY})?(?:给我|都)?{CLOSE}(?!了?吗){BIT}', *more]))


ON = _switch(CALLED, LIVE, rf'{SOON}先?(?:叫|喊)(?:了)?{YOU}(?:了)?(?:你|我)?(?:才|再)(?:理|回|应|听|说话|回答)(?:我)?{BIT}', rf'{SOON}先(?:叫|喊){YOU}(?:了)?你?(?:才|再)说{BIT}')
NO_CALL = rf'(?:再)?(?:每次)?(?:都)?先?(?:叫|喊)(?:{YOU}|名字)(?:了)?(?:也|就)?(?:能|可以)?(?:理|回|应|听|说话|回答)?(?:我)?'
FREE = _switch(LIVE, CALL_WORD, rf'{HEAD}免(?:唤醒|换醒)词?{BIT}', rf'(?:{PUT}{TURN})?{SOON}(?:不用|不要|别|不想|不必){NO_CALL}(?:{WAY})?{BIT}', rf'(?:(?:以后|接下来|从现在开始)(?:我|就|都|想|要)*{LIVE}|我(?:想|要)(?:要)?{LIVE})(?:就)?(?:行|好|可以)?{BIT}')
# 只说要换、没说换成哪种：问一句
WHICH = re.compile(rf'{SOON}{HEAD}(?:切换|换)(?:一?下|一?个|一种)?(?:{TALK})?模式{BIT}|{HEAD}(?:切换|换|改)(?:一?下|一?个|一种)?{TALK}(?:模式|方式){BIT}|'
                   rf'{HEAD}{CALLED}(?:{WAY})?(?:和|跟|与){LIVE}(?:{WAY})?(?:之间)?(?:切换|换)(?:一下)?{BIT}')
# 「从唤醒模式切到实时模式」「不要唤醒模式，用实时模式」：前半句说的是现在这种，剪掉，看后半句要哪种
FROM = re.compile(rf'^{HEAD}(?:从|由|{OFF})(?:{CALLED}|{LIVE})(?:{WAY})?了?(?={TURN}(?:{CALLED}|{LIVE}))')
PICK = r'(?:要|选|就|是|还是)*'
FINE = r'(?:就(?:行|好|可以))?'
PICK_ON = re.compile(rf'{HEAD}{PICK}(?:{CALLED}(?:{WAY})?|第一[个种]){FINE}{BIT}')
PICK_FREE = re.compile(rf'{HEAD}{PICK}(?:{LIVE}(?:{WAY})?|第二[个种]){FINE}{BIT}')
ASK, WHICH_S = '换成哪种，先叫小克，还是直接说？', 60
_asked = 0            # 什么时候问的「换成哪种」


def strip(text):
    """句首叫了小克就返回后面的话（只叫一声是空串），没叫返回 None。"""
    match = re.match(CALL, text or '', re.S)
    return match.group(1) if match else None


def chosen(name):
    """前台写来的是哪种：先叫小克 True，直接说 False，都不是 None。"""
    words = re.sub(r'\W', '', name)
    return True if PICK_ON.fullmatch(words) else False if PICK_FREE.fullmatch(words) else None


def said(named):
    return '好，叫小克我才理' if named else '好，直接说就行'


def handle(text):
    """整句就是在切换才算，免得把派给会话的活当成切换。返回 dict(spoken=要念的话, wake=要不要先叫小克)；没说换成哪种就先问，不带 wake。"""
    global _asked
    waiting, _asked = time.time()-_asked < WHICH_S, 0
    called = re.match(PLAIN, text, re.S)
    words = re.sub(r'[\s，,。.！!？?、~～…「」“”]', '', re.sub(NO, '', called[1] if called and called[1] else text))
    words = FROM.sub('', words)
    if ON.fullmatch(words) or waiting and PICK_ON.fullmatch(words):
        return dict(spoken=said(True), wake=True)
    if FREE.fullmatch(words) or waiting and PICK_FREE.fullmatch(words):
        return dict(spoken=said(False), wake=False)
    if WHICH.fullmatch(words):
        _asked = time.time()
        return dict(spoken=ASK)
    return None
