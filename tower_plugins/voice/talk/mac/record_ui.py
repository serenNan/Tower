"""系统录屏工具栏。只操作系统进程中具名的按钮，不盲点屏幕。"""
import os
import plistlib
import subprocess
import time

from .. import log
from . import act, keyed, press, screen

UI = '/System/Library/CoreServices/screencaptureui.app/Contents/MacOS/screencaptureui'
SCREENSHOT_APP = '/System/Applications/Utilities/Screenshot.app'
SORRY = '没看清系统录屏工具栏，请检查屏幕上的选框和菜单栏停止按钮'
PART = ('录制所选部分', 'Record Selected Portion')
FULL = ('录制整个屏幕', 'Record Entire Screen')
RECORD = ('录制', 'Record')
CLOSE = ('关闭', 'Close')
NO_ACCESS = ('-25211', '不允许辅助访问', 'not allowed assistive access')
MENU = '''function run(args) {
const proc = Application('System Events').processes.byName('screencaptureui');
if (!proc.exists() || String(proc.unixId()) !== args[0]) return 'absent';
const names = ['停止录屏', '停止录制', '点按停止录屏', 'Stop Screen Recording', 'Stop Recording', 'Click to stop screen recording'];
const matches = [];
for (const bar of proc.menuBars()) for (const item of bar.menuBarItems()) {
    if ([item.name(), item.description(), item.help()].some(text => names.includes(text))) matches.push(item);
}
if (matches.length !== 1) return 'unknown';
if (args[1] === 'stop') matches[0].click();
return 'recording';
}'''


def _pid():
    try:
        result = subprocess.run(['pgrep', '-u', str(os.getuid()), '-fx', UI.replace('.', r'\.')],
                                capture_output=True, text=True, timeout=2)
    except (OSError, subprocess.SubprocessError) as error:
        log('动电脑 查询系统工具栏 '+type(error).__name__, -1)
        raise act.Failed(SORRY) from error
    log('动电脑 查询系统工具栏', result.returncode)
    if result.returncode == 1:
        return None
    if result.returncode or not result.stdout.strip().isdigit():
        raise act.Failed(SORRY)
    return int(result.stdout.strip())


def _button(bar, names):
    matches = [row for row in bar['buttons'] if row.get('label') in names and row.get('enabled')]
    if len(matches) != 1 or not matches[0].get('element_token'):
        raise act.Failed(SORRY)
    return matches[0]['element_token']


def _bar(pid):
    for window in act._windows(SORRY, pid=pid):
        if not window.get('is_on_screen') or window.get('layer') != 1499:
            continue
        state = act.tool('get_window_state', SORRY, pid=pid, window_id=window['window_id'],
                         include_screenshot=False, tree_format='elements', session=screen.SESSION)
        buttons = [row for row in state.get('elements', []) if row.get('role') == 'AXButton']
        if any(row.get('label') in PART for row in buttons):
            return dict(pid=pid, window_id=window['window_id'], buttons=buttons)


def _click(bar, names, still):
    token = _button(bar, names)
    press._go(still)
    act.tool('click', SORRY, pid=bar['pid'], window_id=bar['window_id'], element_token=token, session=screen.SESSION)
    log('动电脑 系统工具栏 '+names[0], 0)


def _menu(pid, action='read'):
    try:
        proc = subprocess.run(['osascript', '-l', 'JavaScript', '-e', MENU, str(pid), action],
                              capture_output=True, text=True, timeout=6)
    except (OSError, subprocess.SubprocessError) as error:
        log('动电脑 菜单栏 '+type(error).__name__, -1)
        raise act.Failed(SORRY) from error
    if proc.returncode:
        err = ' '.join(proc.stderr.split())
        if any(word in err for word in NO_ACCESS):
            log('动电脑 菜单栏 无辅助权限', proc.returncode)
            return 'no_access'
        log('动电脑 菜单栏 '+err[:200], proc.returncode)
        raise act.Failed(SORRY)
    log('动电脑 菜单栏', 0)
    return proc.stdout.strip()


