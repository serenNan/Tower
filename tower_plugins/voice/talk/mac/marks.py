"""浏览器收藏夹：他说得出名字的收藏，找到就直接打开。只读收藏夹文件，不改。"""
import difflib
import json
import re
from pathlib import Path

from .. import log, voice_brief as brief, voice_judge as judge, voice_names as names
from . import act, apps

CHROME = Path.home()/'Library/Application Support/Google/Chrome'
MOST, LIKE = 8, .35      # 读音最像的几条才交给模型挑：收藏夹是他的私事，不整份往外送


def _json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        log('读收藏夹 '+type(error).__name__, -1)
        return {}


def _walk(node):
    if node.get('type') == 'url':
        if str(node.get('url')).startswith(('https://', 'http://')):      # 存成收藏的小脚本不算
            yield str(node.get('name') or '').strip(), node['url']
    for child in node.get('children', ()):
        yield from _walk(child)


def _all():
    """[(名字, 网址)]，最近用的那个 Chrome 用户的；同一网址只留一条。"""
    who = _json(CHROME/'Local State').get('profile', {}).get('last_used') or 'Default'
    roots = _json(CHROME/who/'Bookmarks').get('roots', {})
    found = {}
    for node in roots.values():
        for name, url in _walk(node) if isinstance(node, dict) else ():
            if name:
                found.setdefault(url, name)
    return [(name, url) for url, name in found.items()]


def _sound(text):
    """读音连成一串；名字里直接写拼音的也按听写不分的那几对音归一。"""
    return ''.join(re.sub(r'([zcs])h', r'\1', re.sub(r'(?<=[aei])ng', 'n', part[0])) for part in names._tokens(text))


def _alike(rows, said):
    want = _sound(said)
    scored = [(difflib.SequenceMatcher(None, want, _sound(row[0]), autojunk=False).ratio(), at) for at, row in enumerate(rows)]
    return [rows[at] for score, at in sorted(scored, key=lambda one: (-one[0], one[1]))[:MOST] if score >= LIKE]


def _pick(said, called):
    """第几个；都不是返回 -1，没答上来返回 None。"""
    def read(line):
        which = line.strip().rsplit('｜', 1)[-1].strip('。 ')
        return -1 if which == '没有' else int(which)-1 if which.isdecimal() and 0 < int(which) <= len(called) else None
    return judge.quick('哪个收藏', judge.rule('mark'), f'他说：{said}；有这些：'+'；'.join(f'{at} {brief.shorten(name, 30)}' for at, name in enumerate(called, 1)), read)


def _which(rows, said):
    want = apps.plain(said)
    same = [row for row in rows if want and apps.plain(row[0]) == want] or [row for row in rows if want and want in apps.plain(row[0])]
    if len(same) == 1:
        return same[0]
    some = same[:MOST] or _alike(rows, said)      # 听写常把名字听走样：让模型从读音像的里面认
    if not some:
        raise act.Failed('收藏里没找到'+said)
    got = _pick(said, [row[0] for row in some])
    if got is not None and got >= 0:
        return some[got]
    if same:
        raise act.Failed(f'有{len(same)}个收藏带{said}：'+'、'.join(brief.shorten(row[0], 14) for row in same[:4])+'，要哪个')
    raise act.Failed('收藏里没找到'+said if got is not None else '没来得及认出是哪个收藏，再说一遍')


def go(said):
    rows = _all()
    if not rows:
        raise act.Failed('没读到浏览器的收藏')
    name, url = _which(rows, said)
    act.run('open', '-a', 'Google Chrome', url, sorry='收藏没打开', timeout=act.OPEN_S, slow='收藏还在打开，等一下')
    return '打开收藏的'+brief.shorten(name, 20)
