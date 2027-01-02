"""看清要动的是哪个窗口，里面有哪些能点的、能填的。只看不动。"""
import hashlib
import re
import subprocess
import time
from pathlib import Path
from typing import NamedTuple

from . import act, apps, close

SESSION = 'tower-voice'
LISTED, NAME = 120, 20      # 给前台看的，最多列多少处、名字留多长：只为认得出是哪个，不是让它读正文
MOST, WALK_MS, READ_S = 1500, 2500, 8          # 网页太长只看前面这么多；头一回看网页要先叫醒它，两三秒
KINDS = {'AXButton': '按钮', 'AXPopUpButton': '下拉按钮', 'AXMenuButton': '下拉按钮', 'AXLink': '链接', 'AXCheckBox': '勾选框', 'AXRadioButton': '页签', 'AXTab': '页签', 'AXRow': '条目', 'AXCell': '条目', 'AXMenuItem': '条目', 'AXStaticText': '条目'}
LIST_ROLES = {'AXRow', 'AXCell', 'AXMenuItem'}
POPUP_HINT = {'esc', '退出搜索', '移动光标', '选择条目', '搜索历史', '常用'}
HANDS_OFF = {'Tower', *close.TERMINALS}      # 话多半是在这里说的；终端里打字等于下命令
FIELDS = {'AXTextField', 'AXTextArea', 'AXComboBox', 'AXSearchField'}
FRAME = {'AXCloseButton', 'AXMinimizeButton', 'AXFullScreenButton', 'AXZoomButton'}
SEARCH = re.compile(r'搜索|搜一搜|查找|(?<![a-z])(?:search|find)(?![a-z])', re.I)


class Window(NamedTuple):
    pid: int
    id: int
    name: str


class Spot(NamedTuple):
    """窗口里的一处：name 是它叫什么，认不出来的空着；raw 是框里现在的内容，一字不动；at 是位置。"""
    token: str
    role: str
    name: str
    raw: str
    secret: bool
    seek: bool
    web: bool
    at: tuple


class View(NamedTuple):
    presses: list       # 能点的
    fields: list        # 能填的
    marks: dict         # 窗口现在的样子，只留指纹：等用户点头后核对还是不是这一页
    cut: bool           # 东西太多，没看全
    clear: bool         # 看得到正文，换了页认得出；只露出几个按钮的不算
    sliders: tuple = ()


def _name(path):
    return next((app.name for app, _ in apps.installed() if app.path == path), Path(path).stem)


def window(app=None, wait=0, press=False):
    """说了软件就是它最前面的窗口；没说就是眼前这个。眼前是 Tower、终端的，往后找第一个没被挡住的。
    press：只点不打字；点名 Tower 的可以点，终端不行。"""
    now, shown, front = act._seen(app, wait)
    paths = dict(map(tuple, now['running']))
    ours = lambda one: Path(paths.get(one['pid'], '')).stem in (close.TERMINALS if press and app else HANDS_OFF)
    if not ours(front):
        return Window(front['pid'], front['window_id'], app.name if app and app.path else _name(paths.get(front['pid'], '')) or '这个窗口')
    if app:
        raise act.Failed(app.name+('里的我不点' if press else '里的我不打字'))
    behind = next((one for one in shown if not ours(one) and min(act._box(one)[2:]) > 150), None)
    box = behind and act._box(behind)
    if not behind or any(act._shared(act._box(one), box) > box[2]*box[3]/2 for one in shown if one['z_index'] > behind['z_index']):
        raise act.Failed('没看出是哪个软件，带上软件名再说一遍')
    return Window(behind['pid'], behind['window_id'], _name(paths.get(behind['pid'], '')) or '这个窗口')


def _spot(one):
    text = lambda key: ' '.join(str(one.get(key) or '').split())
    frame, field = one.get('frame') or {}, one.get('role') in FIELDS
    raw = str(one.get('value') or '') if field and text('value') != text('placeholder') else ''
    name = text('label')
    if field:       # 没起名字的框，工具拿里面的内容当名字：那是用户写的字，不能当框名
        name = text('placeholder') or text('description') or text('title') or name
        name = '' if raw and apps.plain(name)[:20] == apps.plain(raw)[:20] else name
    seek = 'AXSearchField' in (one.get('role'), one.get('subrole')) or field and one.get('role') != 'AXTextArea' and len(name) < 30 and bool(SEARCH.search(name))
    return Spot(one.get('element_token'), one.get('role', ''), name, raw, one.get('subrole') == 'AXSecureTextField', seek, bool(one.get('in_web_content')), tuple(frame.get(key, 0) for key in ('x', 'y', 'w', 'h')))


def _read(where, **more):
    """（能动手的那些, 窗口里每一处写着什么、勾没勾选没选, 是不是没看全）。软件里的正文在 observations 里，网页的在 elements 里。"""
    got = act.tool('get_window_state', '看不清'+where.name+'里有什么', READ_S, pid=where.pid, window_id=where.id, session=SESSION, include_screenshot=False, tree_format='elements', max_elements=MOST, timeout_ms=WALK_MS, **more)
    rows, more = got.get('elements') or [], got.get('observations') or []
    texts = [(one.get('role'), *(_calm(str(one.get(key) or '')) for key in ('label', 'value')), bool(one.get('selected'))) for one in [*rows, *more] if one.get('role') != 'AXMenuBarItem' and (one.get('label') or one.get('value'))]
    return [one for one in rows if one.get('enabled', True) and one.get('subrole') not in FRAME], texts, bool(got.get('truncated'))


