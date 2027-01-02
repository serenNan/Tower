"""机器状态通用安全操作：关模拟器、退出或重启普通桌面应用、停止非保护进程；做完都核对结果。"""
import os
import signal
import subprocess
import time
from pathlib import Path

from tower_plugins.machine import mirror_perf_apps as perf_apps
from tower_plugins.machine import mirror_perf_plan as perf_plan
from tower_plugins.machine import mirror_perf_procs as perf_procs
from tower_plugins.machine import mirror_perf_verify as verify

EXIT_WAIT, HELPER_WAIT, STOP_WAIT, SETTLE = 10, 5, 3, 3  # 秒：等应用退出、等它的辅助进程跟着退、等命令停止、重开后稳一下再量


def _ps_query(pid, field):
    return subprocess.run(
        ['ps', '-ww', '-p', str(pid), '-o', field],
        capture_output=True, text=True, timeout=3, check=True,
    ).stdout.strip()


def _user_procs_comm():
    """当前用户所有进程的 [(pid, comm, args)]。"""
    res = subprocess.run(
        ['ps', '-ww', '-axo', 'pid=,uid=,comm='],
        capture_output=True, text=True, timeout=5, check=True,
    )
    uid, rows = os.getuid(), []
    for line in res.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) != 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        if int(parts[1]) == uid and int(parts[0]) > 1:
            rows.append((int(parts[0]), parts[2].strip()))
    return rows


def simulators_shutdown(run_id, log_fn):
    """安全关闭所有开机中的 iOS 模拟器。"""
    before = []
    try:
        probe = subprocess.run(
            ['xcrun', 'simctl', 'list', 'devices', 'booted', '-j'],
            capture_output=True, text=True, timeout=5,
        )
        if probe.returncode == 0:
            before = perf_procs.parse_booted_simulators(probe.stdout)
    except (OSError, subprocess.SubprocessError):
        before = []
    res = subprocess.run(['xcrun', 'simctl', 'shutdown', 'all'], capture_output=True, text=True, timeout=15)
    if res.returncode != 0:
        err = res.stderr.strip()[:120] or f'exit={res.returncode}'
        log_fn(run_id, f'SIM_SHUTDOWN failed rc={res.returncode} err={err}')
        return 500, {'ok': False, 'error': f'关闭模拟器失败：{err}'}
    # 若 Simulator.app 也在运行，温和退出
    try:
        for pid, comm in _user_procs_comm():
            if comm.endswith('/Simulator.app/Contents/MacOS/Simulator'):
                os.kill(pid, signal.SIGTERM)
    except (OSError, subprocess.SubprocessError):
        pass
    log_fn(run_id, f'SIM_SHUTDOWN ok before={len(before)}')
    msg = f'已关闭 {len(before)} 台 iOS 模拟器' if before else '已执行模拟器关闭（当前无开机模拟器）'
    return 200, {'ok': True, 'message': msg}


def settled(mains, limit=10):
    """等新的主进程起来，稳几秒后还是它才算；返回这些 pid。limit 秒内没起来、或反复闪退返回空。"""
    waited = 0
    while waited < limit:
        first = set(mains())
        pause = SETTLE if first else 0.5
        time.sleep(pause)
        waited += pause
        if first and (stay := [pid for pid in mains() if pid in first]):
            return stay
    return []


def relaunch(run_id, bundle, name, before, log_fn, mains, memory, new_instance=False):
    """旧的已退出后在后台重新打开。

    mains() 列出不属于旧实例的主进程；memory(pids) 量重启后的占用。应用自己又起来了就不再打开一次。
    """
    pids, rc, err = settled(mains, 0.5), 0, ''
    if not pids:
        res = subprocess.run(['open', '-g', *(['-n'] if new_instance else []), '-a', bundle], capture_output=True, text=True, timeout=10)
        rc, err = res.returncode, res.stderr.strip()[:120]
        pids = settled(mains) if rc == 0 else []
    if not pids:
        log_fn(run_id, f'APP_RESTART failed=not_reopened bundle={bundle} rc={rc} err={err}')
        return 500, {'ok': False, 'error': f'{name} 已退出，但没能重新打开，请手动打开'}
    after = memory(pids)
    log_fn(run_id, f'APP_RESTART ok bundle={bundle} before={verify.size(before)} after={verify.size(after)}')
    return 200, {'ok': True, 'message': restarted(name, before, after)}


