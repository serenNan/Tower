"""别的语音输入法正在用这台 Mac 的麦克风吗：网页据此先放开、等它用完再接着听。只问系统谁开着麦克风，不录音、不要权限。
认哪些：装在「Input Methods」里的、自己声明是输入法的，再加 TOWER_VOICE_RIVALS 里写的软件名（逗号隔开）；开会、录屏这些不算。"""
import ctypes
import os
import plistlib
import struct
import sys
import threading
import time
from pathlib import Path

from . import log

LOOK_S, LIST_S = .25, 2       # 多久看一次谁开着；多久重列一次有哪些软件
KNOWN = 'Typeless,superwhisper,Wispr Flow,VoiceInk,Handy,闪电说,Cora IME'
SYSTEM = 1
_lock = threading.Lock()
_libs, _apps, _listed, _seen, _name = None, {}, 0.0, 0.0, ''


class _Address(ctypes.Structure):
    _fields_ = [('selector', ctypes.c_uint32), ('scope', ctypes.c_uint32), ('element', ctypes.c_uint32)]


def _read(thing, what):
    """读 CoreAudio 的一项属性；读不到返回空。"""
    address, size = _Address(*(struct.unpack('>I', code)[0] for code in (what, b'glob')), 0), ctypes.c_uint32()
    if _libs[0].AudioObjectGetPropertyDataSize(thing, ctypes.byref(address), 0, None, ctypes.byref(size)) or not size.value:
        return b''
    data = ctypes.create_string_buffer(size.value)
    return data.raw[:size.value] if not _libs[0].AudioObjectGetPropertyData(thing, ctypes.byref(address), 0, None, ctypes.byref(size), data) else b''


def _number(data):
    return struct.unpack('I', data[:4])[0] if len(data) >= 4 else 0


def _path(pid):
    room = ctypes.create_string_buffer(4096)
    size = _libs[1].proc_pidpath(pid, room, 4096) if pid else 0
    return room.raw[:max(size, 0)].decode(errors='replace')


def rival(path):
    """这个程序是不是输入法：是就返回软件名，不是返回空。"""
    at = path.find('.app/')
    app = Path(path[:at+4]) if at > 0 else None
    if not app:
        return ''
    if app.parent.name == 'Input Methods' or app.stem.lower() in {name.strip().lower() for name in (os.getenv('TOWER_VOICE_RIVALS') or KNOWN).split(',')}:
        return app.stem
    try:
        return app.stem if 'InputMethodConnectionName' in plistlib.loads((app/'Contents/Info.plist').read_bytes()) else ''
    except Exception:      # 别人的软件，说明文件坏成什么样都有：读不懂就当不是输入法
        return ''


def _look():
    global _libs, _listed
    if sys.platform != 'darwin':
        return ''
    if not _libs:
        _libs = ctypes.CDLL('/System/Library/Frameworks/CoreAudio.framework/CoreAudio'), ctypes.CDLL('/usr/lib/libproc.dylib')
    if time.monotonic()-_listed > LIST_S:
        raw, _listed = _read(SYSTEM, b'prs#'), time.monotonic()
        now = struct.unpack(f'{len(raw)//4}I', raw)
        for gone in _apps.keys()-set(now):
            del _apps[gone]
        for one in now:
            if one not in _apps:
                _apps[one] = rival(_path(_number(_read(one, b'ppid'))))
    return next((name for one, name in _apps.items() if name and _number(_read(one, b'piri'))), '')


def using():
    """正开着麦克风的输入法叫什么；没有是空的。几个页面一起问也只看一次；看不成当没有。"""
    global _seen, _name
    with _lock:
        if time.monotonic()-_seen >= LOOK_S:
            was = _name
            try:
                _name = _look()
            except (OSError, AttributeError, struct.error) as error:
                _name = ''
                if was:
                    log('看谁在用麦克风失败 '+type(error).__name__, -1)
            _seen = time.monotonic()
            if _name != was:
                log(f'麦克风让给 {_name}' if _name else f'{was} 用完了麦克风', 0)
        return _name


def wait(was, most):
    """开没开和 was 不一样了马上返回，一直没变就等到 most 秒。"""
    end = time.monotonic()+most
    while bool(name := using()) == was and time.monotonic() < end:
        time.sleep(LOOK_S)
    return name
