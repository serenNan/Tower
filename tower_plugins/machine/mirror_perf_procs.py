"""机器状态的进程归类与禁杀保护（纯函数）；谁该处理由 mirror_perf_plan 定。"""
import json
import os
import re
from pathlib import Path

from tower_plugins.machine import mirror_perf_apps as perf_apps

SIM_MARKS = ('/CoreSimulator/', '/Simulator.app/', 'launchd_sim')
PROTECTED_NAMES = frozenset({
    'WindowServer', 'kernel_task', 'launchd', 'loginwindow', 'Dock', 'SystemUIServer',
    'ControlCenter', 'coreaudiod', 'runningboardd', 'bluetoothd', 'mds', 'mds_stores',
    'fseventsd', 'distnoted', 'cfprefsd', 'UserEventAgent', 'NotificationCenter',
    'CoreServicesUIAgent', 'Spotlight', 'homed', 'cloudd', 'nsurlsessiond', 'trustd',
    'securityd', 'sshd', 'sudo', 'su', 'herdr', 'claude', 'codex', 'agy', 'pi', 'opencode',
    'cua-driver',
})
SESSION_NAMES = frozenset({'claude', 'codex', 'agy', 'pi', 'opencode'})
# 终端里跑着 herdr 和全部会话，退出它等于关掉所有会话
PROTECTED_APPS = frozenset({'Tower.app', 'Finder.app', 'Ghostty.app', 'Terminal.app', 'iTerm.app'})
PROTECTED_PREFIXES = ('/System/Library/', '/usr/libexec/', '/sbin/', '/usr/sbin/')
RESIDENT_MARKS = ('mirror_server', 'tunnel_watch.py', 'tg_bridge.py', 'cloudflared-named.yml')  # Tower 自己的常驻服务
INTERACTIVE_SHELLS = frozenset({'zsh', 'bash', 'sh', 'fish', 'login', '-zsh', '-bash'})
BUILD_NAMES = frozenset({'xcodebuild', 'swift-frontend', 'swiftc', 'clang', 'clang++', 'ld', 'SWBBuildService', 'cargo', 'rustc'})
_WORKTREE_RE = re.compile(r"""/(?:\.claude/)?worktrees/([^/\s\\;&|"']+)""")
_APP_BUNDLE_RE = re.compile(r'^(/[^:\n]+?\.app)/')


def parse_booted_simulators(text):
    """解析 `xcrun simctl list devices booted -j` 输出 -> [{udid, name, runtime}]。"""
    try:
        raw = json.loads(text)
    except (ValueError, TypeError):
        return []
    devices = raw.get('devices') if isinstance(raw, dict) else None
    if not isinstance(devices, dict):
        return []
    out = []
    for runtime, items in devices.items():
        if not isinstance(items, list):
            continue
        short_rt = runtime.rsplit('.', 1)[-1].replace('-', ' ')
        for item in items:
            if isinstance(item, dict) and item.get('state') == 'Booted':
                out.append({'udid': str(item.get('udid', '')), 'name': str(item.get('name', 'iOS 模拟器')), 'runtime': short_rt})
    return out


def is_simulator_proc(comm, args=''):
    text = f'{comm} {args}'
    return any(mark in text for mark in SIM_MARKS)


def bundle_path(comm, args=''):
    for text in (comm or '', args or ''):
        m = '.app/' in text and _APP_BUNDLE_RE.search(text)
        if m:
            return m.group(1)
    return None


def is_protected(pid, comm, args='', uid=None, my_uid=None):
    """判定进程是否属于禁杀保护范围（系统核心、非本用户、Tower、herdr、AI 会话主进程、交互 shell）。"""
    if pid is None or pid <= 1:
        return True
    if uid is not None and my_uid is not None and uid != my_uid:
        return True
    base = Path(comm).name if comm else ''
    if base in PROTECTED_NAMES:
        return True
    if any(mark in (args or '') for mark in RESIDENT_MARKS) or '/Tower.app/' in f'{comm} {args}' or '/herdr' in (comm or ''):
        return True
    bundle = bundle_path(comm, args)
    if bundle and Path(bundle).name in PROTECTED_APPS:
        return True
    if not is_simulator_proc(comm, args) and any((comm or '').startswith(p) for p in PROTECTED_PREFIXES):
        return True
    if base in INTERACTIVE_SHELLS:
        parts = (args or '').split()
        if len(parts) <= 1 or all(p.startswith('-') and p != '-c' for p in parts[1:]):
            return True
    return False


