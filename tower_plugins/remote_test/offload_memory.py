"""机器状态面板：Windows 那台电脑内存用了多少，分担的测试、语音助手和别的软件各占多少。只读（关软件在 mirror_perf_windows_close），不会唤醒那边的 Linux。

测试有两种：分担程序直接起的（认它的进程和子进程；分担窗口、面板来问状态的不算），在 Ubuntu 里跑的（算整个 Linux 虚拟机，跑完几分钟内它还占着）。
那边别的 Linux 也开着时虚拟机是合用的，分不清各占多少，就只报整机。
语音助手有念字（xiaohei-voice）和听写（tower-asr）两处，都认它的进程和子进程；半小时没人用自己退，退了就是 0。
算的是各程序此刻独占的内存，和那边任务管理器里「内存」一列一样，语音助手另加映射进来的模型文件：那边内存紧时会被压缩或挪到硬盘，数会变小。
申请量混着显存，不能拿来用。软件怎么归并、叫什么在 mirror_perf_offload_apps。
"""
import base64
import json
import os
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path

import tower_app.features.web.core.mirror_docs as docs
from tower_plugins.remote_test import offload_apps as apps
from tower_app.features.web.core import mirror_preview, safe_save

PARTS = ('total', 'used', 'tests', 'voice', 'apps')
FRESH, OLD, KEEP = 12, 60, 86400  # 秒：隔多久才重读；超过多久要写明是多久以前的；再久就不拿出来了
_lock = threading.Lock()
_last, _tried, _busy = None, 0, False  # 上次读到的（带 at）、上次读完的时刻、正在读

ASK = r'''
$ErrorActionPreference = 'Stop'
$os = Get-CimInstance Win32_OperatingSystem -Property TotalVisibleMemorySize, FreePhysicalMemory
$all = Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, Name, WorkingSetSize, CommandLine, ExecutablePath, CreationDate
# 各进程的独占内存、内核和驱动常驻的内存，直接问系统，零点几秒；性能计数器闲一阵后第一次要八秒多。问不到就退回工作集（含共用的，会偏大）
$own = @{}; $kernel = [long]0
try {
  @'
import ctypes, struct
ask, size = ctypes.WinDLL('ntdll').NtQuerySystemInformation, 1 << 20
while True:
    buf = ctypes.create_string_buffer(size)
    if ask(5, buf, size, None) & 0xffffffff != 0xC0000004:
        break
    size *= 2
at = 0
while True:
    step, _, private = struct.unpack_from('<IIq', buf, at)
    print(struct.unpack_from('<Q', buf, at + 80)[0], private)
    if not step:
        break
    at += step
buf = ctypes.create_string_buffer(1024)
ask(2, buf, 1024, None)
print('kernel', sum(struct.unpack_from('<I', buf, spot)[0] for spot in (116, 140, 164, 168, 172)) * 4096)
'@ | & 'C:\Python312\python.exe' -I -B - | ForEach-Object { $one = $_ -split ' '; if ($one[0] -eq 'kernel') { $kernel = [long]$one[1] } else { $own[[int]$one[0]] = [long]$one[1] } }
} catch { $own = @{} }
$all | ForEach-Object {
  $size = $own[[int]$_.ProcessId]
  if ($null -eq $size -or $_.Name -match '^vmmem') { $size = [long]$_.WorkingSetSize }
  $_ | Add-Member -NotePropertyName Own -NotePropertyValue $size
}
$env:WSL_UTF8 = 1
$vm = ($all | Where-Object { $_.Name -match '^vmmem' } | Measure-Object WorkingSetSize -Sum).Sum
$linux = @(); if ($vm) { $linux = @(wsl.exe -l --running -q | ForEach-Object { $_.Trim() } | Where-Object { $_ }) }
$kind = @{}
function Mark($roots, $as) {
  $in = @{}
  @($roots) | Where-Object { $_ } | ForEach-Object { $in[[int]$_.ProcessId] = 1 }
  if (-not $in.Count) { return }
  do {
    $before = $in.Count
    $all | Where-Object { $in[[int]$_.ParentProcessId] } | ForEach-Object { $in[[int]$_.ProcessId] = 1 }
  } while ($in.Count -gt $before)
  $in.Keys | ForEach-Object { $kind[$_] = $as }
}
function Held($as) { [long]($all | Where-Object { $kind[[int]$_.ProcessId] -eq $as } | Measure-Object Own -Sum).Sum }
Mark ($all | Where-Object { $_.CommandLine -match 'remote_test[\\/]launch\.py"?\s+"?gui\b' }) 'window'
Mark ($all | Where-Object { $_.CommandLine -match 'remote_test[\\/]launch\.py' -and $_.CommandLine -notmatch 'launch\.py"?\s+"?(gui|status)\b' }) 'tests'
Mark ($all | Where-Object { $_.CommandLine -match 'xiaohei-voice[\\/]win[\\/]serve\.py|tower-asr[\\/]voice_hear_serve\.py' }) 'voice'
# 语音的模型文件是映射进来的，不算独占，得补上；同一个程序开几份时用的是同一份文件，只补一次
$all | Where-Object { $kind[[int]$_.ProcessId] -eq 'voice' } | Group-Object ExecutablePath | ForEach-Object {
  $top = $_.Group | Sort-Object { $_.WorkingSetSize - $_.Own } -Descending | Select-Object -First 1
  $top.Own = [Math]::Max([long]$top.Own, [long]$top.WorkingSetSize)
}
$programs = @($all | Group-Object { "$($kind[[int]$_.ProcessId])|$($_.Name)|$($_.ExecutablePath)" } | ForEach-Object {
  $one = $_.Group[0]; $product = ''
  if ($one.ExecutablePath) {
    try { $about = [Diagnostics.FileVersionInfo]::GetVersionInfo($one.ExecutablePath); $product = "$(if ($about.ProductName) { $about.ProductName } else { $about.FileDescription })" } catch {}
  }
  @{ kind = "$($kind[[int]$one.ProcessId])"; name = "$($one.Name)"; path = "$($one.ExecutablePath)"; product = $product; ids = @($_.Group | ForEach-Object { "$($_.ProcessId):$($_.CreationDate.Ticks)" }); count = $_.Count; size = [long]($_.Group | Measure-Object Own -Sum).Sum }
})
@{ total = [long]$os.TotalVisibleMemorySize * 1024; free = [long]$os.FreePhysicalMemory * 1024; vm = [long]$vm; direct = (Held 'tests'); voice = (Held 'voice'); linux = $linux; kernel = $kernel; exact = [bool]$own.Count; programs = $programs } | ConvertTo-Json -Compress -Depth 4
'''
# 压一遍再放进命令行：原样放会超过 Windows 八千来字的上限；走输入流的话，网络一慢那边就收不到、挂在那里不退
def command(script):
    small = zlib.compressobj(9, zlib.DEFLATED, -15)
    return ('ssh', '-n', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=6', 'mywin',
            'powershell -NoProfile -NonInteractive -Command "[Console]::OutputEncoding = [Text.Encoding]::UTF8; '
            "$ProgressPreference = 'SilentlyContinue'; $packed = New-Object IO.MemoryStream(,[Convert]::FromBase64String('"
            + base64.b64encode(small.compress(script.encode()) + small.flush()).decode() + "')); "
            '& ([scriptblock]::Create((New-Object IO.StreamReader((New-Object IO.Compression.DeflateStream($packed, '
            '[IO.Compression.CompressionMode]::Decompress)), [Text.Encoding]::UTF8)).ReadToEnd()))"')


