"""Windows 听写，网页这边：叫起来、问好了没有、听一段；Mac 上就不用再装识别模型。连接由单独的常驻进程守着（voice_hear_keep），网页重启不断。

连哪台、跑什么写在本机配置 TOWER_VOICE_HEAR_WINDOWS（「主机 命令」），没配就一直在 Mac 上听。用户可以在语音设置里换回 Mac。"""
import json
import socket
import subprocess
import sys
import threading
import time

from . import ROOT, _run, log, operation
from . import voice_hear_keep as keep

WAIT_S = 8                      # 话说完了那头还没装好，最多再等这么久，不行就让 Mac 听
LONG_S = 75                     # 再长那头一次装不下
START_S = 5                     # 常驻的刚叫起来，这么久内不重复叫
_lock = threading.Lock()
_started = float('-inf')
_process = None                 # 上次叫起来的那个
place = keep.place


def _ask(seconds, wav=b'', **what):
    """问常驻的那个一件事；没在跑、是旧的、没回应都是 None。"""
    if not keep.spot('sock').exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX) as link:
            link.settimeout(seconds)
            link.connect(str(keep.spot('sock')))
            link.sendall(json.dumps(dict(what, version=keep.VERSION, run=_run.get(), size=len(wav))).encode()+b'\n'+wav)
            with link.makefile('rb') as answer:
                head = json.loads(answer.readline())
        return None if head.get('old') else head
    except (FileNotFoundError, ConnectionRefusedError):      # 刚退出，或者被强行结束、只剩个空壳
        return None
    except (OSError, ValueError) as error:
        log(f'windows 听写问不到常驻的 {what["do"]} {type(error).__name__}', -1)
        return None


def _start():
    """叫起常驻的；自成一组，网页服务重启不会带走它。叫不起、刚叫起来就坏了返回 False。"""
    global _started, _process
    with _lock:
        if time.monotonic()-_started < START_S:
            return not (_process and _process.poll())
        _started, _process = time.monotonic(), None
    log('windows 听写叫起常驻的', 0)
    try:
        with (keep.spot('lock').parent/'voice-assistant.log').open('a') as errors:
            _process = process = subprocess.Popen([sys.executable, '-m', keep.__name__], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=errors, stderr=errors, start_new_session=True)
    except OSError as error:
        log(f'windows 听写叫不起常驻的 {type(error).__name__}', -1)
        return False
    threading.Thread(target=lambda: (code := process.wait()) and log('windows 听写常驻的没了', code), daemon=True).start()
    return True


@operation
def choose(where):
    if where == 'mac':
        keep.spot('mac').parent.mkdir(parents=True, exist_ok=True)
        keep.spot('mac').touch()
        _ask(5, do='drop')
    else:
        keep.spot('mac').unlink(missing_ok=True)
        warm()
    log('电脑识别放在 '+where, 0)


def drop():
    """让 Windows 那头放掉模型；没连着就什么都不做。"""
    _ask(5, do='drop')


def on():
    """这会儿该不该交给 Windows 听。"""
    return place() == 'windows' and not (_ask(.5, do='state') or {}).get('sick')


@operation
def warm():
    """一开麦、一开口就先把那头叫起来，不等它。返回这会儿是不是交给 Windows 听。"""
    if place() != 'windows':
        return False
    if got := _ask(2, do='warm'):
        return not got['sick']
    return _start()


def ready():
    """那头已经装好，问了马上有回音。"""
    return place() == 'windows' and bool((_ask(.5, do='state') or {}).get('ready'))


@operation
def hear(wav, names=(), live=False):
    """听一段 wav，返回文字，没有人声是空的；Windows 听不了返回 None，由 Mac 接着听这一句。live：边说边听的，不等它装。"""
    seconds = len(wav)/32000
    if seconds > LONG_S or place() != 'windows':
        return None
    until = time.monotonic()+(0 if live else WAIT_S)
    while True:
        left = max(0, until-time.monotonic())
        if got := _ask(left+keep.limit(seconds)+2, wav, do='hear', names=list(names), live=live, wait=left):
            return got['text']
        if not left or not _start():
            return None
        time.sleep(.1)
