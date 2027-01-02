"""个人会话跑 Tower 自己的测试，先送到 Windows 那台电脑上；工作会话、标了「急」的留在本机。

tower-test 收到命令后调 offload()：送得了就在那边跑，全过直接结束；没过的、跳过了用例的、那边断了没跑完的，
拿回本机按老办法排队复核——那边是 Linux，和 Mac 有差别，红的以本机为准；说得准是哪几条就只复核那几条。
分担开关没开、那边内存不够、连不上、命令看不懂，都原样回本机跑。TOWER_TEST_WHERE=mac 或 `tower-test --mac` 指定只在本机。

那边用 WSL 里的 Ubuntu，代码、临时文件都在 /var/tmp/tower，运行端是同目录的 agent.py（每次随命令送过去）。
跑网页脚本的测试要 node：/var/tmp/tower/node 放一份官方包；要真浏览器的先跑一次 browser.sh。没有就自动回本机。
"""
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections import namedtuple
from pathlib import Path

from tower_plugins.remote_test.remote_test import manifest_paths

from .door import CONNECT, SWITCH, NotNow, SwitchedOff, Unavailable, look

HOST = 'mywin'
START = 'wsl.exe -d Ubuntu --exec /usr/bin/python3 -c "import sys;f=sys.stdin.buffer;exec(f.read(int(f.readline())))"'
WAKE = 40  # 那边的 Linux 睡着时叫醒要一会儿
AWAY = 120  # 刚发现连不上，多久内不再去试
SEND = 120  # 送代码最多几秒
MAX_PACK = 60_000_000  # 差量再大就不送了，多半混进了大文件
SILENT = 60  # 除了测试本身的时限，再等多久没动静算断了
REPO = Path(__file__).resolve().parents[3]
PYTHON_FLAGS = {'-W': 1, '-X': 1, '-B': 0, '-u': 0}
TEST_FLAGS = {'-v', '--verbose', '-q', '--quiet', '-b', '--buffer', '-f', '--failfast'}
TARGET = re.compile(r'tests\.test_\w+(\.\w+)*')
HEAVY_SKIP = 'TOWER_TEST_SKIP_HEAVY'

Plan = namedtuple('Plan', 'jobs python flags env timeout again')  # again(没过的模块, {模块: 只差这几条}) -> 本机复核用的命令


def _modules(filters=()):
    found = sorted('tests.' + p.stem for p in Path('tests').glob('test_*.py'))
    return [m for m in found if not filters or any(f in m for f in filters)]


def _whole(argv, rest):
    """tests/run_all.py：展开成一份份模块。"""
    filters, timeout, i = [], 900, 1
    while i < len(rest):
        if rest[i] in ('-j', '--timeout') and rest[i + 1:i + 2] and rest[i + 1].isdigit():
            timeout = int(rest[i + 1]) if rest[i] == '--timeout' else timeout
            i += 2
        elif rest[i].startswith('-'):
            return None
        else:
            filters.append(rest[i])
            i += 1
    head = argv[:len(argv) - len(rest) + 1]
    return Plan([[m] for m in _modules(filters)], [], [], {HEAVY_SKIP: '1'}, timeout,
                lambda bad, only: [*head, '--timeout', str(timeout), *bad])


def plan(argv):
    """看懂的测试命令拆成一份份；看不懂的（pytest、脚本、带别的参数）返回 None，留在本机。"""
    if not argv or not Path(argv[0]).name.startswith('python'):
        return None
    i = 1
    while i < len(argv) and argv[i] in PYTHON_FLAGS:
        i += 1 + PYTHON_FLAGS[argv[i]]
    python, rest = argv[1:i], argv[i:]
    if rest[:1] == ['tests/run_all.py']:
        return _whole(argv, rest)
    if rest[:2] != ['-m', 'unittest']:
        return None
    if rest[2:] == ['discover', '-s', 'tests', '-t', '.']:
        flags, targets = [], _modules()
    else:
        flags = [a for a in rest[2:] if a in TEST_FLAGS]
        targets = [re.sub(r'\.py$', '', a).replace('/', '.') if a.endswith('.py') else a
                   for a in rest[2:] if a not in TEST_FLAGS]
    if not targets or not all(TARGET.fullmatch(t) for t in targets):
        return None
    jobs = {}
    for target in targets:
        jobs.setdefault('.'.join(target.split('.')[:2]), []).append(target)
    env = {HEAVY_SKIP: '1'} if os.environ.get(HEAVY_SKIP) == '1' else {}
    return Plan(list(jobs.values()), python, flags, env, 900,
                lambda bad, only: [*argv[:i], '-m', 'unittest', *flags, *(t for m in bad for t in only.get(m) or jobs[m])])


