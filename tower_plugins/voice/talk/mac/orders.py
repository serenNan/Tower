"""把模型照 rules/mac.md 写的命令变成一件件要做的事。听懂用户的话不归这里，那是模型读规则的事。"""
import re
from urllib.parse import quote, urlsplit

from . import apps

FOLDERS = {'Desktop': '桌面', 'Downloads': '下载', 'Documents': '文稿'}
WHERE = {'靠左': 'left', '靠右': 'right', '上半屏': 'top', '下半屏': 'bottom', '铺满': 'full', '居中': 'center', '放大': 'bigger', '缩小': 'smaller'}
MEDIA = {'暂停': 'pause', '继续': 'play', '下一首': 'next', '上一首': 'prev'}
KEYS = {'退出': 'escape', '回车': 'return', '上': 'up', '下': 'down', '左': 'left', '右': 'right', '空格': 'space', '切项': 'tab', '撤销': 'undo', '全选': 'select_all'}
SCROLLS = {'向上': 'up', '向下': 'down', '向左': 'left', '向右': 'right', '上翻': 'page_up', '下翻': 'page_down'}
MOST = 12
MOST_SHUT = 6      # 一口气要关这么多以上，多半是把「全都关了」列成了一串
HAND = re.compile(r'(点|填|搜索) ?「(.+?)」(?: ?第 ?(\d+) ?个)?(?: ?到 ?「(.+?)」)?(?: ?在 ?([^「」]+))?')
MENU = re.compile(r'菜单 ?「(.+?)」(?: ?在 ?([^「」]+))?')
TAIL = re.compile(r'(\S+?)(?: ?在 ?([^「」]+))?')


class Unclear(Exception):
    """命令没照规则写，或说的软件电脑上没有；写着要念给用户听的话，空的是不值得念。"""


def _app(name, loose=True):
    app = apps.find(name, loose)
    if not app:
        raise Unclear(f'电脑上没找到{name}' if name else '')
    return app


def _site(rest):
    url, _, name = rest.partition(' ')
    url = quote(url, safe="%/:?#[]@!$&'()*+,;=~")      # 搜索的字常照原样写在网址里
    try:
        host = urlsplit(url).hostname
    except ValueError:
        host = None
    if not re.fullmatch(r'https://[\x21-\x7e]+', url) or not host or '.' not in host:
        raise Unclear
    return dict(do='site', url=url, name=name.strip() or host.removeprefix('www.'))


def _find(rest, fetch):
    place, _, what = rest.partition(' ')
    folder = next((folder for folder, name in FOLDERS.items() if name == place), None)
    what = re.sub(r'[^\w\s.-]', '', what).strip()
    if not folder and place != '全部' or not what:
        raise Unclear
    return dict(do='find', what=what, folder=folder, open=fetch)


def _volume(rest):
    if rest in ('大', '小'):
        return dict(do='volume', to='+' if rest == '大' else '-')
    if not re.fullmatch(r'\d{1,3}[%％]?', rest) or int(rest.rstrip('%％')) > 100:
        raise Unclear
    return dict(do='volume', to=int(rest.rstrip('%％')))


def _hand(verb, words, nth, into, app):
    """点按钮、填字、搜索：要用的字写在「」里。"""
    if into and verb != '填' or nth and verb != '点':
        raise Unclear
    more = dict(nth=int(nth)) if nth else {}
    return dict(do=dict(点='press', 填='fill', 搜索='search')[verb], what=words.strip(), into=(into or '').strip(), app=_app(app.strip()) if app else None, **more)


def _menu(raw, app):
    parts = [part.strip() for part in re.split(r'[>→＞]', raw)]
    if len(parts) < 2 or any(not part for part in parts):
        raise Unclear
    return dict(do='menu', path=parts, app=_app(app.strip()) if app else None)


def _tail(rest, table, kind, field):
    got = TAIL.fullmatch(rest)
    if not got or got.group(1) not in table:
        raise Unclear
    who = got.group(2)
    return dict(do=kind, **{field: table[got.group(1)], 'label': got.group(1), 'app': _app(who.strip()) if who else None})


def _capture(kind, rest):
    if not rest:
        return dict(do=kind, pick=False, app=None)
    if rest == '选区':
        return dict(do=kind, pick=True, app=None)
    if kind == 'start_record' and rest in ('小球', '代选', '左半屏', '右半屏', '上半屏', '下半屏', '整屏'):
        return dict(do=kind, pick=False, app=None, area=rest)
    return dict(do=kind, pick=False, app=_app(rest))


