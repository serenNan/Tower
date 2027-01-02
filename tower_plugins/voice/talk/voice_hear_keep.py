"""Windows 听写的常驻进程：守着一条 ssh 长连接，那头跑着 voice_hear_serve.py；断开它就退出，内存显存都还给 Windows。

网页服务常重启，连接跟着断就要重装，所以单独一个进程守着：网页那边（voice_hear）每件事连一次本机套接字来问，问完就断。
连哪台、跑什么写在本机配置 TOWER_VOICE_HEAR_WINDOWS（「主机 命令」）。
问的格式：一行 JSON（do、version、run、size），后面跟着 size 字节的 wav；回一行 JSON。录音和文字都不落盘。"""
import contextvars
import hashlib
import json
import os
import socket
import threading
import time
from pathlib import Path

from . import ROOT, _run, log, operation, voice_windows_keep as shared, windows_at

LOAD_S = 45                     # 装好平时七到十秒，超过这么久当它起不来
ANSWER_S = 6                    # 短句平时不到一秒，偶尔要五秒多；太早放弃又要重装
STUCK_S = 15                    # 等不及的那句让 Mac 听，那头接着用；这么久还没听完才当它卡死
IDLE_S = 1800                   # 这么久没人说话就断开，把显存还回去
SICK_S = 60                     # 连不上，这么久内不再试，免得句句干等
REST_S = SICK_S+10              # 没连着这么久就退出；比歇着的时间长，免得刚失败又从头来
_over = threading.Event()       # 该让位了
_lock = threading.Lock()        # 管下面两个
_line = None
_sick = float('-inf')
_hearing = threading.Lock()     # 一条连接同一时刻只听一段


def where():
    host, _, command = windows_at('TOWER_VOICE_HEAR_WINDOWS').partition(' ')
    return host, command


def spot(name):
    """它用的几样东西：sock 问话的地方，lock 只许跑一个，mac 用户选了在 Mac 上听。"""
    return Path(os.getenv('TOWER_LOG_DIR') or ROOT/'.local')/('voice-hear.'+name)


def place():
    """在哪听：windows（默认）或 mac；没配 Windows 就没得选，是 None。"""
    return None if not all(where()) else 'mac' if spot('mac').exists() else 'windows'


def version():
    """它比网页服务活得久：代码或那头的命令换过了，旧的就让位。"""
    return hashlib.sha1(Path(__file__).read_bytes()+Path(shared.__file__).read_bytes()+' '.join(where()).encode()).hexdigest()[:12]


VERSION = version()


def sick():
    return time.monotonic()-_sick < SICK_S


def _drop(line, why, sick=False):
    """断开并记下原因；sick：过一会儿再连。两边同时发现断了也只收拾一次。"""
    global _line, _sick
    with _lock:
        if _line is not line:
            return
        _line = None
        if sick:
            _sick = time.monotonic()
    ended = line.process.poll()
    said = line.close()
    log(f'windows 听写断开：{why}'+(f' {said}' if said else ''), '主动断开' if ended is None else ended)


def _settle(line, seconds):
    """等欠着的那句听完，丢掉：早由 Mac 听过了。没等到抛 TimeoutError。拿着 _hearing 才能调。"""
    if line.owed is None:
        return
    line.receive(seconds)
    log(f'windows 听写晚了 {time.monotonic()-line.owed:.1f}s 才听完', 0)
    line.owed = None


def _stuck(line):
    """欠着的那句太久了还没听完：当它卡死，断开歇一会儿。"""
    if line.owed is not None and time.monotonic()-line.owed > STUCK_S:
        _drop(line, f'{STUCK_S} 秒还没听完', sick=True)


def _check(line):
    """顺手看一眼欠着的听完没有；太久还没有就当它卡死。正听着别的就不管。"""
    if line.owed is None or not _hearing.acquire(blocking=False):
        return
    try:
        _settle(line, .02)
    except TimeoutError:
        _stuck(line)
    except (OSError, ValueError, EOFError) as error:
        _drop(line, f'等晚到的那句 {type(error).__name__}')
    finally:
        _hearing.release()


def _watch(line):
    """等它装好；之后闲够了就断开。"""
    start = time.monotonic()
    try:
        head, _ = line.receive(LOAD_S)
        if not head.get('ready'):
            raise RuntimeError(head.get('why'))
    except (OSError, ValueError, EOFError, RuntimeError) as error:
        return _drop(line, f'{time.monotonic()-start:.1f}s 没装好 {type(error).__name__} {error}', sick=True)
    line.used, line.ready = time.monotonic(), True
    log(f'windows 听写装好 {time.monotonic()-start:.1f}s', 0)
    while line.alive():
        _check(line)
        left = line.used+IDLE_S-time.monotonic()
        if left <= 0:
            with _hearing:
                if time.monotonic()-line.used >= IDLE_S:
                    return _drop(line, '太久没用')
        line.gone.wait(max(.05, min(left, 5)))
    _drop(line, '那头没了')