def restarted(name, before, after):
    if after > before * 0.9:
        return f'{name} 已重启，占用没怎么降（{verify.size(before)} → {verify.size(after)}）'
    return f'{name} {verify.size(before)} → {verify.size(after)}（刚启动，用着会涨一些）'


def _refusal(norm, name):
    """不能按应用包整个关的：受保护的，和浏览器（同一个包里可能还开着别的实例，要走各自那一行）。"""
    base = Path(norm).name
    if base in perf_procs.PROTECTED_APPS or any(norm.startswith(p) for p in perf_procs.PROTECTED_PREFIXES):
        return f'拒绝：{name} 属于受保护应用'
    if name in perf_plan.NEVER_SUGGEST:
        return f'拒绝：{name} 的占用都在里面的数据库，关它的界面省不下来'
    if perf_apps.INTERPRETER_RE.search(norm + '/'):
        return '拒绝：这是跑脚本用的，不是应用'
    return '拒绝：浏览器要在它自己那一行里关' if base in perf_apps.BROWSER_BUNDLES else ''


def _signal_if(pid, prefix):
    """发信号前一刻再认一次程序：列完进程到这里可能隔了几秒，编号也许已经归了别人。"""
    try:
        if not _ps_query(pid, 'comm=').startswith(prefix):
            return False
    except subprocess.CalledProcessError:
        return False
    verify.send(pid, signal.SIGTERM)
    return True


def app_quit(run_id, bundle, log_fn, relaunch_after=False):
    """温和退出（或重启）非保护的当前用户普通桌面应用：只给主进程发 SIGTERM，全部退出后才报成功。"""
    if not isinstance(bundle, str) or not bundle.startswith('/') or not bundle.endswith('.app'):
        return 400, {'ok': False, 'error': '缺少有效应用路径'}
    norm = os.path.normpath(bundle)
    if not norm.endswith('.app') or not os.path.isdir(norm):
        return 404, {'ok': False, 'error': f'未找到应用：{norm}'}
    name = perf_plan.label(perf_procs.display_app_name(norm))
    tag = 'APP_RESTART' if relaunch_after else 'APP_QUIT'
    if refusal := _refusal(norm, name):
        log_fn(run_id, f'{tag} refused=protected bundle={norm}')
        return 403, {'ok': False, 'error': refusal}

    def members():
        return [(pid, comm) for pid, comm in _user_procs_comm() if comm.startswith(f'{norm}/')]

    def mains(rows):
        return [pid for pid, comm in rows if comm.startswith(f'{norm}/Contents/MacOS/')]

    rows = members()
    old, targets = {pid for pid, _ in rows}, mains(rows)
    helpers = old.difference(targets)
    idle = 200, {'ok': True, 'skipped': True, 'message': f'已跳过 {name}：当前没在运行'}
    if not targets:
        return idle
    if verify.session_pids(verify.process_table()).intersection(old):
        log_fn(run_id, f'{tag} refused=session bundle={norm}')
        return 409, {'ok': False, 'error': f'没动 {name}：会话正在用它'}
    before = verify.memory(sorted(old))
    targets = [pid for pid in targets if _signal_if(pid, f'{norm}/Contents/MacOS/')]
    if not targets:
        return idle
    left = verify.wait_gone(targets, EXIT_WAIT)
    if left:
        log_fn(run_id, f'{tag} failed=still_running bundle={norm} pids={targets} left={left}')
        return 500, {'ok': False, 'error': f'{name} 没退出，可能在等你确认保存，切过去看一眼'}
    if helpers and (late := [pid for pid, _ in members() if pid in helpers]):
        verify.wait_gone(late, HELPER_WAIT)  # 辅助进程常晚几秒才退，不等就量会说成「没怎么降」；一直不退的照样算进占用
    if relaunch_after and '/Input Methods/' not in norm:
        return relaunch(run_id, norm, name, before, log_fn, lambda: [pid for pid in mains(members()) if pid not in old],
                        lambda pids: verify.memory([pid for pid, _ in members()]))  # 没退的旧部分也要算，否则会虚报省了多少
    freed = verify.size(max(0, before - verify.memory([pid for pid, _ in members()])))
    log_fn(run_id, f'{tag} ok bundle={norm} pids={targets} freed={freed}')
    if relaunch_after:
        return 200, {'ok': True, 'message': f'{name} 已退出，腾出 {freed}，下次打字时系统会自动打开'}
    return 200, {'ok': True, 'message': f'已退出 {name}，腾出 {freed}'}