def status():
    pid = _pid()
    if not pid:
        return '没检测到系统录屏'
    if _bar(pid):
        return '系统工具栏已打开，还没开始录制'
    got = _menu(pid)
    if got == 'recording':
        return '系统正在录屏，菜单栏有停止按钮'
    if got == 'no_access':
        return '系统录屏进程在运行，菜单栏无权限核对，请看顶部停止按钮'
    raise act.Failed(SORRY)


def stop(still):
    pid = _pid()
    if not pid:
        raise act.Failed('没检测到正在进行的系统录屏')
    if _bar(pid):
        raise act.Failed('工具栏还在等你选框，没有正在录制的视频')
    press._go(still)
    got = _menu(pid, 'stop')
    if got == 'no_access':
        raise act.Failed('后台没权限点顶部停止按钮，请手动点菜单栏停止，或给后台开辅助权限后再试')
    if got != 'recording' or not keyed._until(8, lambda: _pid() != pid):
        raise act.Failed('无法确认录屏停止，请检查菜单栏停止按钮')
    return '已停止录屏，视频由系统保存'


def _selection(box):
    size = act.tool('get_screen_size', SORRY)
    left, top, width, height = map(round, box)
    if (min(left, top) < 0 or min(width, height) < 1 or left+width > size.get('width', 0)
            or top+height > size.get('height', 0)):
        raise act.Failed('目标超出主屏，没改选框')
    return dict(X=left, Y=top, Width=width, Height=height)


def _prepare(rect):
    data = [part for key, value in rect.items() for part in (key, '-int', str(value))]
    act.run('defaults', 'write', 'com.apple.screencapture', 'last-selection', '-dict', *data, sorry=SORRY)
    act.run('defaults', 'write', 'com.apple.screencapture', 'last-selection-display', '-int', '0', sorry=SORRY)
    if not _matches(rect):
        raise act.Failed('系统没有接受选框设置，没开始录制')


def _matches(rect):
    data = act.run('defaults', 'export', 'com.apple.screencapture', '-', sorry=SORRY)
    try:
        prefs = plistlib.loads(data.encode())
    except (ValueError, plistlib.InvalidFileException) as error:
        raise act.Failed(SORRY) from error
    return prefs.get('last-selection') == rect and prefs.get('last-selection-display') == 0


def _show():
    act.run('open', '-a', SCREENSHOT_APP, sorry=SORRY)
    bar = keyed._until(3, lambda: (pid := _pid()) and _bar(pid))
    if not bar:
        raise act.Failed(SORRY)
    return bar


def _mode(bar, mode, still):
    _click(bar, mode, still)
    time.sleep(.15)
    current = _bar(bar['pid'])
    if not current or current['window_id'] != bar['window_id']:
        raise act.Failed(SORRY)
    _button(current, RECORD)
    return current


def operate(box, preview, full, still, current=False):
    rect = _selection(box) if box else None
    pid = _pid()
    bar = _bar(pid) if pid else None
    if pid and not bar:
        raise act.Failed('系统录屏正在运行或准备中，没重复打开，请看菜单栏')
    if current and not bar:
        raise act.Failed('刚才的选框已关闭，没开始录屏')
    if rect and bar and not _matches(rect):
        _click(bar, CLOSE, still)
        if not keyed._until(7, lambda: not _pid()):
            raise act.Failed('原工具栏还没退出，没重新开录')
        bar = None
    if not bar:
        press._go(still)
        if rect:
            _prepare(rect)
        bar = _show()
    if full or rect or current or preview or not any(row.get('label') in RECORD for row in bar['buttons']):
        bar = _mode(bar, FULL if full else PART, still)
    _button(bar, RECORD)
    log('动电脑 录屏工具栏已核实', 0)
    if rect and not preview:
        return '请核对屏幕上的选框，还没开录，范围正确就说按当前框开始录屏'
    if preview:
        return '系统录屏工具栏已打开，请看选框，还没开始录制'
    _click(bar, RECORD, still)
    pid = bar['pid']

    def started():
        if _pid() != pid or _bar(pid):
            return None
        got = _menu(pid)
        return got if got in ('recording', 'no_access') else None

    got = keyed._until(3, started)
    if got == 'recording':
        return '系统正在录屏，菜单栏有停止按钮'
    if got == 'no_access':
        return '已开始录屏，菜单栏应有停止按钮'
    raise act.Failed('已点录制，暂未确认开录，请看菜单栏停止按钮')