def session_family(procs, tree):
    """(会话主进程, 会话主进程及其全部子孙)。会话里再起的会话不重复计数。"""
    kids = perf_apps.children(tree)
    roots, members = set(), set()
    for proc in procs:
        if proc['name'] in SESSION_NAMES:
            family = perf_apps.family(kids, proc['pid'])
            roots = {pid for pid in roots if pid not in family}
            if proc['pid'] not in members:
                roots.add(proc['pid'])
            members |= family
    return roots, members


def _owner_label(pid, tree, args, labels):
    seen, cur = set(), pid
    while cur in tree and cur not in seen and cur > 1:
        seen.add(cur)
        cmd = args.get(cur, '')
        m = perf_apps._UUID_RE.search(cmd)
        if m:
            return labels.get(m.group(1)) or m.group(1)[:8]
        wt = _WORKTREE_RE.search(cmd)
        if wt:
            return f'工作区 {wt.group(1)}'
        cur = tree[cur][0]
    wt = _WORKTREE_RE.search(args.get(pid, ''))
    return f'工作区 {wt.group(1)}' if wt else ''


def _script_detail(base, args):
    if not args:
        return ''
    clean_args = re.sub(r'\\0(?:12|15)', ' ', args)
    runner = perf_apps.test_runner(clean_args)
    if runner == 'pytest':
        m = re.search(r'-n(?:\s+|=)(\S+)', clean_args)
        return f'pytest 测试（-n {m.group(1)}）' if m else 'pytest 自动化测试'
    if runner:
        return 'Python 单元测试'
    if base in BUILD_NAMES:
        m = re.search(r'(?:-scheme|-workspace|-project)\s+(\S+)', clean_args)
        return f'编译构建 · {Path(m.group(1)).name}' if m else '编译构建任务'
    if '/remote-test/versions/' in clean_args:
        return 'Tower 测试助手'
    tokens = clean_args.replace('/Application Support/', '/Application_Support/').split()[1:]  # 路径里自带空格，别从中间切断
    skip_next = False
    for idx, tok in enumerate(tokens):
        if skip_next:
            skip_next = False
            continue
        if tok in ('-m', '-c') and idx + 1 < len(tokens):
            val = tokens[idx + 1]
            return f'模块 {val}' if tok == '-m' else f'内联命令 · {val[:24]}'
        if tok.startswith('-'):
            continue
        if '/' in tok or '.' in tok:
            return f'脚本 {Path(tok).name}'
    return ''


def display_app_name(bundle, comm=''):
    mapped = perf_apps.app_name(f'{bundle}/')
    if mapped:
        return mapped
    return Path(bundle).stem if bundle else Path(comm).name