def _git(*args, **kw):
    return subprocess.run(['git', '--no-optional-locks', *args], check=True, capture_output=True, **kw).stdout


def _is_tower():
    """当前就在 Tower 仓库（或它的某个工作树）的根目录。"""
    try:
        here = _git('rev-parse', '--show-toplevel', '--path-format=absolute', '--git-common-dir', text=True).split('\n')
        return Path(here[0]).samefile('.') and here[1] == _git(
            '-C', str(REPO), 'rev-parse', '--path-format=absolute', '--git-common-dir', text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return False


def pack(known):
    """当前目录的样子（含没提交的改动、没被忽略的新文件）做成一个临时提交，只打包那边没有的部分。

    对象写在临时目录，不往仓库里留东西，也不碰真的暂存区。返回 (临时提交, 它的上一个提交, 包)。
    """
    head = _git('rev-parse', 'HEAD', text=True).strip()
    objects = _git('rev-parse', '--path-format=absolute', '--git-path', 'objects', text=True).strip()
    with tempfile.TemporaryDirectory(prefix='tower-win-') as tmp:
        env = {**os.environ, 'GIT_INDEX_FILE': tmp + '/index', 'GIT_OBJECT_DIRECTORY': tmp + '/objects',
               'GIT_ALTERNATE_OBJECT_DIRECTORIES': objects,
               **{f'GIT_{who}_{what}': 'tower' for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')}}
        os.mkdir(tmp + '/objects')
        _git('read-tree', 'HEAD', env=env)
        _git('add', '-A', env=env)
        for name in _git('diff-index', '--cached', '--name-only', '--diff-filter=A', '-z', 'HEAD', env=env).split(b'\0'):
            if name:  # 还没提交过的文件，名字像密钥就不外送，整单回本机
                manifest_paths.name(name.decode('utf-8', 'replace'))
        tree = _git('write-tree', env=env, text=True).strip()
        commit = _git('commit-tree', tree, '-p', head, '-m', 'tower-test', env=env, text=True).strip()
        have = [b for b in known if not subprocess.run(['git', 'cat-file', '-e', b + '^{commit}'],
                                                       capture_output=True).returncode]
        wanted = '\n'.join([commit, *('^' + b for b in have)]) + '\n'
        data = _git('pack-objects', '--revs', '--thin', '--stdout', '-q', input=wanted.encode(), env=env)
    if len(data) > MAX_PACK:
        raise ValueError(f'要传的代码有 {len(data) // 1_000_000} MB，太大')
    return commit, head, data


def _ssh(command):
    return ['ssh', '-T', '-o', 'BatchMode=yes', '-o', f'ConnectTimeout={CONNECT}', '-o', 'ServerAliveInterval=10',
            '-o', 'ServerAliveCountMax=3', HOST, command]


class Link:
    """和那边的一次连接：一行一条 JSON，别的输出（WSL 自己的提示）丢掉，留最后几行供报错。"""

    def __init__(self):
        self.noise = []
        self.rows = queue.Queue()
        self.child = subprocess.Popen(_ssh(START), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for raw in self.child.stdout:
            line = raw.replace(b'\0', b'').decode('utf-8', 'replace').strip()
            try:
                row = json.loads(line)
                if row['tower'] == 1:
                    self.rows.put(row)
                    continue
            except (ValueError, KeyError, TypeError):
                pass
            self.noise = [*self.noise, line][-5:]
        self.rows.put(None)

    def send(self, *parts):
        late = threading.Timer(SEND, self.child.kill)  # 那边不收时写会一直堵着，到点掐断
        late.start()
        try:
            for part in parts:
                self.child.stdin.write(part)
            self.child.stdin.flush()
        except OSError as exc:
            raise Unavailable('代码没送过去') from exc
        finally:
            late.cancel()

    def next(self, wait):
        try:
            row = self.rows.get(timeout=wait)
        except queue.Empty as exc:
            raise Unavailable(f'{wait} 秒没动静') from exc
        if row is None:
            raise Unavailable('连接断了：' + ' / '.join(filter(None, self.noise))[-300:])
        return row

    def close(self):
        """先挂断，给那边几秒清场；不走再杀。"""
        try:
            self.child.stdin.close()
        except OSError:
            pass
        try:
            self.child.wait(5)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait()


def _browser():
    """本机测试用的无头浏览器是哪一版；那边没有同版的就不接，网页测试照旧跳过、回本机。"""
    found = Path.home().glob('Library/Caches/ms-playwright/chromium_headless_shell-*')
    return max((int(p.name.rsplit('-', 1)[1]) for p in found if p.name.rsplit('-', 1)[1].isdigit()), default=0)


def _remote(todo, each):
    """送过去跑，每跑完一份调一次 each(row)。中途断了抛 Unavailable，已跑完的照样算数。"""
    look(_ssh(SWITCH), len(todo.jobs))  # 先花一眼看开关和内存，不该送就不去叫醒那边的 Linux
    link = Link()
    try:
        agent = (Path(__file__).parent / 'agent.py').read_bytes()
        link.send(b'%d\n' % len(agent), agent)
        hello = link.next(WAKE)
        if not hello.get('ready'):
            raise SwitchedOff('分担开关已关') if hello.get('off') else Unavailable('Windows 上的分担窗口没在跑')
        commit, head, data = pack(hello['bases'])
        order = dict(commit=commit, head=head, pack=len(data), jobs=todo.jobs, python=todo.python,
                     flags=[f for f in todo.flags if f not in ('-v', '--verbose', '-q', '--quiet')],
                     env=todo.env, timeout=todo.timeout, browser=_browser())
        link.send(json.dumps(order).encode() + b'\n', data)
        while not (row := link.next(todo.timeout + SILENT)).get('end'):
            if 'stopped' in row:
                raise (SwitchedOff if row.get('off') else Unavailable)(row['stopped'])
            each(row)
    finally:
        link.close()


def _clean(row):
    """那边真的全过了。只在 Mac 上才跑的用例在那边会被跳过，不能当过；约定好不跑的真浏览器除外。"""
    return (row['code'] == 0 and row['ran'] > 0 and row['skipped'] == len(row['skips'])
            and all(HEAVY_SKIP in why for why in row['skips']))


def _away():
    return Path(os.environ.get('TOWER_WIN_AWAY') or Path.home() / 'Library/Caches/tower-test/windows-away')


def _recently_away(now=None):
    try:
        return (now or time.time()) - _away().stat().st_mtime < AWAY
    except OSError:
        return False


def _summary(todo, passed, bad, seconds, trouble):
    cases = sum(r['ran'] for r in passed.values())
    text = f'Windows 上过了 {len(passed)} 份 {cases} 条，用时 {seconds:.0f} 秒'
    if trouble:
        text += f'；中途停了（{trouble}）'
    return text + (f'；还有 {len(bad)} 份在本机复核：{" ".join(bad[:12])}{" 等" if len(bad) > 12 else ""}' if bad else '')


def offload(argv, *, hub, urgent, log=lambda line: None, say=lambda text: print(text, file=sys.stderr, flush=True)):
    """返回 (剩下要在本机跑的命令, 额外环境变量)；命令为 None 表示那边全过了。"""
    if (sys.platform != 'darwin' or hub != 'personal' or urgent or os.environ.get('TOWER_TEST_WHERE') == 'mac'
            or not (todo := plan(argv)) or not todo.jobs or _recently_away() or not _is_tower()):
        return argv, {}
    start, passed, only, trouble = time.monotonic(), {}, {}, None
    names = {'.'.join(job[0].split('.')[:2]): job for job in todo.jobs}

    def each(row):
        name = '.'.join(row['targets'][0].split('.')[:2])
        if _clean(row):
            passed[name] = row
        else:
            only[name] = row.get('left')
        if len(todo.jobs) <= 3 or '-v' in todo.flags:
            say(row['out'].rstrip())

    say(f'个人会话的测试先送 Windows 跑（{len(todo.jobs)} 份）')
    try:
        _remote(todo, each)
    except Exception as exc:  # 那边出什么岔子都不能耽误测试：记下原因，回本机
        trouble = str(exc) if isinstance(exc, Unavailable) else f'{type(exc).__name__}: {exc}'
        if isinstance(exc, Unavailable) and not isinstance(exc, NotNow) and not passed:
            _away().parent.mkdir(parents=True, exist_ok=True)
            _away().touch()
    bad = [name for name in names if name not in passed]
    seconds = time.monotonic() - start
    log(f'windows jobs={len(todo.jobs)} passed={len(passed)} back={len(bad)} ran={seconds:.0f}s'
        + (f' trouble={trouble[:300]}' if trouble else '') + (f' back_names={",".join(bad[:20])}' if bad else ''))
    if trouble and not passed:
        say(f'Windows 这次用不了（{trouble}），改在本机跑')
        return argv, {}
    say(_summary(todo, passed, bad, seconds, trouble))
    return (todo.again(bad, only), todo.env) if bad else (None, {})