@operation
def warm():
    """先把那头叫起来，不等它。返回正用着的连接；不该用 Windows 时是 None。"""
    global _line
    if (line := _line) and not line.alive():
        _drop(line, '那头没了')
    with _lock:
        if place() != 'windows' or sick():      # 换回 Mac 了，或刚失败过
            return None
        if _line:
            _line.used = time.monotonic()
            return _line
        host, command = where()
        try:
            _line = shared._Line(host, command)
        except OSError as error:
            log('windows 听写 '+type(error).__name__, -1)
            return None
        log(f'windows 听写连接 {host} {command}', 0)
        threading.Thread(target=contextvars.copy_context().run, args=(_watch, _line), daemon=True).start()      # 日志用同一个运行号
        return _line


def ready():
    """那头已经装好，也没欠着哪句，问了马上有回音。"""
    line = _line
    if not line or not line.ready or not line.alive():
        return False
    _check(line)
    return line.owed is None and _line is line


def limit(seconds):
    """这么长的录音最多等多久。"""
    return ANSWER_S+seconds/15


@operation
def hear(wav, names=(), live=False, wait=0):
    """听一段 wav，返回文字，没有人声是空的；听不了返回 None。wait：还没装好最多等多久。live：边说边听的，听成了不记日志。"""
    line, start, seconds = warm(), time.monotonic(), len(wav)/32000
    if not line:
        return None
    while not line.ready and not line.gone.is_set() and time.monotonic()-start < wait:
        line.gone.wait(.05)
    if not line.ready:
        log(f'windows 听写还没装好，等了 {time.monotonic()-start:.1f}s，这句让 Mac 听', -1)
        return None
    with _hearing:
        if _line is not line:                                 # 排队的工夫断开了
            return None
        asked = time.monotonic()
        until = asked+limit(seconds)
        try:
            _settle(line, limit(seconds))
            if until-time.monotonic() < limit(seconds)/2:     # 剩的时间多半不够，再问又要欠一句
                raise TimeoutError
            line.process.stdin.write(json.dumps(dict(size=len(wav), names=list(names))).encode()+b'\n'+wav)
            sent = time.monotonic()
            try:
                head, _ = line.receive(until-sent)
            except TimeoutError:
                line.owed = sent
                raise
        except TimeoutError:                                  # 只是慢：连接留着，晚到的那句回头丢掉
            log(f'windows 听写等不及了 {seconds:.1f} 秒录音 {time.monotonic()-asked:.1f}s'+('' if live else '，这句让 Mac 听'), -1)
            _stuck(line)
            return None
        except (OSError, ValueError, EOFError) as error:      # 断了的下次就重连
            _drop(line, f'{seconds:.1f} 秒录音等了 {time.monotonic()-asked:.2f}s {type(error).__name__}')
            head = None
    if head is None:
        if live:
            warm()                                            # 马上重连，等他说完差不多就装好了
        return None
    line.used = time.monotonic()
    text = head.get('text') if head.get('ok') else None
    if not live or text is None:
        log(f'windows 听写 {seconds:.1f} 秒录音 {line.used-asked:.2f}s'+('' if text is not None else f' 没听成 {head.get("why")}'), 0 if text is not None else -1)
    return text


def _do(ask, wav):
    if ask['do'] == 'hear':
        return dict(text=hear(wav, ask['names'], ask['live'], ask['wait']))
    if ask['do'] == 'drop':
        with _lock:                                       # 正在连的等它连上再断，别漏掉
            line = _line
        if line:
            _drop(line, '换到 Mac 听')
    elif ask['do'] == 'warm':
        warm()
    return dict(sick=sick(), ready=ready())


def _answer(link):
    """回网页那边问的一件事。"""
    with link:
        try:
            link.settimeout(5)
            with link.makefile('rb') as asked:
                ask = json.loads(asked.readline())
                wav = asked.read(ask['size'])
            if len(wav) < ask['size']:
                raise EOFError
            _run.set(ask.get('run', ''))                 # 和网页那边用同一个运行号，日志串得起来
            if ask['version'] != VERSION and VERSION != version():       # 刚合了新代码、网页还没重启时，新的是我，照常回
                head = dict(old=True)
                _over.set()
            else:
                head = _do(ask, wav)
            link.sendall(json.dumps(head).encode()+b'\n')
        except (OSError, ValueError, KeyError, EOFError) as error:       # 网页正好重启，没人听了
            log(f'windows 听写没回成 {type(error).__name__}', -1)


def main():
    with spot('lock').open('w') as held:
        if not shared._alone(held):
            return
        door_at = spot('sock')
        door_at.unlink(missing_ok=True)
        with socket.socket(socket.AF_UNIX) as door:
            door.bind(str(door_at))
            door_at.chmod(0o600)
            door.listen(16)
            door.settimeout(.5)
            log('windows 听写常驻起来了', 0)
            warm()
            used = time.monotonic()
            while not _over.is_set() and time.monotonic()-used < REST_S:
                if _line:
                    used = time.monotonic()
                try:
                    link, _ = door.accept()
                except TimeoutError:
                    continue
                threading.Thread(target=_answer, args=(link,), daemon=True).start()
        door_at.unlink(missing_ok=True)
        if _line:
            _drop(_line, '换新的')
        log('windows 听写常驻退出', 0)


if __name__ == '__main__':
    main()
