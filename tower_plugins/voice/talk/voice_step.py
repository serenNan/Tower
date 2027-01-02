"""语音前台正在干嘛：从它这一轮最后跑的那条命令翻成一句人话，在想的时候写在小球的框里。
不写命令原文和要转的话，只说在办哪件事。"""
import re
import shlex

LONGEST = 14                             # 名字、短句最多写几个字，手机上一行放得下
RUN = re.compile(r'voice_dispatch\s+')
SAY = dict(send='正在转给「{}」', open='正在打开「{}」', tasks='正在看「{}」的任务', mac='正在动电脑：{}', voice='正在换声音', way='正在改怎么叫它', news='正在改主动播报',
           remind='正在弄提醒', remember='正在记下来', forget='正在去掉那条规矩', summary='正在看各个会话')
OTHER = '正在查资料'


def _words(command):
    """一条命令 -> 一句话；认不出的都算在查资料。"""
    found = list(RUN.finditer(command)) if isinstance(command, str) else []
    if not found:
        return OTHER
    try:
        action, *rest = shlex.split(command[found[-1].end():])
    except ValueError:                   # 引号没配对，或后面什么都没有
        return OTHER
    say = SAY.get(action, OTHER)
    if '{}' not in say:
        return say
    name = ' '.join(rest[0].split()) if rest else ''
    return say.format(name if len(name) <= LONGEST else name[:LONGEST]+'…') if name else OTHER


def now(records):
    """这一问以来的（编号, 消息）-> 正在干嘛；还没动手是空的。"""
    for _, message in reversed(records):
        content = message.get('content') if message.get('role') == 'assistant' else None
        for part in reversed(content if isinstance(content, list) else []):
            if isinstance(part, dict) and part.get('type') == 'toolCall':
                given = part.get('arguments')
                return _words(given.get('command') if isinstance(given, dict) else None)
    return ''
