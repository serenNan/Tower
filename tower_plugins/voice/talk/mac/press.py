"""点按钮、填字、搜索：都在后台做，不抢前台、不动鼠标。点哪个、要不要先问由模型照 rules/press.md 判断；这里照办，守住「发送、付款、提交、删除先问」。"""
import re
import time

from .. import voice_brief as brief, voice_judge as judge
from . import act, apps, screen

SHOWN = 150          # 按钮太多只给模型看这么多
TABS = {'AXRadioButton', 'AXTab'}      # 页签：只是换个看法
WROTE_S, TYPE_S = 2.5, 8      # 等字落进去、换不换第二种填法，各最多多久
YES_S = 120          # 问完过了这么久才点头，不算数：窗口多半不是当时那样了
# 按钮上写着这些的，模型说不用问也得问；有的网页爱在两个字中间加空格，去掉再比
RISKY = re.compile(r'发送|发出|发布|发表|回复|转发|分享|付款|支付|购买|下单|结算|充值|提现|转账|转帐|汇款|提交|确认|确定|删除|清空|移除|废纸篓|注销|呼叫|通话|授权')
RISKY_EN = re.compile(r'(?<![a-z])(?:send|reply|forward|share|post|publish|pay|buy|purchase|order|checkout|transfer|withdraw|submit|confirm|ok|delete|remove|erase|discard|trash|call|authorize)(?![a-z])', re.I)
# 快路径额外保守拦截：rules/press.md 里要求先问的高危或模糊词，命中一律回退走 _pick 把关
FAST_HOLD = re.compile(r'退出登录|登出|续费|申请|审批|签字|覆盖|不保存|卸载|断开|重启|关机|恢复出厂|邀请|允许|同意|继续|确认|确定|好|是')
FAST_HOLD_EN = re.compile(r'(?<![a-z])(?:sign\s*out|log\s*out|logout|renew|apply|approve|sign|overwrite|uninstall|disconnect|restart|shutdown|reset|invite|allow|agree|accept|continue|yes)(?![a-z])', re.I)
SAFE_FAST = {'全屏', '退出全屏', '重新加载', '刷新', '返回', '后退', '前进'}


def _risky(name):
    return bool(RISKY.search(re.sub(r'\s', '', name)) or RISKY_EN.search(name))


def _fast_safe(spot):
    """唯一精确命中且明显无害的网页链接或页面导航按钮：省掉一次模型问答。"""
    name = spot.name.strip()
    if _risky(name) or FAST_HOLD.search(re.sub(r'\s', '', name)) or FAST_HOLD_EN.search(name):
        return False
    return spot.role == 'AXLink' and len(name) >= 4 or name in SAFE_FAST


class Ask(Exception):
    """这个得先问用户：哪个窗口、哪个按钮、窗口当时的样子。"""
    def __init__(self, where, spot, marks, nth=None):
        super().__init__()
        self.identity, self.name, self.text = ['mac', where.pid, where.id, spot.name, list(spot.at), marks, time.time()], where.name, f'点{"第"+str(nth)+"个" if nth else ""}「{spot.name}」'
        self.prompt = f'要在{where.name}里点{"第"+str(nth)+"个" if nth else ""}「{brief.shorten(spot.name, 20)}」，确认吗？'


def _pick(where, want, names):
    """模型照规则挑：（第几个, 要不要先问）；都不是返回 (None, True)，没答上来返回 None。"""
    def read(line):
        parts = [part.strip() for part in re.split('[｜|]', line.strip().splitlines()[0])]
        which = next((part for part in parts[1:] if part == '没有' or part.isdecimal()), None)
        if which is None or which != '没有' and not 0 < int(which) <= len(names):
            return None
        return (None, True) if which == '没有' else (int(which)-1, '不问' not in parts)
    listed = '；'.join(f'{at} {brief.shorten(name, 30)}' for at, name in enumerate(names, 1))
    return judge.quick('点哪个', judge.rule('press'), f'软件：{where.name}\n{want}\n有这些：{listed}', read, 60)


def _short(name):
    """「工作 17 有在等你的」叫「工作」：后面跟的数不是名字。"""
    return re.split(r'\s+\d', name)[0]


