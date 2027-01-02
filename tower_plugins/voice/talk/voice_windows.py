"""Windows 念的几个声音，网页这边：叫起来、问好了没有、念一句。连接由单独的常驻进程守着（voice_windows_keep），网页重启不断。"""
import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time

from . import ROOT, _run, log, operation, windows_at
from . import voice_windows_keep as keep
from .cast import by

VOICES = by('windows')
START_S = 5                     # 常驻的刚叫起来，这么久内还问不到也算正在装，不重复叫
SHORT, KEPT = 60, 300            # 念过的话，这么多字以内的存着，最多存这么多句（每句十几 KB）；三成的回答以前一字不差念过
_lock = threading.Lock()
_started = float('-inf')
_fresh = True                   # 服务刚起来，还没看过重启前是不是正用着


def _ask(seconds, **what):
    """问常驻的那个一件事：（说明, 声音）；没在跑、是旧的、没回应都是 None。"""
    if not keep.place('sock').exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX) as link:
            link.settimeout(seconds)
            link.connect(str(keep.place('sock')))
            link.sendall(json.dumps(dict(what, version=keep.VERSION, run=_run.get())).encode()+b'\n')
            with link.makefile('rb') as answer:
                head = json.loads(answer.readline())
                data = answer.read(head.get('size', 0))
        return None if head.get('old') or len(data) < head.get('size', 0) else (head, data)
    except (FileNotFoundError, ConnectionRefusedError):      # 刚退出，或者被强行结束、只剩个空壳
        return None
    except (OSError, ValueError) as error:
        log(f'windows 念字问不到常驻的 {what["do"]} {type(error).__name__}', -1)
        return None


def _start(voice):
    """叫起常驻的；自成一组，网页服务重启不会带走它。"""
    global _started
    with _lock:
        if time.monotonic()-_started < START_S:
            return
        _started = time.monotonic()
    log('windows 念字叫起常驻的 '+voice, 0)
    try:
        with (keep.place('lock').parent/'voice-assistant.log').open('a') as errors:
            process = subprocess.Popen([sys.executable, '-m', keep.__name__, voice], cwd=ROOT, stdin=subprocess.DEVNULL, stdout=errors, stderr=errors, start_new_session=True)
    except OSError as error:
        return log(f'windows 念字叫不起常驻的 {type(error).__name__}', -1)
    threading.Thread(target=lambda: (code := process.wait()) and log('windows 念字常驻的没了', code), daemon=True).start()


def state():
    """ready 能马上念，loading 正在装，off 没连着。"""
    got = _ask(.5, do='state')
    now = got[0]['state'] if got else 'off'
    return 'loading' if now == 'off' and time.monotonic()-_started < START_S else now


def resume():
    """电脑重启这类连常驻的也没了：一个半小时内用过的，头一次有人来看状态就接着装，不等他开口。"""
    global _fresh
    if not _fresh:
        return
    _fresh = False
    try:
        voice, age = keep.place('last').read_text(), time.time()-keep.place('last').stat().st_mtime
    except OSError:
        return
    if voice in VOICES and age < keep.IDLE_S:
        warm(voice)


@operation
def warm(voice):
    """先把那头叫起来，不等它；头一个装的是这个声音，其余的它趁空装。返回这会儿能不能马上念。"""
    if not windows_at('TOWER_VOICE_WINDOWS').partition(' ')[2]:
        return False
    if got := _ask(2, do='warm', voice=voice):
        return got[0]['ready']
    _start(voice)
    return False


def _spot(voice, text, pace, loud):
    """这句存在哪；太长、那头没报过是哪一版、已经停用的不算。文件名看不出说了什么。"""
    try:
        mark = json.loads(keep.place('marks').read_text()).get(voice)
    except (OSError, ValueError):
        return None
    if mark and len(text) <= SHORT and windows_at('TOWER_VOICE_WINDOWS'):
        return keep.place('said')/(hashlib.sha1(json.dumps([voice, mark, text, pace, loud]).encode()).hexdigest()+'.mp3')


def _store(spot, data):
    try:
        spot.parent.mkdir(exist_ok=True)
        part = spot.with_suffix(f'.{threading.get_ident()}')
        part.write_bytes(data)
        part.replace(spot)
        for old in sorted(spot.parent.iterdir(), key=os.path.getmtime)[:-KEPT]:
            old.unlink(missing_ok=True)
    except OSError as error:
        log(f'windows 念字没存下 {type(error).__name__}', -1)


@operation
def say(voice, text, pace=0, loud=0):
    """念一句，返回 mp3；还没装好、出错、太久都返回 None，由调用方换别的声音。"""
    spot = _spot(voice, text, pace, loud)
    try:
        data = spot and spot.read_bytes()
    except OSError:                  # 还没念过，或者刚好被清掉
        data = None
    if data:
        spot.touch()                 # 常用的留着，先清很久没念的
        log(f'windows 念字 {voice} {len(text)} 字 用存着的', 0)
        warm(voice)
        return data
    got = _ask(2*(keep.SAY_S+len(text)/10)+5, do='say', voice=voice, text=text, pace=pace, loud=loud)      # 前面可能还排着一句
    if not got:
        warm(voice)
    elif got[1] and spot:
        _store(spot, got[1])
    return got and got[1] or None