def _one(order):
    edit = re.fullmatch(r'改字 ?「([^「」]+)」(?: ?第 ?(\d+) ?个)?(?: ?在 ?「([^「」]+)」 ?[那这]一?行)? ?为 ?「([^「」]+)」(?: ?在 ?([^「」]+))?', order)
    if edit:
        target, nth, row, value, owner = edit.groups()
        if not target.strip() or not value.strip() or (row and not row.strip()) or (nth and int(nth) < 1):
            raise Unclear
        return dict(do='visual_edit', target=target, value=value, nth=int(nth) if nth else None, row=row, app=_app(owner.strip()) if owner else None)
    slider = re.fullmatch(r'调滑块 ?「([^「」]+)」 ?(100|[0-9]{1,2})(?: ?在 ?([^「」]+))?', order)
    if slider:
        name, value, owner = slider.groups()
        return dict(do='slider', name=name, value=str(int(value)), app=_app(owner.strip()) if owner else None)
    hand = HAND.fullmatch(order)
    if hand:
        return _hand(*hand.groups())
    menu = MENU.fullmatch(order)
    if menu:
        return _menu(*menu.groups())
    verb, _, rest = order.partition(' ')
    rest = rest.strip()
    if order in ('静音', '取消静音'):
        return dict(do='volume', to='off' if order == '静音' else 'on')
    if order in MEDIA:
        return dict(do='media', key=MEDIA[order])
    if order == '停止录屏':
        return dict(do='stop_record')
    if order == '录屏状态':
        return dict(do='record_status')
    if order == '开始录屏 当前框':
        return dict(do='start_record', pick=False, app=None, area='当前框')
    if verb == '打开录屏':
        return dict(_capture('start_record', rest), pick=True)
    if verb in ('截屏', '开始录屏'):
        return _capture('screenshot' if verb == '截屏' else 'start_record', rest)
    if verb == '按键':
        return _tail(rest, KEYS, 'key', 'key')
    if verb == '滚动':
        return _tail(rest, SCROLLS, 'scroll', 'way')
    if verb in WHERE:
        return dict(do='place', app=_app(rest) if rest else None, where=WHERE[verb])
    if verb in ('打开', '关闭', '收起') and (rest or verb == '收起'):
        return dict(do=dict(打开='open', 关闭='close', 收起='hide')[verb], app=_app(rest, verb != '关闭') if rest else None)      # 关错了收不回来：名字得说全
    if verb == '打开找到的' and rest:
        return dict(do='found', which=rest)
    if verb == '打开收藏' and rest.strip('「」 '):
        return dict(do='mark', what=rest.strip('「」 '))
    if verb in ('找文件', '打开文件'):
        return _find(rest, verb == '打开文件')
    if verb in ('看标签页', '切标签页') and bool(rest) == (verb == '切标签页'):
        return dict(do='tab', to=rest, app=None)
    if verb == '网址':
        return _site(rest)
    if verb == '音量':
        return _volume(rest)
    raise Unclear


def read(text):
    """返回要做的几件事，按写的顺序；有一件没照规则写就抛 Unclear，一件都不办。"""
    orders = [' '.join(order.split()) for order in re.findall('(?:「[^」]*」|[^；;\n])+', text) if order.strip()]
    if not 0 < len(orders) <= MOST:
        raise Unclear
    steps, last = [_one(order) for order in orders], None
    if sum(step['do'] == 'close' for step in steps) > MOST_SHUT:
        raise Unclear(f'一次最多关{MOST_SHUT}个，一个都没关，要关的分两次说')
    if sum(step['do'] in ('start_record', 'stop_record', 'record_status') for step in steps) > 1:
        raise Unclear('一次只办一件录屏操作，没改变当前录屏')
    for step in steps:                       # 没写是谁的窗口：前面刚打开过，说的就是它
        if step['do'] in ('open', 'site', 'mark'):
            last = step.get('app') or apps.BROWSER
        elif step['do'] in ('place', 'hide', 'press', 'fill', 'search', 'tab', 'key', 'scroll', 'menu', 'slider', 'visual_edit') or step['do'] in ('screenshot', 'start_record') and not step.get('pick') and not step.get('area'):
            step['app'] = step['app'] or last
    return steps
