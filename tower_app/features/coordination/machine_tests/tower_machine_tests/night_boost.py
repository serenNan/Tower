"""夜间空闲提速：显式申请 + 本地 03:00–07:00 + 连续空闲 ≥600 秒才临时提额。

只供本次运行使用私有 mode 文件；全局档位文件不写。原 MODE_FILE 环境值只临时覆盖，
收回或结束时还原。判定分两处：拿执行位前一次（窗口外不探测）、拿到位后复查一次；
运行中由父进程看门线程按普通额度单向写回，并把已起的子进程树降回低优先级。
"""
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

WINDOW = (3, 7)
IDLE_SECONDS = 600
MAX_UNTHROTTLED = 8
INTERVAL = 30.0
FLAG = 'TOWER_TEST_UNTHROTTLED'
IOREG = ('/usr/sbin/ioreg', '-r', '-c', 'IOHIDSystem', '-d', '1')
PS = ('ps', '-eo', 'pid=,ppid=')
IDLE_RE = re.compile(r'"HIDIdleTime"\s*=\s*(\d+)')
NICE = '15'
TIMEOUT = 5
_UNSET = object()

now = time.localtime


def in_window(stamp=None):
    return WINDOW[0] <= (now() if stamp is None else stamp).tm_hour < WINDOW[1]


def idle_seconds(raw):
    if raw is not None and not isinstance(raw, str):
        return None
    found = IDLE_RE.search(raw or '')
    if not found:
        return None
    try:
        return int(found.group(1)) / 1e9
    except ValueError:
        return None


def _read(argv):
    done = subprocess.run(list(argv), capture_output=True, text=True, timeout=TIMEOUT)
    if done.returncode != 0:
        raise OSError(f'{argv[0]} 退出码 {done.returncode}')
    return done.stdout


def probe(read=None):
    if not in_window():
        return None
    try:
        return idle_seconds((read or _read)(IOREG))
    except (OSError, subprocess.SubprocessError, ValueError):
        # 解码失败、非零退出、超时都算探测失败，按未满足处理。
        return None


def eligible(stamp=None, idle=_UNSET):
    if not in_window(stamp):
        return False
    value = probe() if idle is _UNSET else idle
    return value is not None and value >= IDLE_SECONDS


def requested(environ=None):
    return (os.environ if environ is None else environ).get(FLAG) == '1'


def write_limit(path, limit):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as fh:
        try:
            fh.write(str(limit))
            fh.flush()
            os.replace(fh.name, path)
        finally:
            Path(fh.name).unlink(missing_ok=True)


def root():
    return Path(os.environ.get('TOWER_TEST_BOOST_ROOT', Path(tempfile.gettempdir()) / 'tower-test-boost'))


def process_tree(pid, run=None):
    """返回 pid 及其全部后代的 pid 字符串；父进程已退出时只返回自身。"""
    try:
        raw = (run or _read)(PS)
    except (OSError, subprocess.SubprocessError, ValueError):
        return [str(pid)]
    children = {}
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) == 2:
            children.setdefault(parts[1], []).append(parts[0])
    seen, todo = [], [str(pid)]
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.append(current)
        todo.extend(children.get(current, []))
    return seen


def demote(pid, run=None, log=None):
    """把已起的子进程树降回低优先级；失败记录下来，不影响测试结论。"""
    say = log or (lambda _line: None)
    if not pid:
        return False
    try:
        pids = [str(p) for p in process_tree(pid, run)]
        (run or _read)(['renice', NICE, '-p', *pids])
        say(f'demoted pid tree of {pid}')
        return True
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        say(f'demote failed pid={pid}: {exc}')
        return False


class Boost:
    """一次运行的私有额度：先写 8；条件失效时写回普通档、降回优先级、记录原因。"""

    def __init__(self, ordinary, directory, interval, check, on_release=None, log=None):
        self.ordinary = ordinary
        self.directory = Path(directory)
        self.mode = self.directory / 'mode'
        self.interval = interval
        self.released = False
        self.closed = False
        self.reason = ''
        self._check = check
        self._on_release = on_release
        self._log = log or (lambda _line: None)
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._watch, daemon=True)

    def start(self):
        write_limit(self.mode, MAX_UNTHROTTLED)
        self._log(f'boost on root={self.directory} interval={self.interval}s')
        self._thread.start()
        return self

    def env(self):
        return {'TOWER_TEST_MODE_FILE': str(self.mode)}

    def check(self):
        with self._lock:
            if self.released or self.closed:
                return False
            ok = self._check()
        if ok:
            return True
        self.release('条件失效')
        return False

    def release(self, reason):
        with self._lock:
            # 已 stop 的运行不再写盘，免得探测返回后把删掉的目录重建出来。
            if self.released or self.closed:
                return
            self.released = True
            self.reason = reason
        try:
            write_limit(self.mode, self.ordinary)
        except OSError as exc:
            # 写不回去就删掉私有 mode，让额度回落到默认 2，绝不残留 8。
            self.mode.unlink(missing_ok=True)
            self._log(f'release write failed: {exc}; private mode removed')
        self._log(f'boost off reason={reason} limit={self.ordinary}')
        if self._on_release:
            self._on_release()

    def _watch(self):
        while not self._done.wait(self.interval):
            if not self.check():
                return

    def stop(self):
        with self._lock:
            self.closed = True
        self._done.set()
        if self._thread.is_alive():
            # 看门线程可能正卡在一次探测里，等它退出后再删目录。
            self._thread.join(timeout=TIMEOUT + 1)
        shutil.rmtree(self.directory, ignore_errors=True)


def start(ordinary, interval=None, check=None, on_release=None, log=None):
    """创建私有额度；首写失败就删目录并返回 None，调用方按普通额度跑。"""
    say = log or (lambda _line: None)
    directory = None
    try:
        parent = root()
        parent.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix=f'run-{os.getpid()}-', dir=parent))
    except OSError as exc:
        say(f'boost dir unavailable: {exc}')
        if directory is not None:
            shutil.rmtree(directory, ignore_errors=True)
        return None
    delay = INTERVAL if interval is None else interval
    try:
        return Boost(ordinary, directory, delay, check or (lambda: eligible()),
                     on_release=on_release, log=log).start()
    except OSError as exc:
        shutil.rmtree(directory, ignore_errors=True)
        say(f'boost start failed: {exc}')
        return None
