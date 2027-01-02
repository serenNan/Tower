"""语音对话记录：每一问一答都留在本机，一天一份，只有本人能读，不自动删。运行日志另放，那边照旧不写说了什么。"""
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

from . import ROOT, log

DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
NEWS = '你念了进展'
NEWS_LONG = 200      # 进展要留到「等你拍」后面的选项，他接着答时才对得上是哪件事
OFFER_S = 90      # 助手问完，他多久以内答的才算在答它
GAP_S, FRESH_S, KEEP = 600, 3600, 6       # 补给前台多久以内的、换新后补多久的、最多几句
_lock, _heard = threading.Lock(), {}


def _folder():
    return Path(os.getenv('TOWER_LOG_DIR') or ROOT/'.local')/'voice-talk'


def _today():
    return time.strftime('%Y-%m-%d')


def add(role, text, **more):
    """记一条；role：me 用户，bot 回答，news 念的结果。写不进去只记运行日志，不耽误说话。"""
    item = dict(id=uuid.uuid4().hex[:12], at=time.strftime('%H:%M:%S'), role=role, text=text, **{key: value for key, value in more.items() if value is not None})
    try:
        with _lock:
            folder = _folder()
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            path = folder/(_today()+'.jsonl')
            path.touch(mode=0o600)
            with path.open('ab+') as out:
                torn = out.tell() and (out.seek(-1, os.SEEK_END), out.read(1))[1] != b'\n'       # 上次写到一半断了电：另起一行
                out.write((b'\n' if torn else b'')+(json.dumps(item, ensure_ascii=False)+'\n').encode())
    except OSError as error:
        log('对话没记下来 '+type(error).__name__, -1)


def days():
    """有记录的日期，新的在前。"""
    return sorted((path.stem for path in _folder().glob('*.jsonl') if DAY.fullmatch(path.stem)), reverse=True)


def read(day):
    if not DAY.fullmatch(day):
        return []
    items = []
    try:
        for line in (_folder()/(day+'.jsonl')).read_text(encoding='utf-8').splitlines():
            try:
                items.append(json.loads(line))
            except ValueError:                 # 写到一半断电留下的半行
                continue
    except FileNotFoundError:
        pass
    return items


def recent(limit=30):
    """语音页显示的最近几条，不够就接着翻前一天的；去掉排版符号。他接着说了别的、没念的旧回答不算。没当成对它说的，标在用户那句上。"""
    items = []
    for day in days()[:3]:
        items = read(day)+items
        if len(items) >= limit:
            break
    turns = []
    for item in items:
        if item.get('stale'):
            continue
        if item.get('ignored'):
            if turns and turns[-1]['role'] == 'me':
                turns[-1]['ignored'] = True
        else:
            turns.append(dict(id=item['id'], role=item['role'], text=re.sub(r'(?m)^\s*#+\s*|\*\*|`', '', item['text']).strip(), **({'how': item['how']} if item.get('how') else {})))
    return turns[-limit:]


def offered():
    """用户这句接着答的、助手刚说的那句；念到一半插的话、中间念过别的进展、隔久了的都不算，返回空。"""
    items = read(_today())
    if len(items) < 2 or items[-1]['role'] != 'me' or items[-1].get('cut') or items[-1].get('failed'):
        return ''
    last, since = items[-2], time.strftime('%H:%M:%S', time.localtime(time.time()-OFFER_S))      # 刚过零点的几句不算，多问一次而已
    good = last['role'] == 'bot' and last['at'] >= since and not any(last.get(key) for key in ('ignored', 'stale', 'failed'))
    return ' '.join(last['text'].split()) if good else ''


SAID_LONG = 150      # 用户自己的话多留些：他接着说「这两个」时，指的那样东西常在后半句


def _ends(text):
    """太长就留头尾，省掉中间。"""
    text = _short(text, len(text))
    return text if len(text) <= SAID_LONG else text[:SAID_LONG//2]+'…'+text[-SAID_LONG//2:]


def unheard(fresh):
    """前台没听到的几句，新的在后：当场办了的、念给用户听过的进展。fresh：刚换上来的前台，连换之前聊的一起给。
    用户说的话送到前台那一刻，前面的它就都听到了；alone 是没送过去的那些。"""
    since = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(time.time()-(FRESH_S if fresh else GAP_S)))
    lines, asked = [], ''
    for item in (item for day in reversed(days()[:2]) for item in read(day) if f'{day} {item["at"]}' >= since and not item.get('failed') and not item.get('stale')):
        if item['role'] == 'news':
            lines.append(f'{NEWS}「{_short(item["text"], NEWS_LONG)}」')
        elif item['role'] == 'me':
            if not fresh and not item.get('alone'):
                lines.clear()
            asked = item['text']
        elif item['text'] and (fresh or item.get('how') != '前台') and item.get('how') != '调声音':      # 没文字的：旁人说的，没应
            lines.append((f'用户说「{_ends(asked)}」' if asked else '')+f'你答「{_short(item["text"])}」')
            asked = ''
    return lines[-KEEP:]


def _short(text, most=50):
    text = ' '.join(re.sub('[（）()「」；]', ' ', text).split())      # 会话写的内容不能提前收尾、冒充用户的话
    return text[:most]+'…'*(len(text) > most)


def heard(raw, text, via):
    """听写出来的一句：记住原样，等它真发出来时一起存，好查是听错还是改错。"""
    while len(_heard) > 5:
        del _heard[next(iter(_heard))]
    _heard[text] = dict(via=via, **(dict(raw=raw) if raw != text else {}))


def source(text):
    """这句是怎么来的；分几截说、拼起来的，原样也照着拼。"""
    whole = _heard.get(text)
    parts = {} if whole else {part: item for part, item in _heard.items() if part in text}
    raw = rest = text
    for part, item in parts.items():
        raw, rest = raw.replace(part, item.get('raw', part), 1), rest.replace(part, '', 1)
    _heard.clear()
    if whole or not parts or re.search(r'\w', rest):
        return whole or dict(via='打字')
    return dict(via=next(iter(parts.values()))['via'], **(dict(raw=raw) if raw != text else {}))
