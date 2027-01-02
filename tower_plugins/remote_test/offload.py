"""机器状态面板里的「Windows 分担」：看那台电脑开没开分担，点一下打开或关闭，定最多用它多少处理器。

点按钮就是用户的授权：请求要带看板令牌、打开和关闭都记进分担的审计日志；会话里仍要用户说「打开分担」。
状态要连一次 Windows（一两秒），所以放后台线程读，页面只拿上次的结果；只有面板开着才会读。
"""
import hashlib
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from tower_plugins.remote_test import offload_memory as memory
from tower_plugins.remote_test.remote_test import client, grants, policy
from tower_plugins.remote_test.remote_test.protocol import ProtocolError

FRESH = 12          # 秒：面板 15 秒问一次，每次都给它读新的
OLD = 60            # 秒：超过这么久没读过，不拿旧结果当现状
WINDOW_WAIT = 25    # 秒：等 Windows 上的分担程序起来
STUCK = '上一个测试还没退干净，现在接不了新的；一直这样就重启一下 Windows'
OFFLINE = '连不上 Windows，看看那台电脑开着没、有没有联网'
MISMATCH = 'Windows 上的分担程序版本对不上，要先更新它'
FAILED = (OSError, ValueError, subprocess.SubprocessError, ProtocolError)
# 分担程序必须开在用户自己的桌面里，远程直接启动看不见也不算数，所以借一个用完就删的计划任务；
# 直接起 pythonw，不经批处理，免得桌面上留一个黑框
OPEN_WINDOW = r'''
$ErrorActionPreference = 'Stop'
$u = (Get-CimInstance Win32_ComputerSystem).UserName
if (-not $u) { 'NO_USER'; exit 0 }
$a = New-ScheduledTaskAction -Execute 'C:\Python312\pythonw.exe' -Argument '-I -P -X utf8 "D:\Tools\AI-Tools\remote_test\launch.py" gui --minimized'
$p = New-ScheduledTaskPrincipal -UserId $u -LogonType Interactive
$s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'TowerOpenShareGui' -Action $a -Principal $p -Settings $s -Force | Out-Null
try { Start-ScheduledTask -TaskName 'TowerOpenShareGui'; Start-Sleep 3 }
finally { Unregister-ScheduledTask -TaskName 'TowerOpenShareGui' -Confirm:$false }
'STARTED'
'''
# 调用那边现成的写入口，它自己加锁、只改这一项；-B 不能少，多出缓存文件会让分担程序自检不过
SET_LIMIT = r'''
$code = @'
import json, sys
root = r'D:\Tools\AI-Tools\remote_test'
version = json.load(open(root + r'\active-version.json', encoding='utf-8'))['version']
sys.path.insert(0, root + '\\versions\\' + version)
from remote_test import policy
print('LIMIT', policy.update(cpu_percent=%d)['cpu_percent'])
'@
& 'C:\Python312\python.exe' -I -P -B -X utf8 -c $code
'''
_lock = threading.Lock()     # 护住下面三个
_acting = threading.Lock()   # 一次只办一个开关
_seen, _reading, _turn = {'state': 'loading'}, False, 0


def _brief(value):
    """只留页面用得上的几项。"""
    if not value.get('gui_alive'):
        return {'state': 'closed'}
    if value.get('descendants_unconfirmed'):
        return {'state': 'stuck', 'enabled': bool(value.get('enabled'))}
    active = value.get('active') or {}
    return {'state': 'on' if value.get('enabled') else 'off', 'percent': value.get('cpu_percent'),
            'test': str(active.get('test') or '').split('::')[0].rsplit('/', 1)[-1][:60], 'cpu': active.get('cpu_actual')}


def _broken(exc):
    """读不到状态时分清是连不上，还是连上了但两边版本对不上。"""
    return 'mismatch' if isinstance(exc, ProtocolError) else 'offline'


def _keep(brief, turn=None):
    """turn 是后台读开始时的轮次；期间点过开关，旧结果就不要了。"""
    global _seen, _turn
    with _lock:
        if turn is None:
            _turn += 1
        elif turn != _turn:
            return
        _seen = {**brief, 'at': time.time()}


def _read(turn):
    global _reading
    try:
        _keep(_brief(client.status()), turn)
    except FAILED as exc:
        _keep({'state': _broken(exc)}, turn)
    finally:
        with _lock:
            _reading = False


def view(now=None):
    """给页面的状态；旧了就在后台重读，不让页面等。"""
    global _reading
    now = time.time() if now is None else now
    with _lock:
        age, turn = now - _seen.get('at', 0), _turn
        shown = {'state': 'loading'} if age > OLD else dict(_seen)
        start = not _reading and age >= FRESH
        _reading = _reading or start
    if start:
        threading.Thread(target=_read, args=(turn,), daemon=True, name='mirror-perf-offload').start()
    if shown['state'] == 'offline':  # 连不上就别再去读，免得每次都挂着一个连接等超时
        return shown
    return {**shown, **memory.latest(now)}  # 内存另开一路读，两边同时跑，谁先好谁先出


