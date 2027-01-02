"""机器性能：快档读概况，慢档线程读每个进程的真实内存；HTTP 请求只读内存缓存。"""
import collections
import copy
import os
import re
import subprocess
import threading
import time

from tower_app.features.web.core import mirror_plugins
from tower_plugins.machine import mirror_perf_apps as apps
from tower_plugins.machine import mirror_perf_fsevents as fsevents
from tower_plugins.machine import mirror_perf_history as perf_history
from tower_plugins.machine import mirror_perf_owner as perf_owner
from tower_plugins.machine import mirror_perf_plan as perf_plan
from tower_plugins.machine import mirror_perf_procs as perf_procs
from tower_plugins.machine.mirror_perf_alerts import detect_alerts, ios_cert_status, parse_top_mem
from tower_plugins.machine.mirror_perf_clean import Cleaner
from tower_plugins.machine.mirror_perf_parse import parse_ps, parse_sysctl, parse_vm_stat  # noqa: F401  测试与旧调用方经 mirror_perf 取
from tower_app.features.web.core.mirror_perf_rusage import read_footprints

G = 1024 ** 3
APP_EVERY = 300  # 台账标签、模拟器和系统进程内存单独节流
_cleaner = Cleaner()
_lock = threading.Lock()
_cache, _args, _footprints, _previous, _cpu = {}, {}, {}, {}, {}
_last_slow = _last_app = None
_tree, _labels, _simulators = {}, {}, []
_slow_error = None
_thread = _slow_thread = None
_fast_error = None
_slow_running = _measured = False  # _measured：系统进程的真实占用读到过一次，整机合计才可信
_processes, _idle, _waiting = [], set(), set()


def session_ids(procs, args):
    return {'claude': [p['pid'] for p in procs if p['name'] == 'claude' and p['pid'] in args
                       and '--chrome-native-host' not in args[p['pid']]],
            'codex': [p['pid'] for p in procs if p['name'] == 'codex' and re.search(r'(?:^|\s)-m\s+', args.get(p['pid'], ''))]}


def classify(data):
    pressure, load = data['pressure']['value'], data['load']['one']
    chrono = data['chronod']['memory']
    alerts = _urgent(data)
    if pressure == 4 or chrono > 3 * G or any(a.get('level') == 'critical' for a in alerts):
        return 'critical'
    if pressure == 2 or load > 20 or chrono > G or alerts:
        return 'warning'
    return 'normal'


def _urgent(data):
    """会让圆点变色的告警；会话起的测试占得多不算（会话得一直开着，点开也没有该处理的）。"""
    return [alert for alert in data.get('alerts') or [] if alert['kind'] != 'pytest_high_n']


def _group(procs, ids, now=None):
    groups, memory = {}, {}
    for proc in procs:
        pid = proc['pid']
        name = apps.app_name(_args.get(pid, '')) or proc['name']
        memory[pid] = _footprints.get(pid, proc['rss'])
        group = groups.setdefault(name, {'name': name, 'count': 0, 'memory': 0})
        group['count'] += 1
        group['memory'] += memory[pid]
    sessions = {key: {'count': len(pids), 'memory': sum(memory[pid] for pid in pids)} for key, pids in ids.items()}
    sessions['codex']['idle'] = len(_idle.intersection(ids['codex']))
    found = perf_procs.analyze(procs, _args, _tree, memory, _labels, _simulators)
    totals = perf_plan.app_totals(found['entries'])
    app_memory = {'飞书': totals['飞书'], 'Chrome': totals['你的 Chrome']}
    alerts = detect_alerts(procs, _args, memory, _cache.get('ios_cert'), apps.pytest_totals(_tree, _args, memory), app_memory)
    for alert in alerts:
        alert['started'] = int(_tree.get(alert['pid'], (0, 0))[1])
        if alert['kind'] == 'fseventsd':
            alert['authorized'] = fsevents.authorized()
    plan = perf_plan.plan(found, alerts, _tree, _args, time.time() if now is None else now, _waiting)
    if not _measured:
        plan['totals'] = None
    return {**sessions, 'alerts': alerts, 'plan': plan,
            'chronod': {key: groups.get('chronod', {}).get(key, 0) for key in ('count', 'memory')},
            'largest': max(groups.values(), key=lambda group: group['memory'], default=None)}


def _publish():
    """调用者持锁；每次都用最新快档进程重算，慢档不会回写旧快照。"""
    _cache.update(_group(_processes, session_ids(_processes, _args)))
    _cache['last_clean'] = _cleaner.last_clean
    _cache['last_error'] = '; '.join(error for error in (_fast_error, _slow_error, _cleaner.error, perf_history.error) if error) or None


def _run(command, timeout=3):
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=True).stdout