def _named(said, spots):
    said = apps.plain(said)
    return said and ([one for one in spots if said == apps.plain(one.name)] or [one for one in spots if said == apps.plain(_short(one.name))]) or []


def _do(tool, where, spot, sorry, **more):
    act.tool(tool, sorry, 6, pid=where.pid, window_id=where.id, session=screen.SESSION, element_token=spot.token, post_action_wait='none', **more)


def _click(where, spot):
    _do('click', where, spot, f'{where.name}里的{brief.shorten(spot.name, 20)}没点成')
    return f'在{where.name}里点了{brief.shorten(_short(spot.name), 20)}'


def _go(still):
    if not still():
        raise act.Failed('已由别处接手')


def _tab(where, said, still):
    """Tower 里只换分类、换页签：别的按钮点下去是在替他管会话，一律他自己点。"""
    tabs = lambda view: _named(said, [one for one in view.presses if one.role in TABS])
    same = tabs(screen.look(where, tabs))
    if len(same) != 1:
        raise act.Failed(f'Tower里没找到叫{said}的分类，别的按钮得你自己点')
    _go(still)
    return _click(where, same[0])


def press(app, said, still, wait=0, nth=None):
    where = screen.window(app, wait, press=True)
    if where.name == 'Tower':
        return _tab(where, said, still)
    view = screen.look(where, lambda view: _named(said, view.presses))
    same = _named(said, view.presses)
    if nth and same:                        # 从上到下、从左到右数
        if nth > len(same):
            raise act.Failed(f'{where.name}里只有{len(same)}个{said}')
        same = [sorted(same, key=lambda one: (round(one.at[1]/10), one.at[0]))[nth-1]]
    if len(same) > 1:
        raise act.Failed(f'{where.name}里有{len(same)}个{said}，说第几个')
    if len(same) == 1 and not view.cut and _fast_safe(same[0]):
        _go(still)
        return _click(where, same[0])
    choices = same or view.presses[:SHOWN]
    got = _pick(where, f'他要点：{said}', [one.name for one in choices]) if choices else None
    if not same and (not got or got[0] is None):
        from . import vision
        visual = vision.click_text(where, said, still, nth)
        if visual is not None:
            return visual
        raise act.Failed(f'{where.name}里没找到{said}')
    spot, ask = (same[0], not got or got[1]) if same else (choices[got[0]], got[1])
    if ask or view.cut or _risky(spot.name):      # 没看全：也许还有同名的，问一声
        if not view.clear:
            raise act.Failed(f'{where.name}里看不清是哪一页，{spot.name}得你自己点')
        raise Ask(where, spot, view.marks, nth)
    _go(still)
    return _click(where, spot)


def confirmed(item, still):
    """用户点头了：还是那个窗口、那一页，那个位置还是这一个按钮才点。"""
    _, pid, number, name, at, marks, asked = item['identity']
    if not 0 <= time.time()-asked <= YES_S:
        raise act.Failed('隔太久了，没点，要点就再说一遍')
    if not any((one['pid'], one['window_id']) == (pid, number) for one in act._windows('看不清窗口还在不在，没点')):
        raise act.Failed('那个窗口不在了，没点')
    where = screen.Window(pid, number, item['name'])
    view = screen.look(where, lambda view: any(one.name == name for one in view.presses))
    same = [one for one in view.presses if one.name == name and _near(one.at, at)]
    if len(same) != 1 or not screen.same(marks, view.marks):
        raise act.Failed('窗口里的东西变了，没点，要点就再说一遍')
    _go(still)
    return _click(where, same[0])


def _near(one, two):
    return abs(one[0]-two[0])+abs(one[1]-two[1]) < 6


def _again(where, spot):
    """那个框现在的样子；找不着返回 None。"""
    fields = screen.look(where, lambda _: True).fields
    return next((one for one in fields if one.role == spot.role and _near(one.at, spot.at)), None) or next((one for one in fields if spot.name and one.name == spot.name), None)


