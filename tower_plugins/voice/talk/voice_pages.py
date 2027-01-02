"""用语音打开 Tower 的页面，和用户正看着的是哪一页；页面名单写在 rules/pages.md。"""
import re, sys
from pathlib import Path

from . import voice_judge as judge, voice_names as names

SOFT = {'语音助手': '/voice', '会话': '/s'}       # 也可能在说某个会话：要明说「页面」才算
LINE = re.compile(r'^- (/\S*) \| ([^|\n]+?) \| ([^|\n]+?)\s*$', re.M)
KIND = re.compile(r'的?(?:[那这]个)?(?:页面|界面|页)$')


def _rows():
    """每一页的网址、叫法、能看到什么：照 rules/pages.md；导航里有、文档没写的按导航上的名字；导航里关掉的不算。"""
    scripts = str(Path(__file__).resolve().parents[3] / 'skills/central-hub/scripts')
    if scripts not in sys.path:
        sys.path.append(scripts)
    from tower_app.features.web.core import mirror_nav      # 导航会带上整个网页，用到才取
    shown = {path: name for path, name, _ in mirror_nav.visible_tabs()}
    off = {path for path, *_ in mirror_nav.TABS}-set(shown)-{'/'}
    written = [(path, tuple(re.split(r'[、，,]\s*', called)), what) for path, called, what in LINE.findall(judge.rule('pages'))]
    kept = [row for row in written if '/'+re.split('[/?#]', row[0])[1] not in off]
    return kept+[(path, (name,), '') for path, name in shown.items() if path not in {row[0] for row in kept}]


def _all():
    return [row[:2] for row in _rows()]


def listed():
    """给前台看的页面名单，带上能看到什么。"""
    return '；'.join(called[0]+(f'：{what}' if what else '') for _, called, what in _rows())


def pick(said):
    """名字对不上时，由模型按「能看到什么」挑一页；挑不出、没答上来返回 None。"""
    known = {path for path, _ in _all()}
    found = judge.quick('去哪一页', judge.rule('pages'), '用户说：'+' '.join(said.split())[:200], lambda line: line.strip() if line.strip() in known | {'没有'} else None)
    return found if found in known else None


def _sound(text):
    return [names.sound(char) for char in re.sub(r'\s', '', text).lower()]


def find(said):
    """整句就是某个页面的名字才算，返回网址；「雷达那个会话」不算。"""
    bare = KIND.sub('', said)
    for path, called in _all():
        if any(_sound(one) in (_sound(said), _sound(bare)) for one in called):
            return path
    return next((path for name, path in SOFT.items() if bare != said and _sound(bare) == _sound(name)), None)


def sure(said):
    """明说了是页面，不会是在说别的。"""
    return bool(re.search(r'(?:页面|界面|页|首页|主页|会话列表|对话记录)$', said))


def title(path):
    """网址是哪一页；认不出返回空。"""
    known = [(at, called[0]) for at, called in _all() if path == at or path.startswith(at+'/')]
    name = max(known, key=lambda one: len(one[0]))[1] if known else ''
    return name+('' if not name or name.endswith(('页', '列表', '记录')) else '页')


def opened(path):
    return dict(spoken='打开'+title(path), open=path)