def app_restart(run_id, bundle, log_fn):
    return app_quit(run_id, bundle, log_fn, relaunch_after=True)


def confirm_stop(run_id, pid, name, before, log_fn):
    """发过停止信号后核对：真退了才报成功。"""
    left = verify.wait_gone([pid], STOP_WAIT)
    if not left:
        log_fn(run_id, f'STOP ok pid={pid} freed={verify.size(before)}')
        return 200, {'ok': True, 'message': f'已停止 {name}，腾出 {verify.size(before)}'}
    log_fn(run_id, f'STOP failed=still_running pid={pid} stat={left[pid]}')
    if left[pid].startswith('U'):  # 不可中断等待：什么信号都收不到
        return 409, {'ok': False, 'error': f'{name} 没停掉：它卡在系统里，重启电脑后才会消失'}
    return 409, {'ok': False, 'error': f'{name} 还没退出，已经通知它停止，过会儿再看'}


def proc_stop(run_id, pid, expected_comm, started, log_fn):
    """温和停止单个非保护的当前用户进程（核对名字、启动时刻、归属，防 PID 复用误停会话的进程）。"""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return 400, {'ok': False, 'error': '缺少有效 pid'}
    try:
        uid = int(_ps_query(pid, 'uid='))
        comm = _ps_query(pid, 'comm=')
        args = _ps_query(pid, 'args=')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return 404, {'ok': False, 'error': f'进程不存在或不可读：{exc}'}
    if uid != os.getuid():
        log_fn(run_id, f'PROC_STOP pid={pid} refused=other_user uid={uid}')
        return 403, {'ok': False, 'error': '拒绝：目标进程不属于当前用户'}
    base = Path(comm).name
    if expected_comm and base != expected_comm:
        log_fn(run_id, f'PROC_STOP pid={pid} refused=comm_changed got={base} want={expected_comm}')
        return 409, {'ok': False, 'error': '没停：目标进程已变化，刷新后再看'}
    if perf_procs.is_protected(pid, comm, args, uid=uid, my_uid=os.getuid()):
        log_fn(run_id, f'PROC_STOP pid={pid} refused=protected comm={base}')
        return 403, {'ok': False, 'error': f'拒绝：{base} 属于系统或核心保护进程，不允许在面板停止'}
    if wrong := verify.identity_error(pid, started):
        log_fn(run_id, f'PROC_STOP pid={pid} refused=identity {wrong}')
        return 409, {'ok': False, 'error': f'没停：{wrong}'}
    before = verify.memory([pid])
    os.kill(pid, signal.SIGTERM)
    log_fn(run_id, f'PROC_STOP pid={pid} comm={base} args={args[:100]}')
    return confirm_stop(run_id, pid, base, before, log_fn)
