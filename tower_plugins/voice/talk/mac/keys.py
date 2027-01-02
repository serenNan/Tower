"""通用动作：按常用键、滚动页面、点顶部菜单栏、停止系统录屏。默认后台执行，不抢窗口不动鼠标；高风险菜单先问。"""
import os
import re
import signal
import subprocess
import time

from .. import log, voice_brief as brief
from . import act, keyed, press, record_ui, screen

STOP_WAIT_S = 0.8

HOTKEYS = {'undo': ['cmd', 'z'], 'select_all': ['cmd', 'a']}
SCROLL_SPECS = {
    'up': ('up', 'line', 6, '向上滚了'),
    'down': ('down', 'line', 6, '向下滚了'),
    'left': ('left', 'line', 6, '向左滚了'),
    'right': ('right', 'line', 6, '向右滚了'),
    'page_up': ('up', 'page', 1, '向上翻了页'),
    'page_down': ('down', 'page', 1, '向下翻了页'),
}
QUIT_CN = re.compile(r'退出|结束|关闭全部')
QUIT_EN = re.compile(r'(?<![a-z])(?:quit|exit)(?![a-z])', re.I)


class AskMenu(press.Ask):
    """高风险菜单项：先请用户点头再点。"""
    def __init__(self, where, path):
        Exception.__init__(self)
        joined = '里的'.join(brief.shorten(part, 15) for part in path[-2:])
        self.identity = ['mac', 'menu', where.pid, where.id, list(path), time.time()]
        self.name = where.name
        self.text = f'点菜单「{" > ".join(path)}」'
        self.prompt = f'要在{where.name}里点菜单「{joined}」，确认吗？'


def _risky_menu(path):
    return any(press._risky(part) or QUIT_CN.search(re.sub(r'\s', '', part)) or QUIT_EN.search(part) for part in path)


def press_key(app, key, label, still, wait=0):
    where = screen.window(app, wait)
    press._go(still)
    if key in HOTKEYS:
        act.tool('hotkey', f'{where.name}里没按成{label}', 6, pid=where.pid, window_id=where.id, session=screen.SESSION, keys=HOTKEYS[key], post_action_wait='none')
        return f'在{where.name}里按了{label}'
    act.tool('press_key', f'{where.name}里没按成{label}', 6, pid=where.pid, window_id=where.id, session=screen.SESSION, key=key, post_action_wait='none')
    # 飞书这类覆盖搜索弹窗后台可能吞掉 Esc：还在就用 foreground 短暂发一次并自动切回原窗口
    if key == 'escape' and where.name in keyed.PAGES:
        target = app or keyed.owner(app, wait)
        if target and not keyed._until(min(keyed.OPENS_S, .4), lambda: not keyed._box(target)):
            press._go(still)
            act.tool('press_key', f'{where.name}里没按成{label}', 6, pid=where.pid, window_id=where.id, session=screen.SESSION, key=key, delivery_mode='foreground', post_action_wait='none')
    return f'在{where.name}里按了{label}'


def scroll(app, way, still, wait=0):
    where = screen.window(app, wait)
    direction, by, amount, said = SCROLL_SPECS[way]
    press._go(still)
    act.tool('scroll', f'{where.name}没滚动成', 6, pid=where.pid, window_id=where.id, session=screen.SESSION, direction=direction, by=by, amount=amount, post_action_wait='none')
    return f'在{where.name}里{said}'


def _invoke_menu(where, path):
    joined = '里的'.join(brief.shorten(part, 15) for part in path[-2:])
    act.tool('invoke_menu', f'{where.name}里没点成{joined}', 6, pid=where.pid, window_id=where.id, path=list(path), session=screen.SESSION)
    return f'在{where.name}里点了{joined}'


def menu(app, path, still, wait=0):
    where = screen.window(app, wait)
    if _risky_menu(path):
        raise AskMenu(where, path)
    press._go(still)
    return _invoke_menu(where, path)


def confirmed_menu(item, still):
    _, _, pid, number, path, asked = item['identity']
    if not 0 <= time.time()-asked <= press.YES_S:
        raise act.Failed('隔太久了，没点，要点就再说一遍')
    if not any((one['pid'], one['window_id']) == (pid, number) for one in act._windows('看不清窗口还在不在，没点')):
        raise act.Failed('那个窗口不在了，没点')
    press._go(still)
    return _invoke_menu(screen.Window(pid, number, item['name']), path)


class AskSlider(press.Ask):
    def __init__(self, where, spot, marks, value):
        Exception.__init__(self)
        self.identity = ['mac', 'slider', where.pid, where.id, spot.name, list(spot.at), marks, value, time.time()]
        self.name = where.name
        self.text = f'把「{spot.name}」滑块调到{value}'
        self.prompt = f'要在{where.name}里{self.text}，确认吗？'


def _slider(where, name):
    view = screen.look(where, lambda view: view.sliders)
    matches = [spot for spot in view.sliders if spot.name == name and not spot.secret]
    if len(matches) != 1 or view.cut:
        raise act.Failed('没认准滑块，没动')
    return matches[0], view.marks


def slider(app, name, value, still, wait):
    where = screen.window(app, wait)
    spot, marks = _slider(where, name)
    press._go(still)
    raise AskSlider(where, spot, marks, value)


def confirmed_slider(item, still):
    _, _, pid, number, name, at, marks, value, asked = item['identity']
    if not 0 <= time.time()-asked <= press.YES_S:
        raise act.Failed('隔太久了，没调滑块')
    if not any((one['pid'], one['window_id']) == (pid, number) and one['is_on_screen'] for one in act._windows('没看到原窗口')):
        raise act.Failed('原窗口不在了，没调滑块')
    where = screen.Window(pid, number, item['name'])
    spot, current = _slider(where, name)
    if list(spot.at) != at or not screen.same(marks, current):
        raise act.Failed('页面变了，没调滑块')
    press._go(still)
    press._do('set_value', where, spot, '滑块没调成', value=value)
    rows, _, cut = screen._read(where)
    values = [one.get('value') for one in rows if one.get('role') == 'AXSlider' and one.get('label') == name and screen._spot(one).at == spot.at]
    if cut or len(values) != 1 or not re.fullmatch(value+r'(?:\.0+)?', str(values[0])):
        raise act.Failed('已尝试调整，没核实结果，不重复操作')
    return f'{name}已调到{value}'


def _record_pids():
    """仅查当前用户正在录屏的 screencapture -v 进程，不波及交互式截屏或其他用户。"""
    try:
        proc = subprocess.run(['pgrep', '-u', str(os.getuid()), '-f', r'^(/usr/sbin/)?screencapture -v( |$)'], capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError) as error:
        log('动电脑 pgrep '+type(error).__name__, -1)
        raise act.Failed('没查清录屏状态，先不操作') from error
    log('动电脑 pgrep 录屏', proc.returncode)
    if proc.returncode not in (0, 1):
        raise act.Failed('没查清录屏状态，先不操作')
    return [int(line) for line in proc.stdout.splitlines() if line.strip().isdigit()]


def stop_record(still):
    """结束 macOS 系统录屏：给当前用户的 screencapture 录屏进程发 SIGINT 正常落盘并复核退出。"""
    press._go(still)
    pids = _record_pids()
    if not pids:
        return record_ui.stop(still)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGINT)
        except ProcessLookupError:
            continue
        except OSError as error:
            raise act.Failed('录屏没停下来，手动点顶部停止') from error
    if not keyed._until(STOP_WAIT_S, lambda: not _record_pids()):
        raise act.Failed('录屏没停下来，手动点顶部停止')
    return '已停止录屏'
