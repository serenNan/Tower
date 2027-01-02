"""Windows 那边（WSL 的 Ubuntu 里）跑测试的一端。Mac 每次把本文件连同要测的代码一起送过去执行，那边不用装东西。

只用标准库。先以 root 建好目录、把 Windows 盘从自己眼前摘掉，再降成 nobody 跑测试。
标准输入一断（Mac 端退出、断网）就停掉所有测试并清场；分担开关关掉也一样。
整趟在自己的进程空间里跑：本程序一退，测试留下的后台进程不管藏在哪都一起没。
"""
import concurrent.futures
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HOME = Path('/var/tmp/tower')
BROWSER = Path('/var/tmp/tower-browser')  # 归 root，和上面分开放，测试换不掉它
POLICY = Path('/mnt/d/Tools/AI-Tools/remote_test')
NOBODY = 65534
WORKERS = 4  # 一次派测最多几路
SLOTS = 6  # 所有派测共用的位子，按面板的 CPU 上限减；另外每一趟自带一个，不受上限管，免得被别人的全量堵死
KEEP = 30  # 留多少个提交当增量基线
SLOW = 10  # 跑了这么多秒以上的才值得只退回没过的几条，快的整份退
SILENT = 20  # 分担窗口多少秒没心跳算关了
LEFTOVER = 86400

running, lock, stopping = set(), threading.Lock(), threading.Event()
own, seats = threading.Semaphore(1), [SLOTS]


def say(**row):
    with lock:
        sys.stdout.write(json.dumps({'tower': 1, **row}, ensure_ascii=False) + '\n')
        sys.stdout.flush()


def attend(child):
    """等 child 退出，顺手收走别的已结束的进程（测试的孤儿都归本进程空间的头一个进程管）。"""
    while True:
        pid, status = os.wait()
        if pid == child:
            os._exit(os.waitstatus_to_exitcode(status) & 255)


def settle():
    """建目录、另开进程空间、摘掉 Windows 盘、降权；返回仍能读到开关文件的目录句柄。"""
    HOME.mkdir(exist_ok=True)
    policy = os.open(POLICY, os.O_RDONLY)
    if os.getuid() == 0:
        os.chown(HOME, NOBODY, NOBODY)
        os.unshare(os.CLONE_NEWNS | os.CLONE_NEWPID)
        if child := os.fork():
            attend(child)
        subprocess.run(['mount', '--make-rprivate', '/'], check=True)
        subprocess.run(['mount', '-t', 'proc', 'proc', '/proc'], check=True)
        for drive in Path('/mnt').iterdir():
            if len(drive.name) == 1 and os.path.ismount(drive):
                subprocess.run(['umount', '-l', str(drive)], check=True)
        if child := os.fork():  # 自己当头一个进程只管收尸，活交给下一个
            attend(child)
        os.setgroups([])
        os.setgid(NOBODY)
        os.setuid(NOBODY)
    os.environ['HOME'] = str(HOME)  # 不然 git 去读 root 的配置，没权限就罢工
    os.chdir(HOME)
    for name in ('runs', 'slots'):
        (HOME / name).mkdir(exist_ok=True)
    for old in (HOME / 'runs').iterdir():
        try:
            if time.time() - old.stat().st_mtime > LEFTOVER:
                shutil.rmtree(old, ignore_errors=True)
        except FileNotFoundError:
            pass  # 别的会话刚好收走自己的
    return policy


