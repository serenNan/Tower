"""当场办：这句要办什么由模型照规则听懂（voice_aim），这里给它备资料、照它说的办；不归它管的返回 None 交给前台。"""
import re
import time
from concurrent.futures import ThreadPoolExecutor

from . import log, voice_aim as aim, voice_brief as brief, voice_confirm as pending, voice_diary as diary
from . import voice_dispatch as dispatch, voice_judge as judge, voice_names as names, voice_pages as pages

# 打断时只说这些，就是让它别念了，不用再答
HUSH = re.compile(r'(?:(?:好了?|行了?|嗯|哦|停|停下来?|停一下|别[说念讲]了|不用[说念讲]了|打住|够了|安静|闭嘴|知道了|可以了|明白了?)[，,。.！!、\s]*)+')
RECENT_S = 600
KEEP_S = 20           # 提前听懂的留这么久：等他说完、页面送过来
LONGEST_S = 10        # 听懂加把关，再久就不等了
HEARD = '（语音听写，可能有同音错字）'
_pool = ThreadPoolExecutor(4, 'voice-aim')
_side = ThreadPoolExecutor(4, 'voice-life')      # 和把关同时问，不多等
_asked = {}           # 提前问着的：（原话, 他正在看哪, 前文说到哪）→（什么时候问的, 回答）
_last = None          # 最近当场派出去的一条：时间、会话名、指令


def _understand(text, seeing, rows, lately):
    """听懂这句；是带话的顺便问好要不要先确认，省得办的时候再等。"""
    from . import mac
    now = mac.apps.running()
    rest = [app.name for app, _ in mac.apps.installed() if app.name not in now]
    before = [('用户' if item['role'] == 'me' else '助手', item['text']) for item in lately if item.get('text')]
    goal = aim.aim(text, rows, before, [f'{called[0]}：{what}' for _, called, what in pages._rows()], (now, rest), seeing, mac.choices())
    if goal and goal['do'] == 'send':
        takers = names.spoken(goal['row']['title']) == dispatch.HUBS[0] and dispatch.takers(rows)
        life = takers and _side.submit(judge.helper, goal['text'])
        goal['verdict'] = judge.risky(goal['text'], text, dispatch.awaited(goal['row'], rows), dispatch.habits.rows())
        who = life and life.result()
        goal['row'] = who and who in takers and dispatch.helper_row(who, rows) or goal['row']
    return goal


def ask(text, at=None, on=None):
    """开始听懂这句，不等；同一句刚问过、前文没变就接着用。at、on 是他正看着的会话和页面。读不到会话返回 None。"""
    try:
        rows = [row for row, _ in dispatch._sessions(reuse=True)]
    except RuntimeError as error:
        log('会话现状读取失败 '+type(error).__name__, -1)
        return None
    now, lately = time.monotonic(), diary.recent(4)
    key = text, dispatch._seeing(rows, at, on or ''), lately[-1]['id'] if lately else ''      # 上一句刚办完，「它」指的就变了
    for old in [old for old, (when, _) in list(_asked.items()) if now-when > KEEP_S]:
        _asked.pop(old, None)
    kept = _asked.get(key) or (now, _pool.submit(_understand, *key[:2], rows, lately))
    _asked[key] = kept
    return kept[1]


def same(old, new):
    """听写改过错字：按改之前那句听懂的，改之后还算数。"""
    for (text, *rest), kept in list(_asked.items()):
        if text == old:
            _asked[new, *rest] = kept


def _goal(asking):
    try:
        return asking and asking.result(LONGEST_S)
    except Exception as error:      # 听不懂不能连话都丢了：交给前台
        log('没听懂要办什么 '+type(error).__name__, -1)
        return None


def quick(asking):
    """听懂了是打开、动电脑这些，字面不用再改。"""
    goal = _goal(asking)
    return bool(goal and goal['do'] in ('open', 'page', 'mac', 'output', 'rest'))


def _opened(row):
    return dict(spoken='打开'+brief.name(row['title'])+('，它在休眠，发句话就醒' if row.get('sleeping') else ''), open=brief.where(row['pane_id']))


def _send(goal, text, still, heard):
    global _last
    if goal.get('verdict', False) is None:      # 把关的没赶上：前台再看一遍，单纯提问的它能直接发，不急着拿去问他
        return None
    if goal['row'].get('asleep'):
        data = dispatch.wake_then_send(goal['row'], text, HEARD if heard else '', goal.get('verdict'), still)
        if data and data['ok']:
            _last = time.time(), goal['row']['title'], text
        return data and dict(spoken=data['spoken'])
    row = next(((row, pane) for row, pane in dispatch._sessions(reuse=True) if row['pane_id'] == goal['row']['pane_id']), None)
    if not row:
        return None
    code, data = dispatch.order(*row, text, text, still, HEARD if heard else '', goal.get('verdict'), turn=time.time(), answer_first=True)
    log('当场派发 '+row[0]['pane_id'], code)
    if data['ok']:
        _last = time.time(), brief.name(row[0]['title']), text
    return dict(spoken=data['spoken'])


def handle(text, at=None, on=None, still=lambda: True, locked=False, heard=False):
    """当场办完返回 dict(spoken=要念的话, open=要打开的页面, far=要在电脑上翻)。heard：话是听写来的。"""
    from . import mac
    goal = _goal(ask(text, at, on))
    _asked.clear()               # 办过就不算了：同一句再说一遍，得按新的前文重新听
    if not goal or not goal['do'] or not still():
        return None
    if goal['do'] == 'rest':
        return dict(restOnce=True, spoken='已休眠，叫一声小克就恢复实时对话')
    if goal['do'] == 'output':
        if locked:
            return dict(spoken='请解锁后再改助手播报')
        return dict(outputMuted=goal['muted'], spoken='助手已静音，仍在听' if goal['muted'] else '助手已取消静音')
    if goal['do'] == 'mac':
        return mac.handle(goal['text'], locked, still, turn=time.time())
    if goal['do'] == 'send':
        return _send(goal, text, still, heard)
    done = _opened(goal['row']) if goal['do'] == 'open' else pages.opened(pages.find(goal['page']))
    return dict(done, far=True) if goal['far'] else done


def lately():
    """前台没经手的那条派发，附给它看，用户说「再跟它说」时才对得上。"""
    if not _last or time.time()-_last[0] > RECENT_S:
        return ''
    return f'刚才系统已替用户派给{_last[1]}：{brief.shorten(_last[2], 40)}'
