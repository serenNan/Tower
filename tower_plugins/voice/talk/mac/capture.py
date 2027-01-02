"""截屏和录屏区域定位。视频由系统工具栏按用户选项保存。"""
import fcntl
import os
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from .. import log
from . import act, keys, press, record_ui


def _folder():
    root = Path(os.getenv('TOWER_VOICE_CAPTURE_DIR') or Path.home()/'Pictures'/'截屏录屏')
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        log('动电脑 创建截屏目录 '+type(error).__name__, -1)
        raise act.Failed('截屏录屏文件夹打不开') from error
    return root


def _bin():
    return shutil.which('screencapture') or '/usr/sbin/screencapture'


def _target(prefix, ext):
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    folder = _folder()
    path, seq = folder/f'{prefix}-{stamp}.{ext}', 1
    while path.exists():
        path, seq = folder/f'{prefix}-{stamp}-{seq}.{ext}', seq+1
    return path


def _record_pids():
    return keys._record_pids()


def _main(app, shown, front):
    """微信常在主窗口前面开着聊天记录、图片这类小窗：说截微信，截的是主窗口。"""
    if app.name != '微信':
        return front
    return next((one for one in shown if one['pid'] == front['pid'] and one.get('title') == app.name and min(act._box(one)[2:]) > 150), front)


def screenshot(app, pick, still, wait=0):
    press._go(still)
    path = _target('截屏', 'png')
    if pick:
        cmd = [_bin(), '-i', str(path)]
        try:
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as error:
            log('动电脑 screencapture '+type(error).__name__, -1)
            raise act.Failed('没能打开选区截屏') from error
        return '已打开选区截屏，拖一下选范围'
    if app:
        _, shown, front = act._seen(app, wait)
        window = _main(app, shown, front)
        press._go(still)
        act.run(_bin(), '-x', '-l', str(window['window_id']), str(path), sorry=f'{app.name}没截成', timeout=8)
    else:
        act.run(_bin(), '-x', str(path), sorry='屏幕没截成', timeout=8)
    if not path.exists() or path.stat().st_size == 0:
        raise act.Failed((app.name if app else '屏幕')+'没截成')
    return (f'{app.name}截好了' if app else '截好了')+'，存在截屏录屏文件夹'


def _ball_shape(one):
    bounds = one.get('bounds') or {}
    width = bounds.get('width')
    return (isinstance(width, (float, int)) and 36 <= width == bounds.get('height') <= 256
            and width % 2 == 0 and one.get('window_id') and all(isinstance(bounds.get(key), (float, int)) for key in ('x', 'y')))


def _ball():
    sorry = '没认准小球，请让小球单独显示，没录屏'
    owners = [one['pid'] for one in act.tool('list_apps', sorry).get('apps', [])
              if one.get('bundle_id') == 'com.serennan.towermirror' and one.get('running') and one.get('pid')]
    if len(owners) != 1:
        raise act.Failed(sorry)
    pid, previous = owners[0], None
    for attempt in range(2):
        rows = act._windows(sorry, pid=pid)
        balls = [one for one in rows if one.get('pid') == pid and one.get('layer') == 3
                 and one.get('is_on_screen') and one.get('on_current_space') and one.get('title') == 'Tower Voice Ball' and _ball_shape(one)]
        if len(balls) != 1:
            raise act.Failed(sorry)
        box = act._box(balls[0])
        if attempt and previous != (balls[0]['window_id'], box):
            raise act.Failed(sorry)
        previous = balls[0]['window_id'], box
        if not attempt:
            time.sleep(.12)
    return box


def _region(app, area, wait):
    if area == '代选':
        raise act.Failed('要录哪一块？可以说只录小球、左半屏，或者软件名')
    if area == '小球':
        return _ball()
    if area:
        size = act.tool('get_screen_size', '没看清主屏大小，没录屏')
        width, height = size.get('width'), size.get('height')
        if not width or not height:
            raise act.Failed('没看清主屏大小，没录屏')
        if area in ('左半屏', '右半屏'):
            return (0 if area == '左半屏' else width//2, 0, width//2, height)
        return (0, 0 if area == '上半屏' else height//2, width, height//2)
    if app:
        return act._box(act._seen(app, wait)[2])


def status():
    pids = _record_pids()
    if not pids:
        return record_ui.status()
    if len(pids) != 1:
        return '检测到多个录屏进程，没改动'
    command = act.run('ps', '-p', str(pids[0]), '-ww', '-o', 'command=', sorry='没查清录屏状态')
    if command.startswith(_bin()+' -v -x -i '):
        return '检测到手选录屏进程，可能还在等框选，没重新打开'
    if command.startswith(_bin()+' -v -x -R '):
        return '区域录屏进程在运行，没重新打开'
    if command.startswith(_bin()+' -v -x /'):
        return '整屏录屏进程在运行，没重新打开'
    return '检测到录屏进程，没确认范围'


def _idle():
    if _record_pids():
        raise act.Failed('已经在录屏或等你框选了，换范围请先说停止录屏')


def start_record(app, pick, still, wait=0, area=None):
    press._go(still)
    _idle()
    box = None if area in ('整屏', '当前框') else _region(app, area, wait)
    try:
        with (_folder()/'.voice-record.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _idle()
            press._go(still)
            return record_ui.operate(box, pick, area == '整屏', still, current=area == '当前框')
    except BlockingIOError as error:
        raise act.Failed('正在启动录屏，没重复开') from error
    except OSError as error:
        log('动电脑 录屏锁 '+type(error).__name__, -1)
        raise act.Failed('录屏状态没锁定，没开始') from error