def _wrote(where, spot, right):
    """读回来：（那个框现在的样子, 填对了没有）。"""
    until = time.monotonic()+WROTE_S
    while True:
        now = _again(where, spot)
        if now and right(now.raw) or time.monotonic() > until:
            return now, bool(now and right(now.raw))
        time.sleep(.2)


def _has(text, inside):
    """有几处这些字；全是标点的照原样数。"""
    return apps.plain(inside).count(apps.plain(text)) if apps.plain(text) else inside.count(text)


def _type(where, spot, text):
    """接在原来的字后面。网页在后台收不到键盘，直接改框里的内容；软件反过来。头一种没落进去、原来的字也没动，才换另一种。
    改内容是整框写回：多行框里可能有换行、图片、@ 谁，写回去就丢了，里面有字就不用这种。"""
    ways, until = [('type_text', dict(text=text))], time.monotonic()+TYPE_S
    if not spot.raw or spot.role != 'AXTextArea':
        ways.insert(0 if spot.web else 1, ('set_value', dict(value=spot.raw+text)))
    for tool, more in ways:
        try:
            _do(tool, where, spot, '字没填上', **more)
        except act.Failed:                  # 工具说没成也读回来看：没动过才换下一种，原因日志里有
            pass
        now, done = _wrote(where, spot, lambda raw: _has(text, raw) > _has(text, spot.raw))
        if done:
            return now.raw
        if not now or now.raw != spot.raw or time.monotonic() > until:
            break
        spot = now
    raise act.Failed('字没填上'+('，框里原来有字，怕弄丢就没硬改' if len(ways) == 1 and spot.raw else ''))


def _field(where, into):
    """填哪个框；没说的，除了搜索框只剩一个才敢填。"""
    fields = screen.look(where, lambda view: _named(into, view.fields) if into else view.fields).fields
    if any(one.secret for one in _named(into, fields)):
        raise act.Failed('密码要你自己输')
    secret, fields = any(one.secret for one in fields), [one for one in fields if not one.secret]
    same = _named(into, fields) if into else [one for one in fields if not one.seek] or fields
    if not same and fields:
        got = _pick(where, f'他要填的框：{into}', [one.name or '没写名字的框' for one in fields])
        same = [fields[got[0]]] if got and got[0] is not None else []
    if not same:
        raise act.Failed(f'{where.name}里没找到{into or "能填字的框"}'+('，密码要你自己输' if secret else ''))
    if len(same) > 1:
        names = list(dict.fromkeys(brief.shorten(one.name, 10) for one in same if one.name))
        raise act.Failed(f'{where.name}里有{len(same)}个框，说一下填哪个'+('：'+'、'.join(names[:4]) if len(names) > 1 else ''))
    return same[0]


def fill(app, text, into, still, wait=0):
    where = screen.window(app, wait)
    spot = _field(where, into)
    _go(still)
    now = _type(where, spot, text)
    more = '' if not spot.raw else '，接在原来的字后面' if now.startswith(spot.raw) else '，不过没接在最后，看一眼原来的字对不对'
    return (brief.shorten(spot.name, 10) or where.name)+'填好了'+more


def _boxes(view):
    return [one for one in view.fields if one.seek and not one.secret]


def search(app, text, still, wait=0):
    """只往看得出是搜索框的里面填，填好才回车：别的框一回车可能就发出去了。"""
    where = screen.window(app, wait)
    view = screen.look(where, _boxes)
    boxes, opener = _boxes(view), [one for one in view.presses if screen.SEARCH.match(one.name) and not _risky(one.name)]
    if not boxes and opener:                # 飞书这类，点了「搜索」框才出来
        _go(still)
        _click(where, opener[0])
        boxes = _boxes(screen.look(where, _boxes))
    if not boxes:
        raise act.Failed(where.name+'里没看到搜索框')
    _go(still)
    _do('set_value', where, boxes[0], '搜索框没填上', value=text)
    now, done = _wrote(where, boxes[0], lambda raw: ' '.join(raw.split()) == ' '.join(text.split()))
    if not done:
        raise act.Failed('搜索框没填上')
    _do('press_key', where, now, '填好了，没搜成', key='return')
    return f'在{where.name}里搜了{brief.shorten(text, 20)}'