def _read_own(errors):
    """自己的进程一次读全（近千个约 5 毫秒）；读不到的沿用上次的数或 RSS。返回读到的 pid。"""
    me = os.getuid()
    with _lock:
        pids = [proc['pid'] for proc in _processes if proc['uid'] in (None, me)]
    try:
        values = read_footprints(pids)
        missing = len(pids) - len(values)
        if missing > max(10, len(pids) // 10):  # 进程随时在退出，少几个是常态
            errors.append(f'footprint: {missing}/{len(pids)} unreadable; keeping previous footprint or RSS')
    except (OSError, ValueError) as exc:
        errors.append('footprint: ' + str(exc))
        values = {}
    with _lock:
        _footprints.update(values)
        _publish()
    return set(values)


sim_asked = collections.deque(maxlen=20)  # 自己查模拟器的时刻：判断「有没有别人在用」时要扣掉


def _probe_simulators(args):
    if not any(perf_procs.is_simulator_proc(cmd, cmd) for cmd in args.values()):
        return []
    sim_asked.append(time.time())
    try:
        return perf_procs.parse_booted_simulators(_run(['xcrun', 'simctl', 'list', 'devices', 'booted', '-j'], timeout=3))
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _app_stage(args, own, errors):
    """每 APP_EVERY 秒：台账标签、开机模拟器，以及直接读不到的系统进程内存（top 一次约 2 秒 CPU，不能常跑）。"""
    global _labels, _simulators, _last_app, _measured
    now = _last_slow or time.time()
    if _last_app is not None and now - _last_app < APP_EVERY:
        return
    _last_app = now
    labels, sims = apps.task_labels(), _probe_simulators(args)
    with _lock:
        _labels, _simulators = labels, sims
    try:
        system = parse_top_mem(_run(['top', '-l', '1', '-stats', 'pid,mem'], timeout=15))
        if not system:
            raise ValueError('empty output')
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        errors.append('top: ' + str(exc))
        _last_app = now if _measured else None  # 一次都没读到过就下一轮再试
        return
    with _lock:
        _footprints.update({pid: value for pid, value in system.items() if pid not in own})
        _measured = True


def _slow():
    global _tree, _waiting, _slow_error, _slow_running
    errors = []
    try:
        try:
            args, tree, waiting = apps.parse_args(_run(['ps', '-axo', 'pid=,ppid=,etime=,stat=,args='], timeout=15), time.time())
            if not args:
                raise ValueError('empty process args')
            with _lock:
                sessions = [proc['pid'] for proc in _processes if proc['name'] in perf_procs.SESSION_NAMES]
            try:
                tree = perf_owner.adopt(tree, args, sessions)
            except (OSError, subprocess.SubprocessError) as exc:  # 认不出归属时按钮照样会在点的那一刻再核对
                errors.append('owner: ' + str(exc))
            with _lock:
                _args.clear()
                _args.update(args)
                _tree = {pid: (row[0], _tree[pid][1] if pid in _tree and abs(_tree[pid][1] - row[1]) <= 5 else row[1])
                         for pid, row in tree.items()}  # 启动时刻抖动一两秒，沿用旧值，按钮身份才稳
                _waiting = waiting
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            errors.append('args: ' + str(exc))
        own = _read_own(errors)
        _app_stage(dict(_args), own, errors)
    except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        errors.append('footprint: ' + str(exc))
    finally:
        with _lock:
            _slow_error = '; '.join(errors) or None
            _publish()
            _slow_running = False
    perf_history.record(snapshot())  # 刚认完归属，这一刻的分类最全


def _schedule(now, load):
    global _last_slow, _slow_thread, _slow_running, _slow_error
    with _lock:
        if _slow_running or (_last_slow is not None and now - _last_slow < (300 if load > 20 else 60)):
            return
        _last_slow, _slow_running = now, True
        _slow_thread = threading.Thread(target=_slow, daemon=True, name='mirror-perf-footprint')
        worker = _slow_thread
    try:
        worker.start()
    except RuntimeError as exc:
        with _lock:
            _slow_running, _slow_error = False, 'footprint: ' + str(exc)
            _publish()


def refresh(now=None):
    """只等三条快命令；独立慢线程逐批回写精确内存，不修改 updated_at。"""
    global _processes, _idle, _fast_error
    ts = time.time() if now is None else now
    try:
        data = parse_sysctl(_run(['sysctl', 'vm.swapusage', 'vm.loadavg', 'kern.memorystatus_vm_pressure_level', 'hw.memsize']))
        data['memory'] = parse_vm_stat(_run(['vm_stat']), data['memory']['total'])
        procs = parse_ps(_run(['ps', '-axo', 'pid=,uid=,rss=,%cpu=,time=,comm=']))
        if not procs:
            raise ValueError('empty process snapshot')
        _cleaner.error = None
        _cleaner.load(ts)
        with _lock:
            _idle = {proc['pid'] for proc in procs if (old := _previous.get(proc['pid'])) and ts - old[0] >= 5
                     and 0 <= proc['time'] - old[1] < (ts - old[0]) * 0.01 - 1e-9}
            for proc in procs:  # ps 的 %cpu 会冒出一次性假尖峰，改按两次采样之间实际用掉的时间算
                old = _previous.get(proc['pid'])
                gap = ts - old[0] if old else 0
                proc['cpu'] = max(0.0, (proc['time'] - old[1]) / gap * 100) if gap >= 5 else _cpu.get(proc['pid'], 0.0)
            _cpu.clear()
            _cpu.update({proc['pid']: proc['cpu'] for proc in procs})
            _processes, _fast_error = procs, None
            _previous.clear()
            _previous.update({proc['pid']: (ts, proc['time']) for proc in procs})
            alive = {proc['pid'] for proc in procs}
            for pid in set(_footprints) - alive:
                del _footprints[pid]
            cert = ios_cert_status(ts, procs, _args) if mirror_plugins.ask("iosbuild.enabled", default=False, safe=True) else None
            _cache.update(data, updated_at=ts, ios_cert=cert)
            _publish()
        _schedule(ts, data['load']['one'])
        return True
    except (OSError, ValueError, TypeError, KeyError, IndexError, subprocess.SubprocessError) as exc:
        with _lock:
            _fast_error = str(exc)
            _cache['last_error'] = _fast_error
        return False


def _summary(data, level):
    if level == 'stale':
        return '采集停了'
    pressure, chrono = data['pressure']['value'], data['chronod']['memory']
    alerts = _urgent(data)
    if level == 'critical':
        if pressure != 4 and chrono > 3 * G:
            return f'⚠ chronod 占 {chrono / G:.1f}G · 该清理了'
        if pressure != 4 and alerts and alerts[0].get('level') == 'critical':
            if alerts[0].get('kind') == 'ios_cert':
                return '⚠ ' + alerts[0]['text']
            return '⚠ ' + alerts[0]['text'].split(' · ')[0] + ' · 该清理了'
        biggest = data['largest']
        count = f" ×{biggest['count']}" if biggest and biggest.get('count', 1) > 1 else ''
        tail = f" · {biggest['name']}{count} {biggest['memory'] / G:.1f}G" if biggest else ''
        return '⚠ 内存吃紧 · 该清理了' + tail
    label = '●压力正常'
    if level == 'warning':
        if pressure == 2:
            label = '●内存偏紧'
        elif chrono > G:
            label = f'●chronod 占 {chrono / G:.1f}G'
        elif data['load']['one'] > 20:
            label = '●负载偏高'
        else:
            label = '●' + alerts[0]['text'].split(' · ')[0]
    return f"{label} · 交换 {data['swap']['percent']:.0f}% · 负载 {data['load']['one']:.0f}"


def snapshot(now=None):
    """返回独立 JSON 数据；不访问磁盘、不执行命令、不等待采集。"""
    ts = time.time() if now is None else now
    with _lock:
        data = copy.deepcopy(_cache)
    if 'updated_at' not in data:
        data.update(pressure={'value': None, 'label': '未采集'}, swap={'used': 0, 'total': 0, 'percent': 0},
                    load={'one': 0, 'cores': os.cpu_count() or 1}, memory={'total': 0, 'used': 0, 'compressed': 0},
                    claude={'count': 0, 'memory': 0}, codex={'count': 0, 'idle': 0, 'memory': 0},
                    plan=perf_plan.EMPTY, chronod={'count': 0, 'memory': 0}, largest=None, alerts=[], ios_cert=None)
    updated = data.get('updated_at')
    age = max(0, ts - updated) if updated is not None else None
    stale = age is None or age > 60
    level = 'stale' if stale else classify(data)
    data.update(level=level, summary=_summary(data, level),
                headline=perf_plan.headline(data['pressure']['value'], data['load']['one'], data['plan']['fix'], stale), updated_at=updated, age=age, stale=stale)
    data.setdefault('last_error', None)
    data.setdefault('last_clean', None)
    return data


def family_memory(pid):
    """pid 及其子孙最近一次读到的内存合计。"""
    with _lock:
        members = apps.family(apps.children(_tree), pid)
        return sum(_footprints.get(member, 0) for member in members)


def refresh_now():
    """处理完一项后立刻重读一轮，不等一分钟的慢档。"""
    global _last_slow
    with _lock:
        _last_slow = None
    return refresh()


def interval(load):
    return 60 if load > 20 else 15


_stop = threading.Event()


def _loop():
    while not _stop.is_set():
        if refresh():
            with _lock:
                processes = list(_processes)
            if _cleaner.perform(processes):
                refresh()
            perf_history.record(snapshot())
        else:
            _cleaner.load()
        with _lock:
            _publish()
        time.sleep(interval(snapshot().get('load', {}).get('one', 0)))


def start():
    """服务 main / 插件 start 调一次；幂等启动后台 daemon。"""
    global _thread
    with _lock:
        _stop.clear()
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(target=_loop, daemon=True, name='mirror-perf')
            _thread.start()


def stop():
    """关掉插件时停下采集线程；重复调用无副作用。"""
    _stop.set()
