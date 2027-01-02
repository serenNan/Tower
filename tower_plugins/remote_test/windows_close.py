"""从面板关掉 Windows 上的一个软件：先请它正常退出，还有窗口开着就停手，用户点了「强制关闭」才硬关。

远程登录那一侧看不到用户桌面上的窗口，所以借一个用完就删的计划任务，到用户桌面里去发「关闭」。
认进程用「进程号:启动时刻」，两样都对得上才动；它的后台服务只停这一次，不改开机启动。
"""
import base64
import threading

from tower_plugins.remote_test import offload_apps as apps
from tower_plugins.remote_test import offload_memory as memory


def _size(n):
    return f'{n / (1 << 30):.1f}G' if n >= (1 << 30) else f'{round(n / (1 << 20))}M'

WAIT = 75  # 秒：那边忙的时候，等窗口三十秒、停服务十五秒、结束进程三秒，再留点余地
_acting = threading.Lock()  # 一次只关一个

# 看着窗口：10 = 过了 10 秒还有开着的；20 = 都没了，而且连着 6 秒没再冒出来（有的先藏起来，再弹「要保存吗」）
WATCH = r"""
def watch(windows, alive, now, sleep):
    start = now()
    quiet = start
    while True:
        if windows():
            quiet = None
            if now() - start >= 10:
                return 10
        elif not alive():
            return 20
        else:
            quiet = now() if quiet is None else quiet
            if now() - quiet >= 6:
                return 20
        sleep(0.3)
"""
# 在用户桌面里跑，参数是「进程号:启动时刻」：给这些进程的窗口发「关闭」再看着。另一个虚拟桌面上的也算开着；30 = 有进程不让看，没法核对
KNOCK = r"""
import ctypes, sys, time
from ctypes import wintypes as w
user, core = ctypes.WinDLL('user32'), ctypes.WinDLL('kernel32', use_last_error=True)
core.OpenProcess.restype = w.HANDLE
want = {int(a): int(b) // 10 for a, b in (one.split(':') for one in sys.argv[1:])}
barred = []  # 不让看的；窗口回调里退不出去，只能先记下
kind = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
def same(pid):
    if pid not in want:
        return False
    handle = core.OpenProcess(0x1000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 5:
            barred.append(pid)
        return False
    born, *rest = times = [w.FILETIME() for _ in range(4)]
    done = w.DWORD()
    core.GetProcessTimes(w.HANDLE(handle), *map(ctypes.byref, times))
    core.GetExitCodeProcess(w.HANDLE(handle), ctypes.byref(done))
    core.CloseHandle(w.HANDLE(handle))
    return done.value == 259 and (born.dwHighDateTime << 32 | born.dwLowDateTime) // 10 == want[pid]
def owner(h):
    pid = w.DWORD()
    user.GetWindowThreadProcessId(h, ctypes.byref(pid))
    return pid.value
def windows():
    found = []
    def inside(handle, mark):
        if same(owner(w.HWND(handle))):
            found.append(w.HWND(mark))
            return False
        return True
    def one(handle, _):
        h, box, name = w.HWND(handle), w.RECT(), ctypes.create_unicode_buffer(64)
        user.GetWindowRect(h, ctypes.byref(box))
        if not user.IsWindowVisible(h) or user.GetWindowLongW(h, -20) & 0x80 or box.right <= box.left or box.bottom <= box.top:
            return True
        user.GetClassNameW(h, name, 64)
        if same(owner(h)):
            found.append(h)
        elif name.value == 'ApplicationFrameWindow':  # 商店应用的外框是系统的，它自己在里面
            user.EnumChildWindows(h, kind(inside), w.LPARAM(handle))
        return True
    user.EnumWindows(kind(one), 0)
    return found
def sure(value):
    if barred:
        sys.exit(30)
    return value
sure([same(pid) for pid in want])  # 先都看一遍，有不让看的就一个窗口都不碰
for h in sure(windows()):
    user.PostMessageW(h, 16, 0, 0)
""" + WATCH + r"""
sys.exit(watch(lambda: sure(windows()), lambda: sure(any([same(pid) for pid in want])), time.time, time.sleep))
"""
CLOSE = r"""
$ErrorActionPreference = 'Stop'
$want = @{}; '__IDS__'.Split(',') | ForEach-Object { $one = $_.Split(':'); $want[[int]$one[0]] = [long]$one[1] }
function Alive { @(Get-CimInstance Win32_Process -Property ProcessId, CreationDate, SessionId | Where-Object { $want.ContainsKey([int]$_.ProcessId) -and $_.CreationDate -and $_.CreationDate.Ticks -eq $want[[int]$_.ProcessId] }) }
$say = 'done'; $code = 0; $stopped = @(); $stuck = @(); $trouble = @()
$shown = @(Alive | Where-Object SessionId -ne 0 | ForEach-Object { "$($_.ProcessId):$($_.CreationDate.ToFileTimeUtc())" })
if (-not $__FORCE__ -and $shown.Count) {
  $user = (Get-CimInstance Win32_ComputerSystem).UserName
  if (-not $user) { $say = 'nobody' } else {
    $task = 'TowerCloseApp'
    $run = New-ScheduledTaskAction -Execute 'C:\Python312\pythonw.exe' -Argument ('-I -B -c "import base64;exec(base64.b64decode(''__KNOCK__''))" ' + ($shown -join ' '))
    $as = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
    $how = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::FromMinutes(1)) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $task -Action $run -Principal $as -Settings $how -Force | Out-Null
    try {
      Start-ScheduledTask -TaskName $task
      $end = (Get-Date).AddSeconds(30)
      do { Start-Sleep -Milliseconds 300; $code = (Get-ScheduledTaskInfo -TaskName $task).LastTaskResult } while ($code -in 267009, 267011, 267045 -and (Get-Date) -lt $end)
      if ($code -in 267009, 267011, 267045) { Stop-ScheduledTask -TaskName $task }
    } finally { Unregister-ScheduledTask -TaskName $task -Confirm:$false }
    if ($code -eq 10) { $say = 'open' } elseif ($code -eq 267009) { $say = 'slow' } elseif ($code -ne 20) { $say = 'unasked' }
  }
}
if ($say -eq 'done') {
  $ids = @(Alive | ForEach-Object { [int]$_.ProcessId })
  $names = @(Get-CimInstance Win32_Service -Filter "State='Running'" | Where-Object { [int]$_.ProcessId -in $ids } | ForEach-Object Name)
  $names | ForEach-Object { try { Stop-Service -Name $_ -NoWait } catch { $trouble += "$_"; } }
  $end = (Get-Date).AddSeconds(15)
  while ($names.Count) {
    $stuck = @($names | Where-Object { (Get-Service -Name $_).Status -ne 'Stopped' })
    if (-not $stuck.Count -or (Get-Date) -ge $end -or $trouble.Count -ge $stuck.Count) { break }
    Start-Sleep -Milliseconds 500
  }
  $stopped = @($names | Where-Object { $_ -notin $stuck })
  if ($stuck.Count -and -not $__FORCE__) { $say = 'service' } else {
    Alive | ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force } catch { $trouble += "$_" } }
    $end = (Get-Date).AddSeconds(3); while (@(Alive).Count -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 300 }
  }
}
@{ say = $say; code = [long]$code; left = @(Alive).Count; stopped = $stopped; stuck = $stuck; trouble = @($trouble | ForEach-Object { "$_".Substring(0, [Math]::Min(120, "$_".Length)) }) } | ConvertTo-Json -Compress
"""
# 没关成的几种：(给用户看的, 能不能再点「强制关闭」)
STOPPED_AT = {
    'open': ('它还有窗口开着，可能在问要不要保存；去那边看一眼，或者强制关闭', True),
    'nobody': ('那边没人登录桌面，没法请它正常退出，没动它；要关只能强制关闭', True),
    'unasked': ('没法请它正常退出，没有硬关；要关只能强制关闭', True),
    'slow': ('那边太忙，没等到结果；它可能正在退，过会儿看这一行还在不在', False),
    'service': ('窗口关了，但它的后台服务停不下来；要关干净只能强制关闭', True),
}