RUN = command(ASK)
FAILED = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError)


def summary(raw):
    """-> {total, used, tests, voice, apps}，单位字节；tests 为 None 表示分不清。"""
    linux = raw['linux'] or []
    tests = raw['direct']
    if 'Ubuntu' in linux:
        tests = tests + raw['vm'] if linux == ['Ubuntu'] else None
    used = raw['total'] - raw['free']
    voice = min(raw['voice'], used)
    return {'total': raw['total'], 'used': used, 'tests': tests if tests is None else min(tests, used - voice), 'voice': voice,
            'apps': apps.listing(raw['programs'], used, linux, raw['kernel'])}


def talk(run, timeout):
    """在那边跑一段，收它回的那行 JSON；没收到返回 (None, 原因)。"""
    try:
        done = subprocess.run(run, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
        line = next((one for one in done.stdout.replace('\0', '').splitlines() if one.startswith('{')), '')
        if not line:
            return None, f'exit={done.returncode} said={done.stdout.strip()[:160]!r} stderr={done.stderr.strip()[:120]!r}'
        return json.loads(line), ''
    except FAILED as exc:
        return None, f'{type(exc).__name__}: {str(exc)[:160]}'


def read():
    """读一次；读不到返回 (None, 原因)。"""
    raw, wrong = talk(RUN, 10)
    if not raw:
        return None, wrong
    try:
        if not raw['exact']:
            print('OFFLOAD memory: 那边没问到独占内存，这次用的是工作集，会偏大', file=sys.stderr, flush=True)
        return summary(raw), ''
    except FAILED as exc:
        return None, f'{type(exc).__name__}: {str(exc)[:160]}'


def _path():
    return Path(os.environ.get('TOWER_WIN_MEMORY') or docs.main_repo() / '.local' / 'win-memory.json')


def _load():
    """看板重启后先拿存着的顶上；没有或坏了就当没读过。"""
    try:
        kept = json.loads(_path().read_text(encoding='utf-8'))
        return {**{key: kept[key] for key in PARTS}, 'at': float(kept['at'])}
    except FAILED:
        return {'at': float('-inf')}  # 从没读过


def keep(raw):
    """关完软件刚读回来的，直接当最新的给页面。"""
    _refresh(lambda: (summary(raw), ''))


def _refresh(get=None):
    global _last, _tried, _busy
    value, wrong = None, ''
    try:
        value, wrong = (get or read)()
        if value:
            value = {**value, 'at': time.time()}
            if os.environ.get('TOWER_WIN_MEMORY') or not mirror_preview.active():  # 预览副本不写正式服务的文件
                safe_save.write(_path(), json.dumps(value))
    except OSError as exc:
        wrong = f'没存下来 {type(exc).__name__}: {exc}'
    finally:
        if wrong:
            print(f'OFFLOAD memory: {wrong}', file=sys.stderr, flush=True)
        with _lock:
            _last, _tried, _busy = value or _last, time.time(), False


def latest(now=None):
    """给页面的几项，不让页面等：有上次的先给上次的，旧了后台重读。

    memory 没有这一项 = 从没读到过、正在读；None = 没读到。memory_age 只在旧了才有；memory_reading = 等着新的，页面会问得勤一些。
    """
    global _last, _busy
    now = time.time() if now is None else now
    with _lock:
        _last = _last or _load()
        last, start = _last, not _busy and now - _tried >= FRESH
        busy = _busy = _busy or start
    if start:
        threading.Thread(target=_refresh, daemon=True, name='mirror-win-memory').start()
    age = now - last['at']
    out = {'memory_reading': True} if busy and age > OLD else {}
    if age < KEEP:
        out['memory'] = {key: last[key] for key in PARTS}
        if age > OLD:
            out['memory_age'] = round(age)
    elif not busy:
        out['memory'] = None
    return out