def switch(folder):
    """(开着没有, 心跳序号)；正好撞上改写就再读一次。顺便按面板上的 CPU 上限定共用位子数。"""
    for _ in range(5):
        try:
            with os.fdopen(os.open('policy.json', os.O_RDONLY, dir_fd=folder), encoding='utf-8') as fh:
                value = json.load(fh)
            seats[0] = max(0, min(SLOTS, os.cpu_count() * int(value.get('cpu_percent', 80)) // 100 - 1))
            return value.get('enabled') is True, value.get('heartbeat_seq')
        except (OSError, ValueError, TypeError):
            time.sleep(.2)
    return False, None


def stop(why, off=False):
    """停掉所有测试；第一个原因算数。"""
    with lock:  # 和起测试用同一把锁：要么它看见已停，要么这里看见它
        if stopping.is_set():
            return
        stopping.set()
        for child in running:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    try:
        say(stopped=why, off=off)
    except OSError:
        pass  # Mac 端已经不在了


def watch_switch(folder):
    last, seen = None, time.monotonic()
    while not stopping.wait(2):
        enabled, beat = switch(folder)
        if beat != last:
            last, seen = beat, time.monotonic()
        if not enabled or time.monotonic() - seen > SILENT:
            return stop('分担开关已关' if not enabled else 'Windows 上的分担窗口没在跑', off=not enabled)


def watch_mac():
    while sys.stdin.buffer.read(1):
        pass
    stop('Mac 端已断开')


def git(*args, **kw):
    done = subprocess.run(['git', '--git-dir', str(HOME / 'repo.git'), *args], capture_output=True, **kw)
    if done.returncode:
        raise RuntimeError(f'git {args[0]} 失败: {done.stderr.decode("utf-8", "replace")[:300]}')
    return done.stdout.decode().strip()


def bases():
    if not (HOME / 'repo.git/HEAD').exists():
        subprocess.run(['git', 'init', '-q', '--bare', str(HOME / 'repo.git')], check=True)
    return git('for-each-ref', '--sort=-creatordate', '--format=%(objectname)', 'refs/base/').split()


def check_out(order, where):
    git('index-pack', '--stdin', '--fix-thin', input=sys.stdin.buffer.read(order['pack']))
    git('update-ref', f'refs/base/{order["head"]}', order['head'])
    for old in bases()[KEEP:]:
        git('update-ref', '-d', f'refs/base/{old}')
    git('worktree', 'prune')
    git('worktree', 'add', '-q', '--detach', str(where), order['commit'])


def slot():
    """领一个位子，返回怎么还；停了就返回 None。"""
    while not stopping.is_set():
        if own.acquire(blocking=False):
            return own.release
        for number in range(seats[0]):
            fd = os.open(HOME / 'slots' / str(number), os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return lambda: os.close(fd)
            except BlockingIOError:
                os.close(fd)
        time.sleep(.3)


def new_home(order, box):
    """每份测试一个空的家目录；那边备过和 Mac 同版本的测试浏览器（见 browser.sh）就接上，它归 root，测试写不脏。"""
    home, shared = Path(tempfile.mkdtemp(dir=box)), BROWSER / 'home'
    if order.get('browser') and (shared / f'Library/Caches/ms-playwright/chromium_headless_shell-{order["browser"]}').is_dir():
        for name in ('.npm/_npx', 'Library/Caches/ms-playwright', '.fonts'):
            (home / name).parent.mkdir(parents=True, exist_ok=True)
            (home / name).symlink_to(shared / name)
    return str(home)


def left(targets, code, out):
    """没算过的是哪几条：(红的, 跳过的)；和末尾的总数对不上就返回 None，整份复核。"""
    end = re.findall(r'^(OK|FAILED)(?: \((.*)\))?$', out, re.M)
    if not end or (code, end[-1][0]) not in ((0, 'OK'), (1, 'FAILED')):
        return None
    want = dict(one.split('=') for one in end[-1][1].split(', ') if '=' in one)
    red = re.findall(r'^(?:FAIL|ERROR): \S+ \(([\w.]+)\)', out, re.M)
    skipped, last = [], ''
    for line in out.splitlines():
        if named := re.match(r'\w+ \(([\w.]+)\)', line):
            last = named[1]
        if re.search(r'(?:^|\.\.\. (?:.* )?)skipped [\'"]', line):
            skipped.append(last)
    module = '.'.join(targets[0].split('.')[:2]) + '.'
    if (len(red) != int(want.get('failures', 0)) + int(want.get('errors', 0)) or len(skipped) != int(want.get('skipped', 0))
            or 'unexpected successes' in want or not all(one.startswith(module) for one in red + skipped)):
        return None
    return list(dict.fromkeys(red)), list(dict.fromkeys(skipped))


def once(order, src, box, targets, timeout):
    """跑一遍，返回 (退出码, 输出)；中途要停就返回 None。"""
    tmp = tempfile.mkdtemp(dir=box)
    env = {'PATH': f'{HOME}/node/bin:/usr/local/bin:/usr/bin:/bin', 'LANG': 'C.UTF-8', 'NO_COLOR': '1',
           'HOME': new_home(order, box), 'TMPDIR': tmp, 'TOWER_LOG_DIR': tmp + '/logs',
           'PYTHONDONTWRITEBYTECODE': '1', **order['env']}
    with tempfile.TemporaryFile('w+', encoding='utf-8', errors='replace') as sink:
        with lock:
            if stopping.is_set():
                return None
            child = subprocess.Popen(['nice', '-n', '15', sys.executable, *order['python'], '-m', 'unittest', '-v',
                                      *order['flags'], *targets], cwd=src, env=env, stdin=subprocess.DEVNULL,
                                     stdout=sink, stderr=subprocess.STDOUT, start_new_session=True)
            running.add(child)
        try:
            code = child.wait(timeout)
        except subprocess.TimeoutExpired:
            code = 124
        try:
            os.killpg(child.pid, signal.SIGKILL)  # 测试留下的后台进程一并收走
        except ProcessLookupError:
            pass
        child.wait()
        with lock:
            running.discard(child)
        sink.seek(0)
        return None if stopping.is_set() else (code, sink.read())


def only_these(order, src, box, targets, code, out, spent):
    """本机只复核哪几条就够；None 是整份。

    红的单独再跑一遍：单独跑也红，才说明和别的用例无关；单独跑变绿，多半是被前面的带坏的，
    只把它退回去会在本机变成假绿。剩下一种看不出来：某条在这边本来就跑不成，又恰好会被别的用例带坏；
    所以只有慢的才这么省，每晚 Mac 上的全量兜底（真浏览器的它也不跑）。
    """
    found = left(targets, code, out)
    if not found or spent < SLOW or {'-f', '--failfast'} & set(order['flags']):  # 见红就停的，后面没跑到的不在名单里
        return None
    red, skipped = found
    if red:
        again = once(order, src, box, red, max(1, order['timeout'] - spent))
        alone = again and left(targets, *again)
        if not alone or set(alone[0]) != set(red):
            return None
    return list(dict.fromkeys(red + skipped))


def run(order, src, box, targets):
    give_back = slot()
    if give_back is None:
        return
    began = time.monotonic()
    try:
        done = once(order, src, box, targets, order['timeout'])
        if done is None:
            return
        code, out = done
        back = only_these(order, src, box, targets, code, out, time.monotonic() - began)
    finally:
        give_back()
    if stopping.is_set():
        return
    ran = re.search(r'^Ran (\d+) test', out, re.M)
    skipped = re.findall(r'^(?:OK|FAILED) \(.*\bskipped=(\d+)', out, re.M)
    say(targets=targets, code=code, ran=int(ran[1]) if ran else 0, seconds=round(time.monotonic() - began, 1),
        skipped=int(skipped[-1]) if skipped else 0, left=back,
        skips=re.findall(r"\bskipped '(.*)'$", out, re.M) + re.findall(r'\bskipped "(.*)"$', out, re.M), out=out[-20000:])


def main():
    folder = settle()
    before = switch(folder)
    known = bases()
    for _ in range(30):  # 心跳一秒一跳，等到它动了才算窗口真在跑
        now = switch(folder)
        if now[1] != before[1]:
            break
        time.sleep(.1)
    say(ready=now[0] and now[1] != before[1], off=not now[0], bases=known)
    order = json.loads(sys.stdin.buffer.readline() or '{}')
    if not order:
        return
    box = Path(tempfile.mkdtemp(dir=HOME / 'runs'))
    try:
        check_out(order, box / 'src')
        for watcher in (lambda: watch_switch(folder), watch_mac):
            threading.Thread(target=watcher, daemon=True).start()
        with concurrent.futures.ThreadPoolExecutor(WORKERS) as crew:
            for done in [crew.submit(run, order, box / 'src', box, targets) for targets in order['jobs']]:
                done.result()
    finally:
        shutil.rmtree(box, ignore_errors=True)
        git('worktree', 'prune')
    if not stopping.is_set():
        git('-c', 'gc.autoDetach=false', 'gc', '--auto', '--quiet')  # 攒多了才真整理；转后台的话会随本程序一起被杀
        say(end=True)


if __name__ == '__main__':
    main()
    sys.stdout.flush()
    os._exit(0)  # 盯标准输入的线程还堵在读上，不等它
