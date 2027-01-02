"""浏览器的标签页：念出来有哪些，换到哪一个。"""
import hashlib
import json
import re
import time

from tower_app.features.web.core import safe_save
from .. import voice_brief as brief, voice_confirm as pending
from . import act, apps, press, screen

SAID = 8             # 一口气最多念几个
SHALLOW = 4          # 标签条在窗口表层；不往网页深处看，网页再长也挤不掉它
NUMBERS = dict(zip('一二三四五六七八九十', range(1, 11)))
MORE = re.compile(r' [-–—] (?:高?内存用量|正在播放|已静音|High memory|Memory usage|Audio|Tab muted).*$', re.I)      # 浏览器自己在名字后面加的


def _tabs(where):
    """[(名字, 是不是正开着, 能点的那处)]，从左到右。"""
    seen, _, cut = screen._read(where, max_depth=SHALLOW)
    rows = [one for one in seen if one.get('role') == 'AXRadioButton' and one.get('subrole') == 'AXTabButton' and not one.get('in_web_content')]
    if cut or not rows:
        raise act.Failed(where.name+('的标签页太多，没看全' if rows else '里没看到标签页'))
    return [(MORE.sub('', str(one.get('label') or '')) or '没有名字的', bool(one.get('selected')), screen._spot(one)) for one in rows]


def _on(tabs):
    return next((at for at, one in enumerate(tabs) if one[1]), 0)


def _mark(name):
    return hashlib.sha256(name.encode()).hexdigest()[:12]


def _trail():
    """上回是从哪个标签页换过来的，只记指纹；前台的命令行和网页服务是两个进程，记在文件里。"""
    return pending._folder()/'.tabs'


def _came_from(tabs):
    """刚才是我换的、现在还停在换到的那个：说「上一个」指的是换之前那个。没有就是左边那个。"""
    try:
        (at, old), new = json.loads(_trail().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    names = [_mark(one[0]) for one in tabs]
    if [_on(tabs), names[_on(tabs)]] != new:
        return None
    return at if at < len(names) and names[at] == old else names.index(old) if names.count(old) == 1 else None


def listed(app, wait=0):
    tabs = _tabs(screen.window(app or apps.BROWSER, wait))
    names = [f'{at}，{brief.shorten(one[0], 14)}' for at, one in enumerate(tabs, 1)]
    if len(tabs) == 1:
        return '只开着一个标签页，'+brief.shorten(tabs[0][0], 20)
    return f'开着{len(tabs)}个标签页，正看着第{_on(tabs)+1}个：'+'；'.join(names[:SAID])+(f'；后面还有{len(tabs)-SAID}个' if len(tabs) > SAID else '')


def _which(where, tabs, said):
    now, number = _on(tabs), re.fullmatch(r'第 ?(\d+|[一二三四五六七八九十]) ?个', said)
    if said == '上一个':
        back = _came_from(tabs)
        at = now-1 if back is None else back
    elif said in ('下一个', '最后一个'):
        at = now+1 if said == '下一个' else len(tabs)-1
    elif number:
        at = int(NUMBERS.get(number[1], number[1]))-1
    else:
        said = said.strip('「」')
        hits = [at for at, one in enumerate(tabs) if apps.plain(said) and apps.plain(said) in apps.plain(one[0])]
        if len(hits) > 1:
            raise act.Failed(f'有{len(hits)}个标签页叫{said}：'+'；'.join(f'第{at+1}个{brief.shorten(tabs[at][0], 14)}' for at in hits[:4])+'，要哪个')
        if not hits:
            got = press._pick(where, f'他要点：标签页 {said}', [one[0] for one in tabs])
            hits = [got[0]] if got and got[0] is not None else []
        if not hits:
            raise act.Failed('没找到叫'+said+'的标签页')
        at = hits[0]
    if len(tabs) == 1:
        raise act.Failed('只开着一个标签页')
    if not 0 <= at < len(tabs):
        raise act.Failed(f'没有这个标签页，一共{len(tabs)}个，正看着第{now+1}个')
    return at


def switch(app, said, still, wait=0):
    where = screen.window(app or apps.BROWSER, wait)
    tabs = _tabs(where)
    at, now = _which(where, tabs, said), _on(tabs)
    name = brief.shorten(tabs[at][0], 20)
    if at == now:
        return '正看着的就是'+name
    press._go(still)
    press._click(where, tabs[at][2])
    for _ in range(4):
        after = _tabs(where)
        if len(after) > at and after[at][1]:
            safe_save.write(_trail(), json.dumps([[now, _mark(tabs[now][0])], [at, _mark(after[at][0])]]))
            return '切到'+name+'了'
        time.sleep(.2)
    raise act.Failed('标签页没切成')