def script(ids, force):
    return (CLOSE.replace('__KNOCK__', base64.b64encode(KNOCK.encode()).decode())
            .replace('__IDS__', ','.join(ids)).replace('__FORCE__', 'true' if force else 'false'))


def _close(run_id, name, force, log):
    raw, wrong = memory.talk(memory.RUN, 10)
    if not raw:
        log(run_id, f'WIN_CLOSE app={name} read failed: {wrong}')
        return 409, {'ok': False, 'error': '连不上 Windows，没动它'}
    ids, before = apps.targets(raw['programs'], raw['linux'] or [], name)
    if not ids:
        log(run_id, f'WIN_CLOSE app={name} refused=no targets')
        memory.keep(raw)
        return 409, {'ok': False, 'error': '它已经退了，或者不能从这里关'}
    said, wrong = memory.talk(memory.command(script(ids, force)), WAIT)
    log(run_id, f'WIN_CLOSE app={name} force={force} count={len(ids)} said={said} {wrong}')
    if not said:
        return 409, {'ok': False, 'error': '那边没回话，不确定关没关；过会儿看这一行还在不在'}
    if said['say'] != 'done':
        text, force_next = STOPPED_AT[said['say']]
        if said.get('stopped'):
            text += f"（有 {len(said['stopped'])} 个后台服务已经停了）"
        return 409, {'ok': False, 'error': text, **({'force': True} if force_next else {})}
    if said['left']:
        return 409, {'ok': False, 'error': f"还有 {said['left']} 个进程关不掉"}
    more = f"，它的 {len(said['stopped'])} 个后台服务也停了，要用就重新打开它或重启那台电脑" if said['stopped'] else ''
    after, wrong = memory.talk(memory.RUN, 10)
    if not after:
        log(run_id, f'WIN_CLOSE app={name} recheck failed: {wrong}')
        return 200, {'ok': True, 'message': f'已关掉{more}'}
    memory.keep(after)
    if back := apps.targets(after['programs'], after['linux'] or [], name)[0]:
        log(run_id, f'WIN_CLOSE app={name} came back count={len(back)}')
        return 409, {'ok': False, 'error': '关掉后它又自己打开了，多半有别的程序守着它'}
    return 200, {'ok': True, 'message': f'已关掉，腾出 {_size(before)}{more}'}


def close(run_id, name, force, log):
    """-> (状态码, 给页面的)；force 为真的那份回复表示可以再点「强制关闭」。"""
    if not isinstance(name, str) or not name:
        return 400, {'ok': False, 'error': '没说要关哪个'}
    if not _acting.acquire(blocking=False):
        return 409, {'ok': False, 'error': '上一个还在关，等它完了再点'}
    try:
        return _close(run_id, name, force, log)
    except memory.FAILED as exc:
        log(run_id, f'WIN_CLOSE app={name} ERROR {type(exc).__name__}: {str(exc)[:160]}')
        return 500, {'ok': False, 'error': '那边回的话看不懂，不确定关没关；过会儿看这一行还在不在'}
    finally:
        _acting.release()
