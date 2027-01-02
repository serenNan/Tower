"""父进程已退出、但启动它的会话还开着的进程：靠继承下来的窗格编号对回会话，免得当成没人要的。"""
import re
import subprocess
from pathlib import Path

from tower_plugins.machine import mirror_perf_apps as perf_apps

TIMEOUT = 15
# 装在这些地方的软件是用户自己的，会话只是帮忙打开；系统自带的不会是会话起的
_USER_APPS = ('/Applications/', '/Library/Input Methods/', str(Path.home() / 'Applications') + '/', str(Path.home() / 'Library/Input Methods') + '/')
_SYSTEM = ('/System/', '/usr/libexec/', '/usr/sbin/')
_LINE_RE = re.compile(r'^\s*(\d+)\s+(.*)$', re.M)
_PANE_RE = re.compile(r'\sHERDR_PANE_ID=(\S+)')


def _may_be_session(cmd):
    """浏览器先都算可能：自动化 Chrome 和日常 Chrome 是同一个程序，要看参数才分得开。"""
    if perf_apps.is_browser_root(cmd) or perf_apps.INTERPRETER_RE.search(cmd.split(' -', 1)[0]):
        return True
    return not cmd.startswith(_USER_APPS + _SYSTEM)


def _ps(pids, *flags):
    res = subprocess.run(['ps', *flags, '-ww', '-o', 'pid=,command=', '-p', ','.join(map(str, pids))],
                         capture_output=True, text=True, errors='replace', timeout=TIMEOUT)
    if res.returncode != 0 and res.stderr.strip():
        raise OSError(f'ps exit={res.returncode} {res.stderr.strip()[:80]}')
    return {int(pid): line for pid, line in _LINE_RE.findall(res.stdout)}


def _panes(pids):
    """{pid: 窗格编号}。ps -E 带出整份环境变量（里面可能有密钥），只取这一项，原文不记日志、不往外传，也不拿来判断别的。"""
    marks = {pid: _PANE_RE.findall(line) for pid, line in _ps(pids, '-E').items()}
    return {pid: found[-1] for pid, found in marks.items() if found}


def adopt(tree, commands, sessions):
    """tree：{pid: (父 pid, …)}；把这类进程的父改成对应会话，返回新的树。"""
    sessions = [pid for pid in sessions if pid in tree]
    orphans = [pid for pid, row in tree.items() if row[0] == 1 and pid not in sessions and _may_be_session(commands.get(pid, ''))]
    if not sessions or not orphans:
        return tree
    panes = _panes(sessions + orphans)
    owners = {panes[pid]: pid for pid in sessions if pid in panes}
    owned = [pid for pid in orphans if panes.get(pid) in owners]
    browsers = [pid for pid in owned if perf_apps.is_browser_root(commands[pid])]
    daily = {pid for pid, cmd in (_ps(browsers) if browsers else {}).items() if perf_apps.chrome_kind(cmd) == 'main'}
    return {**tree, **{pid: (owners[panes[pid]], *tree[pid][1:]) for pid in owned if pid not in daily}}