def _build_entry(procs, args, tree, memory, labels, simulators, my_uid):
    groups = {}
    _, in_session = session_family(procs, tree)
    sim_procs, sim_mem, sim_cpu, sim_outside, sim_outside_cpu = 0, 0, 0.0, 0, 0.0
    chrome_by_pid = {}
    for row in perf_apps.chrome_rows(tree, args, memory, labels):
        chrome_by_pid[row['pid']] = row
    kids = perf_apps.children(tree)
    chrome_members = {m: r for rpid, r in chrome_by_pid.items() for m in perf_apps.family(kids, rpid)}

    for proc in procs:
        pid, name = proc['pid'], proc['name']
        comm = proc.get('comm') or name
        cmd = args.get(pid, '')
        mem = memory.get(pid, proc['rss'])
        cpu = proc.get('cpu', 0.0)
        uid = proc.get('uid')

        def add(group):
            group['count'] += 1
            group['cpu'] += cpu
            group['memory'] += mem
            group['outside'] = group.get('outside', 0) + (0 if pid in in_session else mem)  # 不归会话的部分，整机合计用
            group['outside_cpu'] = group.get('outside_cpu', 0.0) + (0 if pid in in_session else cpu)
            group['session'] = group.get('session', False) or pid in in_session
            start = tree.get(pid, (0, None))[1]
            group['started'] = min((t for t in (group.get('started'), start) if t is not None), default=None)

        if is_simulator_proc(comm, cmd):
            sim_procs += 1
            sim_mem += mem
            sim_outside += 0 if pid in in_session else mem
            sim_cpu += cpu
            sim_outside_cpu += 0 if pid in in_session else cpu
            continue

        if pid in chrome_members:
            row = chrome_members[pid]
            target = {'pid': row['pid'], 'started': int(row['started'])}
            key = f"chrome:{row['pid']}"
            g = groups.setdefault(key, {
                'id': key, 'kind': 'chrome', 'name': row['label'],
                'detail': perf_apps.DETAILS[row['kind']], 'browser': row['kind'],
                'owner': row.get('owner', ''), 'pid': row['pid'], 'count': 0,
                'cpu': 0.0, 'memory': 0,
                'action': {'action': 'chrome_close', **target}, 'action_label': '关掉',
            } | ({'action': {'action': 'chrome_restart', **target}, 'action_label': '重启',
                  'secondary_action': {'action': 'chrome_close', **target}, 'secondary_label': '退出'} if row['kind'] == 'main' else {}))
            add(g)
            continue

        prot = is_protected(pid, comm, cmd, uid=uid, my_uid=my_uid)
        bundle = bundle_path(comm, cmd)
        if bundle and not prot and not perf_apps.is_browser_root(cmd) and not perf_apps.INTERPRETER_RE.search(comm):
            key = f'app:{bundle}'
            g = groups.setdefault(key, {
                'id': key, 'kind': 'app', 'name': display_app_name(bundle, comm),
                'detail': '桌面应用', 'owner': '', 'pid': pid, 'count': 0,
                'cpu': 0.0, 'memory': 0,
                'action': {'action': 'app_restart', 'bundle': bundle}, 'action_label': '重启',
                'secondary_action': {'action': 'app_quit', 'bundle': bundle}, 'secondary_label': '退出',
            })
            add(g)
            continue

        if prot:
            key = f"prot:{name}{'' if pid in in_session else ':own'}"  # 会话里另起的 Tower 副本不混进 Tower 自己的合计
            g = groups.setdefault(key, {
                'id': key, 'kind': 'protected', 'name': display_app_name(bundle, comm) if bundle else name,
                'detail': '系统/核心保护' if (uid is None or uid == my_uid) else '系统或其他用户',
                'owner': '', 'pid': pid, 'count': 0, 'cpu': 0.0, 'memory': 0,
                'action': None, 'action_label': '',
            })
            add(g)
            continue

        detail = _script_detail(name, cmd) or ('后台编译任务' if name in BUILD_NAMES else '后台脚本/进程')
        owner = _owner_label(pid, tree, args, labels)
        key = f'proc:{pid}'
        groups[key] = {
            'id': key, 'kind': 'build' if name in BUILD_NAMES else 'script',
            'name': name, 'detail': detail, 'owner': owner, 'pid': pid, 'count': 0,
            'cpu': 0.0, 'memory': 0,
            'action': {'action': 'proc_stop', 'pid': pid, 'expected_comm': name, 'started': int(tree.get(pid, (0, 0))[1])},
            'action_label': '停止',
        }
        add(groups[key])

    sim_devices = [d['name'] for d in (simulators or [])]
    sim_info = {'count': len(sim_devices), 'devices': sim_devices, 'procs': sim_procs, 'memory': sim_mem, 'outside': sim_outside,
                'cpu': sim_cpu, 'outside_cpu': sim_outside_cpu}
    if sim_devices or sim_procs > 15:
        groups['simulators'] = {
            'id': 'simulators', 'kind': 'simulators',
            'name': f'iOS 模拟器（{len(sim_devices)} 台）' if sim_devices else 'iOS 模拟器',
            'detail': '、'.join(sim_devices[:3]) if sim_devices else '后台模拟器进程',
            'owner': '', 'pid': 0, 'count': sim_procs, 'cpu': sim_cpu, 'memory': sim_mem,
            'action': {'action': 'simulators_shutdown'}, 'action_label': '关掉',
            'session': False, 'started': None,
        }
    return list(groups.values()), sim_info


def analyze(procs, args, tree, memory, labels, simulators=None, my_uid=None):
    """按应用、脚本、系统归好类，连同会话合计交给 mirror_perf_plan 分区。"""
    uid = os.getuid() if my_uid is None else my_uid
    entries, sim_info = _build_entry(procs, args, tree, memory, labels, simulators or [], uid)
    for item in entries:
        item['cpu'] = round(item['cpu'], 1)
    roots, members = session_family(procs, tree)
    unplaced = sum(memory.get(proc['pid'], proc['rss']) for proc in procs if proc['pid'] not in tree and proc['pid'] not in members)
    return {'entries': entries, 'simulators': sim_info, 'unplaced': unplaced,  # unplaced：刚起、还不知道归谁的
            'sessions': {'count': sum('app-server' not in args.get(pid, '') for pid in roots), 'memory': sum(memory.get(pid, 0) for pid in members)}}
