"""用户嫌声音大小、说话快慢，或者没听清要再说一遍：当场照办，不经过前台。调多少由每台设备自己记着。"""
import re

HEAD = r'(?:你|您|请|麻烦|帮我|给我|能不能|能|可不可以|可以|稍微|再|把|将|就|那|嗯|好|哎|诶)*'
BIT = r'(?:一?点儿?|一?些|了|啊|吧|吗|嘛|呗|行吗|好吗|可以吗|谢谢|我听不清|听不清|听不见)*'
MOVE = r'(?:再|给我|帮我|稍微|调|放|开|关|弄|变|说|讲|念|得|的)*'
SOUND = r'(?:你的|你)?(?:声音|音量|嗓门)'
SPEED = r'(?:语速|(?:你的|你)?(?:说话|讲话|播报|念|说|讲)(?:的?(?:速度|语速))?)'
SMALL, BIG = '小|低|轻', '大|高|响'
WENT = r'(?:又|都|变|变得|太|也太|有点儿?|好像|是不是)*'
RULES = [      # 说法、调什么、往哪边；「太大了」「声音小了」是抱怨，要往回调
    (rf'{HEAD}{SOUND}{WENT}(?:{BIG})了(?:一?点儿?|一?些)?', 'loud', -1), (rf'{HEAD}{SOUND}{WENT}(?:{SMALL})了(?:一?点儿?|一?些)?', 'loud', 1),
    (rf'{HEAD}{SPEED}得?{WENT}快了(?:一?点儿?|一?些)?', 'pace', -1), (rf'{HEAD}{SPEED}得?{WENT}慢了(?:一?点儿?|一?些)?', 'pace', 1),
    (rf'{HEAD}{SOUND}(?:太|有点儿?|也太)(?:{BIG}){BIT}', 'loud', -1), (rf'{HEAD}{SOUND}(?:太|有点儿?|也太)(?:{SMALL}){BIT}', 'loud', 1),
    (rf'{HEAD}{SOUND}{MOVE}(?:{SMALL}){BIT}|{HEAD}(?:说话|说|讲|念)?(?:小声|轻声){BIT}(?:说|讲|念)?{BIT}', 'loud', -1),
    (rf'{HEAD}{SOUND}{MOVE}(?:{BIG}){BIT}|{HEAD}(?:说话|说|讲|念)?大声{BIT}(?:说|讲|念)?{BIT}', 'loud', 1),
    (rf'{HEAD}{SPEED}得?(?:太|有点儿?|也太)快{BIT}', 'pace', -1), (rf'{HEAD}{SPEED}得?(?:太|有点儿?|也太)慢{BIT}', 'pace', 1),
    (rf'{HEAD}{SPEED}{MOVE}慢{BIT}', 'pace', -1), (rf'{HEAD}{SPEED}{MOVE}快{BIT}', 'pace', 1),
]
RESET = re.compile(rf'{HEAD}(?:声音|音量|语速|说话)(?:都)?(?:调|恢复|变|改)*(?:回|到|成)*(?:正常|默认|原来|原样|之前)(?:的|那样|样子)*{BIT}')
AGAIN = re.compile(rf'(?:我|刚才|刚刚)*(?:没听清楚?|没听见|没听到)(?:你?(?:再|重新)(?:说|讲|念)(?:一遍|一次|一下))?{BIT}|{HEAD}(?:刚才|刚刚)?(?:再|重新|重复)(?:说|讲|念|播)?(?:一遍|一次)(?:刚才的|刚才那句)?{BIT}'
                   rf'|{HEAD}(?:刚才|刚刚)?(?:说|讲)的?(?:是)?(?:什么|啥)')
SAYS = {('loud', -1): ('好，小声一点', '已经最小声了'), ('loud', 1): ('好，大声一点', '已经最大声了，再大就按手机音量键'),
        ('pace', -1): ('好，说慢一点', '已经最慢了'), ('pace', 1): ('好，说快一点', '已经最快了')}
HOW = '调声音'
STEP = dict(loud=25, pace=15)
RANGE = dict(loud=(-70, 50), pace=(-40, 45))      # 和平时比加减百分之几，再多就失真


def handle(text, last=''):
    """当场办完返回 dict(spoken=要念的话, tune=各调多少, full=调到头时改念什么)；last 是刚念过的那句。"""
    words = re.sub(r'[\s，,。.！!？?、~～…]', '', text)
    if last and AGAIN.fullmatch(words):
        return dict(spoken=last)
    if RESET.fullmatch(words):
        return dict(spoken='好，恢复正常', tune={})
    if words.endswith('吗') and not re.search('能|可以|行吗|好吗', words):      # 「声音大吗」是在问
        return None
    for rule, what, way in RULES:
        if re.fullmatch(rule, words):
            spoken, full = SAYS[what, way]
            return dict(spoken=spoken, full=full, tune={what: way*STEP[what]})
    return None


def content(rows):
    """对话记录里最近一句有内容的回答；调音量时说的不算，用户要重听的不是它。"""
    return next((row['text'] for row in reversed(rows) if row['role'] != 'me' and row['text'] and row.get('how') != HOW), '')


def fit(value, what):
    """网页带来的数，只认范围里的整数；不对就返回 None。"""
    low, high = RANGE[what]
    return value if type(value) is int and low <= value <= high else None
