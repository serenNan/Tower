"""重启系统的文件监视服务（fseventsd）：它归系统所有，要管理员权限才停得动。

第一次在电脑上弹系统密码框，装一条只放行「重启它」这一条命令的免密规则；以后直接执行，手机上也能点。
撤销授权：sudo rm /etc/sudoers.d/tower-fseventsd
"""
import json
import os
import pwd
import re
import subprocess
import threading

from tower_plugins.machine import mirror_perf_actions_smart as smart_actions
from tower_plugins.machine import mirror_perf_verify as verify
from tower_plugins.machine.mirror_perf_alerts import parse_top_mem

LABEL = '文件监视服务'
RULE_DIR, RULE_NAME = '/etc/sudoers.d', 'tower-fseventsd'
COMMAND = ('/usr/bin/killall', '-TERM', 'fseventsd')
DAEMON = '/System/Library/Frameworks/CoreServices.framework/Versions/A/Frameworks/FSEvents.framework/Versions/A/Support/fseventsd'
PROMPT = 'Tower 要重启「文件监视服务」。输一次密码，以后点按钮就能重启；只放行这一个操作。'
ASK_WAIT, STOP_WAIT = 60, 5  # 秒：等人输密码（外网通道 100 秒就断，要留出重启的时间）、等旧的退出
CANCELLED = '(-128)'         # 系统密码框点了取消
_asking = threading.Lock()


def authorized():
    """授权过没有；规则内容只有管理员能读，这里只看在不在，真能不能用由执行时说了算。"""
    return os.path.exists(os.path.join(RULE_DIR, RULE_NAME))


def rule(user):
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_-]*', user):
        raise ValueError('电脑用户名里有特殊字符，没法安全地写授权')
    return f"{user} ALL=(root) NOPASSWD: {' '.join(COMMAND)}"


def install_script(user, folder=RULE_DIR):
    """以管理员身份跑的脚本：先写带点的临时文件（系统不认带点的），语法核对过再改名生效，写坏了不影响 sudo。"""
    return (f"set -e; umask 077; t=$(/usr/bin/mktemp {folder}/.{RULE_NAME}.XXXXXX); trap '/bin/rm -f \"$t\"' EXIT; "
            f"/usr/bin/printf '%s\\n' '{rule(user)}' > \"$t\"; /usr/sbin/visudo -cqf \"$t\"; "
            f'/bin/chmod 0440 "$t"; /bin/mv -f "$t" {folder}/{RULE_NAME}')


def _pids():
    """系统的那个文件监视服务；别人起的同名程序不算。"""
    out = subprocess.run(['ps', '-axo', 'pid=,uid=,comm='], capture_output=True, text=True, timeout=verify.PS_TIMEOUT, check=True).stdout
    rows = (line.split(None, 2) for line in out.splitlines())
    return [int(row[0]) for row in rows if len(row) == 3 and row[1] == '0' and row[2].strip() == DAEMON]


def _memory(pids):
    """系统进程的占用普通权限读不到，只能问 top。"""
    out = subprocess.run(['top', '-l', '1', '-stats', 'pid,mem'], capture_output=True, text=True, timeout=verify.PS_TIMEOUT, check=True).stdout
    sizes = parse_top_mem(out)
    return sum(sizes.get(pid, 0) for pid in pids)


def _kill():
    return subprocess.run(['/usr/bin/sudo', '-n', *COMMAND], capture_output=True, text=True, timeout=10)


def _ask_script():
    return (f'do shell script {json.dumps(install_script(pwd.getpwuid(os.getuid()).pw_name))} '
            f'with prompt {json.dumps(PROMPT, ensure_ascii=False)} with administrator privileges')


def _ask(run_id, log_fn):
    """弹系统密码框装授权；成功返回空串，否则返回给人看的原因。"""
    script = _ask_script()
    try:
        res = subprocess.run(['/usr/bin/osascript', '-e', script], capture_output=True, text=True, timeout=ASK_WAIT)
    except subprocess.TimeoutExpired:
        log_fn(run_id, f'FSEVENTS_AUTH failed=timeout wait={ASK_WAIT}')
        return '等太久没输密码，这次没重启；到电脑前再点一次'
    log_fn(run_id, f'FSEVENTS_AUTH rc={res.returncode} err={res.stderr.strip()[:120]}')
    if res.returncode == 0:
        return ''
    return '密码框点了取消，没重启' if CANCELLED in res.stderr else '没拿到授权，没重启；密码要用这台电脑管理员的'


def restart(run_id, log_fn):
    """停掉旧的，系统会自己拉起新的；旧的确认没了、新的确认有了才报重启好。"""
    if not _asking.acquire(blocking=False):
        return 409, {'ok': False, 'error': '已经在重启了；电脑上有密码框的话先输密码'}
    try:
        old = _pids()
        if not old:
            log_fn(run_id, 'FSEVENTS skip=not_running')
            return 200, {'ok': True, 'skipped': True, 'message': f'已跳过 {LABEL}：当前未运行'}
        before, res = _memory(old), _kill()
        if res.returncode != 0:
            log_fn(run_id, f'FSEVENTS sudo rc={res.returncode} err={res.stderr.strip()[:120]}')
            if refused := _ask(run_id, log_fn):
                return 409, {'ok': False, 'error': refused}
            old = _pids()  # 等密码的工夫系统可能自己换过一个
            res = _kill()
        if res.returncode != 0:
            log_fn(run_id, f'FSEVENTS failed=sudo rc={res.returncode} err={res.stderr.strip()[:120]}')
            return 500, {'ok': False, 'error': '授权没生效，没重启'}
        left = verify.wait_gone(old, STOP_WAIT) if old else {}
        if left:
            log_fn(run_id, f'FSEVENTS failed=still_running pids={old} left={left}')
            return 500, {'ok': False, 'error': f'{LABEL} 没退出，过会儿再看'}
        fresh = smart_actions.settled(lambda: [pid for pid in _pids() if pid not in old])
        if not fresh:
            log_fn(run_id, f'FSEVENTS failed=not_back pids={old}')
            return 500, {'ok': False, 'error': f'{LABEL} 已退出，但没看到重新打开；过一分钟还没有就重启电脑'}
        after = _memory(fresh)
        log_fn(run_id, f'FSEVENTS ok pids={old} new={fresh} before={verify.size(before)} after={verify.size(after)}')
        return 200, {'ok': True, 'message': smart_actions.restarted(LABEL, before, after)}
    finally:
        _asking.release()
