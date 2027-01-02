"""机器状态处理动作的核对：目标还是不是面板上那一个、有没有会话在用、真退了没有、前后占多少内存。"""
import os
import subprocess
import time
from pathlib import Path

from tower_plugins.machine import mirror_perf_apps as perf_apps
from tower_plugins.machine import mirror_perf_owner as perf_owner
from tower_plugins.machine import mirror_perf_procs as perf_procs
from tower_app.features.web.core.mirror_perf_rusage import read_footprints

M, G = 1024 ** 2, 1024 ** 3
START_SLACK = 10  # 秒：面板上的启动时刻按已运行时长推算，电脑忙时会差几秒
PS_TIMEOUT = 15  # 秒：负载高时列一次全部进程会超过 5 秒


def memory(pids):
    return sum(read_footprints(pids).values())


def size(n):
    return f'{n / G:.1f}G' if n >= G else f'{n / M:.0f}M'


def process_table():
    """此刻的进程表 {pid: (父 pid, 已运行秒数, 可执行文件)}；不用面板里最多一分钟前的缓存。"""
    out = subprocess.run(['ps', '-axo', 'pid=,ppid=,etime=,comm='], capture_output=True, text=True, timeout=PS_TIMEOUT, check=True).stdout
    table = {}
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) == 4:
            table[int(parts[0])] = (int(parts[1]), perf_apps.etime_seconds(parts[2]), parts[3])
    return table


def session_pids(table):
    """会话主进程及其全部子孙，含父进程已退出、但会话还开着的。"""
    procs = [{'pid': pid, 'name': Path(row[2]).name} for pid, row in table.items()]
    sessions = [proc['pid'] for proc in procs if proc['name'] in perf_procs.SESSION_NAMES]
    tree = perf_owner.adopt(table, {pid: row[2] for pid, row in table.items()}, sessions)
    return perf_procs.session_family(procs, {pid: (row[0], 0) for pid, row in tree.items()})[1]


def start_time(pid):
    """系统记的启动时刻（不是按已运行时长推算的，不会漂）；进程不在返回 None。"""
    res = subprocess.run(['ps', '-o', 'lstart=', '-p', str(pid)], capture_output=True, text=True, timeout=PS_TIMEOUT, env={'LC_ALL': 'C', 'PATH': '/bin:/usr/bin'})
    text = ' '.join(res.stdout.split())
    return time.mktime(time.strptime(text, '%a %b %d %H:%M:%S %Y')) if text else None


def identity_error(pid, started, allow_session=False):
    """发信号前核对：编号可能已被别的进程复用，或正归会话用。没问题返回空串。启动时刻放最后查，离发信号最近。"""
    if not allow_session and pid in session_pids(process_table()):
        return '会话正在用它'
    now = start_time(pid) if isinstance(started, (int, float)) and not isinstance(started, bool) else None
    return '' if now is not None and abs(now - started) <= START_SLACK else '目标已经变了，刷新后再看'


def family_memory(pids):
    """这些进程连同子孙此刻的内存合计。"""
    kids = perf_apps.children({pid: (row[0], 0) for pid, row in process_table().items()})
    return memory(sorted(set().union(*(perf_apps.family(kids, pid) for pid in pids))))


def _alive(pids):
    """{pid: 状态}；已退出、只等父进程回收的（Z）不算还在。"""
    res = subprocess.run(['ps', '-o', 'pid=,stat=', '-p', ','.join(map(str, pids))], capture_output=True, text=True, timeout=PS_TIMEOUT)
    if res.returncode != 0 and res.stderr.strip():
        raise OSError(f'ps exit={res.returncode} {res.stderr.strip()[:120]}')
    rows = (line.split() for line in res.stdout.splitlines() if line.strip())
    return {int(pid): stat for pid, stat in rows if not stat.startswith('Z')}


def wait_gone(pids, seconds):
    """等这些进程退出，最多 seconds 秒；返回还在的 {pid: 状态}，全退了就是空。"""
    deadline = time.monotonic() + seconds
    while (left := _alive(pids)) and time.monotonic() < deadline:
        time.sleep(0.25)
    return left


def send(pid, sig):
    """发信号；已经退了或没权限不抛错，结果由 wait_gone 说了算。"""
    try:
        os.kill(pid, sig)
    except (ProcessLookupError, PermissionError):
        pass