def _open_window(run_id, log):
    """返回 None 表示分担程序起来了，否则是给用户看的原因。"""
    helper = Path.home() / 'Projects/mywin/scripts/winps'
    done = subprocess.run([str(helper)], input=OPEN_WINDOW, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
    said = done.stdout.strip()
    log(run_id, f'OFFLOAD open_window exit={done.returncode} said={said[-120:]!r} stderr={done.stderr.strip()[:120]}')
    if 'NO_USER' in said:
        return 'Windows 还没登录桌面，先去登录一下'
    if 'STARTED' not in said:
        return 'Windows 上的分担程序没启动起来'
    end = time.time() + WINDOW_WAIT
    while time.time() < end:
        try:
            if client.status().get('gui_alive'):
                return None
        except FAILED as exc:  # 启动那一下机器忙，偶尔查不到不算失败
            log(run_id, f'OFFLOAD waiting: {str(exc)[:120]}')
        time.sleep(1)
    return 'Windows 上的分担程序没反应，去那边把它关掉再点一次'


def _status(run_id, log):
    """返回 (状态, 读不到时给用户看的原因)。"""
    try:
        return client.status(), ''
    except FAILED as exc:
        state = _broken(exc)
        log(run_id, f'OFFLOAD status failed: {state} {str(exc)[:200]}')
        _keep({'state': state})
        return None, MISMATCH if state == 'mismatch' else OFFLINE


def _enable(run_id, log):
    clicked = time.time()
    value, wrong = _status(run_id, log)
    if value is None:
        return 409, {'ok': False, 'error': wrong}
    if value.get('gui_alive') and value.get('descendants_unconfirmed'):
        _keep(_brief(value))
        return 409, {'ok': False, 'error': STUCK}
    if not value.get('gui_alive') and (wrong := _open_window(run_id, log)):
        return 409, {'ok': False, 'error': wrong}
    if not value.get('enabled'):
        sha = hashlib.sha256(f'board:{run_id}:{clicked}'.encode()).hexdigest()
        try:
            client.remote_enable('board', time.time() - clicked, sha)
        except ProtocolError as exc:
            grants.audit('enable_denied', code=exc.code, host='board', run=run_id)
            log(run_id, f'OFFLOAD enable refused code={exc.code}')
            why = {'manual_off_wins': '刚刚才关掉，等几秒再点'}.get(exc.code, str(exc))
            return 409, {'ok': False, 'error': why}
        except FAILED as exc:  # 超时不等于没打开，往下核对
            log(run_id, f'OFFLOAD enable unsure: {str(exc)[:200]}')
    after, wrong = _status(run_id, log)
    grants.audit('enable', host='board', run=run_id, enabled=after.get('enabled') if after else None)
    if after is None:
        return 409, {'ok': False, 'error': f'没法确认开没开：{wrong}'}
    _keep(_brief(after))
    if not after.get('enabled'):
        return 500, {'ok': False, 'error': '点了打开，但核对时还没开着，再试一次'}
    if after.get('descendants_unconfirmed'):
        return 409, {'ok': False, 'error': STUCK}
    return 200, {'ok': True, 'message': '已打开，重测试可以派到 Windows 了'}


def _disable(run_id, log):
    """关掉就停止正在跑的测试；停止要等收尾，连接可能先超时，所以一律以事后核对为准。"""
    try:
        stopped = client.stop('Tower 看板关闭').get('stopped')
    except FAILED as exc:
        stopped = None
        log(run_id, f'OFFLOAD stop unsure: {str(exc)[:200]}')
    after, wrong = _status(run_id, log)
    if after is None:
        return 409, {'ok': False, 'error': f'没法确认关没关掉：{wrong}'}
    _keep(_brief(after))
    grants.audit('disable', host='board', run=run_id, enabled=after.get('enabled'))
    if after.get('enabled'):
        return 500, {'ok': False, 'error': '没关掉，再试一次'}
    if stopped or not after.get('active'):
        return 200, {'ok': True, 'message': '已关闭，测试都在 Mac 上跑'}
    return 200, {'ok': True, 'message': '已关闭，正在跑的那个还在收尾'}


def _limit(run_id, percent, log):
    helper, sure = Path.home() / 'Projects/mywin/scripts/winps', True
    try:
        done = subprocess.run([str(helper)], input=SET_LIMIT % percent, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=15)
        log(run_id, f'OFFLOAD set_limit exit={done.returncode} said={done.stdout.strip()[-200:]!r} stderr={done.stderr.strip()[:120]}')
    except FAILED as exc:  # 超时不等于没改成，往下核对
        sure = False
        log(run_id, f'OFFLOAD set_limit unsure: {str(exc)[:200]}')
    after, wrong = _status(run_id, log)
    grants.audit('limit', host='board', run=run_id, want=percent, cpu_percent=after.get('cpu_percent') if after else None)
    if after is None:
        return 409, {'ok': False, 'error': f'没法确认改没改成：{wrong}'}
    _keep(_brief(after))
    if after.get('cpu_percent') != percent and not sure:
        return 409, {'ok': False, 'error': '那边回得慢，还没确认改成，过几秒看看'}
    if after.get('cpu_percent') != percent:
        return 500, {'ok': False, 'error': f"没改成，现在还是 {after.get('cpu_percent')}%，再试一次"}
    return 200, {'ok': True, 'message': f'已改成最多用 {percent}% 处理器'}


def limit(run_id, percent, log):
    if type(percent) is not int or percent not in policy.CPU_PRESETS:
        return 400, {'ok': False, 'error': '没有这一档'}
    return _once(run_id, f'limit={percent}', log, lambda: _limit(run_id, percent, log))


def switch(run_id, on, log):
    return _once(run_id, 'on' if on else 'off', log, lambda: (_enable if on else _disable)(run_id, log))


def _once(run_id, what, log, work):
    if not _acting.acquire(blocking=False):
        return 409, {'ok': False, 'error': '上一次操作还没办完，稍等'}
    try:
        code, payload = work()
        log(run_id, f"OFFLOAD {what} code={code} {json.dumps(payload, ensure_ascii=False)}")
        return code, payload
    except FAILED as exc:
        log(run_id, f'OFFLOAD error: {str(exc)[:200]}')
        _keep({'state': 'offline'})
        return 500, {'ok': False, 'error': '和 Windows 的连接中断了，刷新后看看现在的状态'}
    finally:
        _acting.release()
