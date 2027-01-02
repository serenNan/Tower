"""Windows 念字的常驻进程：守着一条 ssh 长连接，那头的进程同时装着几个练好的声音；断开它就退出，内存显存都还给 Windows。

重新装一次要一分钟，网页服务又常重启，所以单独一个进程守着：网页那边（voice_windows）每件事连一次本机套接字来问，问完就断。
连哪台、跑什么写在本机配置 TOWER_VOICE_WINDOWS（「主机 命令」），没配就当没有这几个声音。
和那头来回的格式：发一行 JSON（voice、text、pace、gain），收一行 JSON（ok、size），后面跟着 size 字节的 mp3；装好时先主动发一行 ready，带上每个声音是哪一版（marks）。"""
import contextvars
import fcntl
import hashlib
import json
import os
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from tower_app import local_config

from . import ROOT, _run, log, operation


def version():
    """它比网页服务活得久：代码或那头的命令换过了，旧的就让位。"""
    return hashlib.sha1(Path(__file__).read_bytes()+(local_config.get('TOWER_VOICE_WINDOWS') or '').encode()).hexdigest()[:12]


VERSION = version()
LOAD_S = 120                    # 装模型平时半分钟到一分钟，超过这么久当它起不来
SAY_S = 10                      # 短句平时两秒左右，最多等这么久；长的每十个字再多等一秒
IDLE_S = 5400                   # 这么久没人用就断开：重新装要半分钟以上，太勤了老是听到替声
SICK_S = 60                     # 起不来，这么久内不再试，免得每句都干等
STUCK_S = 60                    # 一句等不及先换别人念，那头念完了接着用；这么久还没念完才当它卡死
REST_S = SICK_S+10              # 没连着这么久就退出；比歇着的时间长，免得刚失败又从头来
_over = threading.Event()       # 该让位了
_lock = threading.Lock()        # 管下面两个
_line = None                    # 正在用的连接
_sick = float('-inf')
_saying = threading.Lock()      # 一条连接同一时刻只念一句