def _mark(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def _calm(text):
    """去掉「3分钟前」、末尾的「(3)」「3条未读」这种自己会变的；别的数字都留着，订单号、金额就差在数字上。"""
    return re.sub(r'刚刚|\d+ ?(?:秒|分钟|小时)前|[(（](?:\d{1,2}|99\+)[)）]$|\d+\+? ?条(?:未读|新)(?:消息)?', '', text.strip()).strip()


def same(old, new):
    """还是不是那一页：每一处的字、勾没勾、选没选、框里的内容，照顺序比，有一处不一样就不算。宁可让他再说一遍，不能点到别人那里。"""
    return old == new


def _inside(one, two):
    """两处叠着、写的字一样：是一个东西套了两层。"""
    return apps.plain(one.name) == apps.plain(two.name) and act._shared(one.at, two.at) > .8*min(one.at[2]*one.at[3], two.at[2]*two.at[3])


def _clickable(one, in_popup):
    role, label = one.get('role'), ' '.join(str(one.get('label') or '').replace('\u200b', '').split())
    if not label or role in FIELDS | {'AXMenuBarItem', 'AXSlider'}:
        return False
    if 'AXPress' in one.get('actions', ()) or role in LIST_ROLES:
        return True
    return in_popup and role == 'AXStaticText' and len(label) <= 40 and label.lower() not in POPUP_HINT


def look(where, enough):
    """看一眼窗口。enough：要找的在不在里面；头一眼没有就再看一眼，网页刚叫醒时还没全。"""
    for last in (False, True):
        rows, texts, cut = _read(where)
        in_popup = any(one.get('role') == 'AXWebArea' and one.get('label') == 'search-command-bar' for one in rows)
        presses = [_spot(one) for one in rows if _clickable(one, in_popup)]
        presses = [one for at, one in enumerate(presses) if not any(_inside(one, other) for other in presses[at+1:])]
        fields = [_spot(one) for one in rows if one.get('role') in FIELDS]
        marks = dict(texts=[_mark(repr(one)) for one in texts], boxes=_mark(repr([one.raw for one in fields])))
        if any(one.get('role') == 'AXWebArea' for one in rows):      # 是网页：地址栏不算
            fields = [one for one in fields if one.web]
        if where.name in ('访达', 'Finder'):                          # 文件名也是框，填进去就改名了
            fields = [one for one in fields if one.seek]
        sliders = tuple(_spot(one) for one in rows if one.get('role') == 'AXSlider' and one.get('label') and one.get('element_token'))
        view = View(presses, fields, marks, cut, len(set(texts)) >= 5 and sum(one[0] == 'AXStaticText' for one in texts) >= 2, sliders)
        if last or enough(view):
            return view
        time.sleep(.4)


def listed(app):
    """（软件名, 窗口里能点能填的都叫什么）。写成给前台读的字；同名的写一共几个。"""
    if app.name in HANDS_OFF or Path(app.path).stem in HANDS_OFF:
        raise act.Failed(app.name+'里的我不看，要看哪页、哪个会话直接说')
    where = window(app)
    view = look(where, lambda view: view.presses)
    names = [f'{KINDS[one.role]} {one.name[:NAME]}' for one in view.presses if one.role in KINDS]+['密码框' if one.secret else '搜索框' if one.seek else f'输入框 {one.name[:NAME] or "没写名字"}' for one in view.fields]
    names.extend(f'滑块 {one.name[:NAME]}' for one in view.sliders)
    each = [name+(f'（{names.count(name)}个）' if names.count(name) > 1 else '') for name in dict.fromkeys(names)]
    if not each:
        raise act.Failed(where.name+'不让别的程序看它里面有什么')
    return where.name, '；'.join(each[:LISTED])+('；后面还有，没列全' if len(each) > LISTED or view.cut else '')


_DOCK_BADGE = '''tell application "System Events"
  tell process "Dock"
    set out to ""
    repeat with itemRef in UI elements of list 1
      try
        set n to name of itemRef
        set b to value of attribute "AXStatusLabel" of itemRef
        if b is missing value then
          set s to ""
        else
          set s to (b as text)
        end if
        set out to out & n & tab & s & linefeed
      end try
    end repeat
    return out
  end tell
end tell'''


def badge(app):
    """读程序坞图标上的未读红点角标：不切窗口、不看正文；找到返回 ''(无红点) 或角标文字，找不到/失败返回 None。"""
    if not app or app.name in HANDS_OFF or Path(app.path).stem in HANDS_OFF:
        return None
    try:
        proc = subprocess.run(['osascript', '-e', _DOCK_BADGE], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode:
        return None
    targets = {apps.plain(x) for x in (app.name, Path(app.path).stem) if x}
    for line in proc.stdout.splitlines():
        name, sep, value = line.partition('\t')
        if sep and apps.plain(name) in targets:
            return value.strip()
    return None


def badge_text(value):
    if value is None:
        return ''
    if not value:
        return '未读红点：无'
    return f'未读红点：{value}条' if value.isdigit() else f'未读红点：{value}'
