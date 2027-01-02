"""电话桥只读探测、显式控制与来电等待。"""
import json
import os
import threading
import time
from http.client import HTTPException
from urllib.request import Request, urlopen

from tower_app import local_config
from . import ROOT, log, operation

_signal_lock = threading.Lock()
_generation = 0
_dialing = False
_hanging = 0


def _request(path, payload=None, timeout=2):
    base = os.getenv('TOWER_PHONE_BRIDGE_URL', 'http://127.0.0.1:7899').rstrip('/')
    step = ('GET ' if payload is None else 'POST ') + path
    try:
        data = None if payload is None else json.dumps(payload).encode()
        request = Request(base+path, data=data, headers={'Content-Type':'application/json'})
        with urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read(65536))
        if not isinstance(result, dict) or result.get('error') or result.get('ok') is False:
            raise ValueError()
        key = {'/mode':'wake', '/speak':'speak'}.get(path)
        if key and not isinstance(result.get(key), bool):
            raise ValueError()
        if path in ('/call', '/hangup') and result.get('ok') is not True:
            raise ValueError()
        if not path.startswith('/wait_incoming'):  # 常驻等待每 2 秒一次，成功不记
            log(step, 0)
        return {**result, 'ok':True}
    except (OSError, ValueError, HTTPException) as error:
        log(step+' '+type(error).__name__, -1)
        return {'ok':False, 'error':'拨号未确认，请勿重拨' if path == '/call' else '电话桥无响应或操作失败'}


@operation
def status():
    mode = _request('/mode')
    speech = _request('/speak')
    online = mode['ok'] or speech['ok']
    return dict(online=online, wake=mode.get('wake'), speak=speech.get('speak'),
                error=None if online else '电话桥离线')


def online():
    return _request('/mode')['ok']


def _signal():
    return ROOT/'.local'/'voice-connected'


def call(user_id=None):
    try:
        if user_id is None:  # 没配才用私聊号；配成空串 = 停用
            user_id = local_config.get('TOWER_VOICE_USER_ID', local_config.get('TELEGRAM_CHAT_ID'))
        user = int(user_id)
        if user <= 0:  # 负数是群号，打不了电话
            raise ValueError
    except (TypeError, ValueError):
        return {'ok':False, 'error':'请检查通话账号配置'}
    return _request('/call', {'user_id':user}, timeout=75)


def notify_connected():
    _signal().parent.mkdir(parents=True, exist_ok=True)
    _signal().touch()


def begin_call():
    with _signal_lock:
        return _generation


def dial(generation):
    global _dialing
    with _signal_lock:
        if generation != _generation:
            return {'ok':False, 'error':'已挂断取消'}
        if _dialing or _hanging > 0:
            return {'ok':False, 'error':'正在拨号或挂断清理中，请稍后再试'}
        _dialing = True
    try:
        result = call()
        cancelled = False
        with _signal_lock:
            if generation != _generation:
                cancelled = True
            elif result['ok']:
                notify_connected()
        if cancelled:
            _request('/hangup', {})
            return {'ok':False, 'error':'拨号已取消'}
        return result
    finally:
        with _signal_lock:
            _dialing = False


def hangup():
    global _generation, _hanging
    with _signal_lock:
        _generation += 1
        _signal().unlink(missing_ok=True)
        _hanging += 1
    try:
        return _request('/hangup', {})
    finally:
        with _signal_lock:
            _hanging -= 1


def set_mode(wake):
    return _request('/mode', {'wake':wake})


def set_speak(on):
    return _request('/speak', {'on':on})


def converse(text):
    """念一句并听用户说完；用户没开口时返回 timeout，由调用方接着听。"""
    return _request('/converse', {'text':text, 'timeout_s':60}, timeout=240)


def release():
    """连续出错时挂断当前通话；不作废正在发起的新拨号。对方已挂断时不用调，电话桥会自己清理。"""
    return _request('/hangup', {})


def _dialed():
    try:
        stamp = _signal().stat().st_mtime
        _signal().unlink()
        return time.time()-stamp < 90
    except FileNotFoundError:
        return False


def new_call():
    """上次询问之后是否又接通了一通新电话（外呼或来电）；查不清返回 None。"""
    if _dialed():
        return True
    result = _request('/wait_incoming?timeout=0.05')
    return bool(result.get('incoming')) if result['ok'] else None


@operation
def wait(alive=lambda: True):
    """等来电或外呼接通，约一分钟一轮；alive 变假时提前结束。"""
    for attempt in range(30):
        if not alive():
            break
        if _dialed():
            return {'connected':True}
        result = _request('/wait_incoming?timeout=2', timeout=5)
        if not result['ok'] or result.get('incoming'):
            return result
    return {'timeout':True}