class _Line:
    def __init__(self, host, command):
        self.errors = tempfile.TemporaryFile()
        self.process = subprocess.Popen(
            ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=5', '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=3', host, command],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors, bufsize=0)
        self.ready, self.used, self.rest, self.gone = False, time.monotonic(), b'', threading.Event()
        self.owed = None                # 哪一刻起欠着一句没念完的

    def alive(self):
        return self.process.poll() is None

    def _more(self, until):
        left = until-time.monotonic()
        if left <= 0 or not select.select([self.process.stdout], [], [], left)[0]:
            raise TimeoutError
        data = os.read(self.process.stdout.fileno(), 1 << 16)
        if not data:
            try:
                self.process.wait(1)          # 等它自己退完，好记下退出码
            except subprocess.TimeoutExpired:
                pass
            raise EOFError
        self.rest += data

    def receive(self, seconds):
        """收一份结果：（说明, 声音）。"""
        until = time.monotonic()+seconds
        while True:
            head, mark, rest = self.rest.partition(b'\n')
            if mark:
                head = json.loads(head)
                size = head.get('size', 0)
                if len(rest) >= size:
                    self.rest = rest[size:]
                    return head, rest[:size]
            self._more(until)             # 收到一半超时也不丢，下回接着收

    def settled(self):
        """欠着的那句念完没有：念完了丢掉，那句早由别人念过了。"""
        if self.owed is None:
            return True
        try:
            head, _ = self.receive(.05)
        except TimeoutError:
            if time.monotonic()-self.owed > STUCK_S:
                raise
            return False
        log(f'windows 念字晚了 {time.monotonic()-self.owed:.1f}s 才念完'+('' if head.get('ok') else f' 没念成 {head.get("why")}'), 0)
        self.owed = None
        return True

    def close(self):
        self.gone.set()
        if self.alive():
            self.process.kill()
        self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()
        self.errors.seek(0)
        said = ' / '.join(self.errors.read(2000).decode(errors='replace').split('\n')[:3]).strip(' /')
        self.errors.close()
        return said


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
    log(f'windows 念字断开：{why}'+(f' {said}' if said else ''), '主动断开' if ended is None else ended)


def _watch(line):
    """等它装好；之后闲够了就断开。"""
    start = time.monotonic()
    try:
        head, _ = line.receive(LOAD_S)
        if not head.get('ready'):
            raise RuntimeError(head.get('why'))
    except (OSError, ValueError, EOFError, RuntimeError) as error:
        return _drop(line, f'{time.monotonic()-start:.1f}s 没装好 {type(error).__name__} {error}', sick=True)
    try:
        place('marks').write_text(json.dumps(head.get('marks', {})))      # 每个声音现在是哪一版：网页那边存着的旧句子靠它作废
    except OSError as error:
        log(f'windows 念字没记下是哪一版 {type(error).__name__}', -1)
    line.used, line.ready = time.monotonic(), True
    log(f'windows 念字装好 {time.monotonic()-start:.1f}s', 0)
    while line.alive():
        left = line.used+IDLE_S-time.monotonic()
        if left <= 0:
            with _saying:
                if time.monotonic()-line.used >= IDLE_S:
                    return _drop(line, '太久没用')
        line.gone.wait(max(.05, min(left, 5)))
    _drop(line, '那头没了')


def state():
    """ready 能马上念，loading 正在装，off 没连着。"""
    line = _line
    return 'off' if not line or not line.alive() else 'ready' if line.ready else 'loading'


def place(name):
    """它用的几样东西：sock 问话的地方，lock 只许跑一个，last 最近用的是哪个声音，marks 每个声音是哪一版，said 念过的短句。"""
    return Path(os.getenv('TOWER_LOG_DIR') or ROOT/'.local')/('voice-windows.'+name)


@operation
def warm(voice):
    """先把那头叫起来，不等它；头一个装的是这个声音，其余的它趁空装。返回这会儿能不能马上念。"""
    global _line
    host, _, command = (local_config.get('TOWER_VOICE_WINDOWS') or '').partition(' ')
    if not host or not command:
        return False
    if (line := _line) and not line.alive():
        _drop(line, '那头没了')
    with _lock:
        if _line:
            _line.used = time.monotonic()
            return _line.ready and _line.owed is None
        if time.monotonic()-_sick < SICK_S:
            return False
        try:
            _line = _Line(host, f'{command} {voice}')
        except OSError as error:
            log('windows 念字 '+type(error).__name__, -1)
            return False
        log(f'windows 念字连接 {host} {command} {voice}', 0)
        _line.watcher = threading.Thread(target=contextvars.copy_context().run, args=(_watch, _line), daemon=True)      # 日志用同一个运行号
        _line.watcher.start()
    return False


@operation
def say(voice, text, pace=0, loud=0):
    """念一句，返回 mp3；还没装好、出错、太久都返回 None，由调用方换别的声音。"""
    warm(voice)
    with _saying:
        line, start = _line, time.monotonic()
        if not line or not line.ready:
            return None
        try:
            if not line.settled():
                return None
            line.process.stdin.write(json.dumps(dict(voice=voice, text=text, pace=(110+pace)/100, gain=(100+loud)/100)).encode()+b'\n')
            head, data = line.receive(SAY_S+len(text)/10)
        except (OSError, ValueError, EOFError) as error:       # 断了的下次就重连，卡死的先歇一会儿；只是慢的留着，重新装要一分钟
            if isinstance(error, TimeoutError) and line.owed is None:
                line.owed = start
                log(f'windows 念字等不及了 {voice} {len(text)} 字 {time.monotonic()-start:.1f}s，这句换别人念', -1)
                return None
            _drop(line, f'{len(text)} 字念了 {time.monotonic()-start:.2f}s {type(error).__name__}', sick=isinstance(error, TimeoutError))
            return None
        line.used = time.monotonic()
        log(f'windows 念字 {voice} {len(text)} 字 {line.used-start:.2f}s'+('' if data else f' 没念成 {head.get("why")}'), 0 if data else -1)
        if data:
            try:
                place('last').write_text(voice)
            except OSError as error:
                log(f'windows 念字没记下刚用过 {type(error).__name__}', -1)
        return data or None


def _answer(link):
    """回网页那边问的一件事：一行说明，念的话后面跟着声音。"""
    with link:
        try:
            link.settimeout(5)
            with link.makefile('rb') as asked:
                ask = json.loads(asked.readline())
            _run.set(ask.get('run', ''))                 # 和网页那边用同一个运行号，日志串得起来
            data = b''
            if ask['version'] != VERSION and VERSION != version():       # 刚合了新代码、网页还没重启时，新的是我，照常回
                head = dict(old=True)
                _over.set()
            elif ask['do'] == 'say':
                data = say(ask['voice'], ask['text'], ask['pace'], ask['loud']) or b''
                head = dict(size=len(data))
            else:
                head = dict(ready=warm(ask['voice'])) if ask['do'] == 'warm' else dict(state=state())
            link.sendall(json.dumps(head).encode()+b'\n'+data)
        except (OSError, ValueError, KeyError) as error:       # 网页正好重启，没人听了
            log(f'windows 念字没回成 {type(error).__name__}', -1)


def _alone(held):
    """只许一个在跑；旧的正让位就等它几秒。"""
    end = time.monotonic()+5
    while True:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() > end:
                return False
            time.sleep(.1)


def main(voice):
    with place('lock').open('w') as held:
        if not _alone(held):
            return
        door_at = place('sock')
        door_at.unlink(missing_ok=True)
        with socket.socket(socket.AF_UNIX) as door:
            door.bind(str(door_at))
            door_at.chmod(0o600)
            door.listen(16)
            door.settimeout(.5)
            log('windows 念字常驻起来了', 0)
            warm(voice)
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
        log('windows 念字常驻退出', 0)


if __name__ == '__main__':
    main(sys.argv[1])
