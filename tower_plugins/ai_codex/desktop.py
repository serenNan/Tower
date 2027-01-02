"""把 daemon 已加载线程并入 mirror；只有已确认的活线程，不扫描历史。"""
import copy
import json
import os
import re
import threading
import time

import tower_plugins.ai_codex.rpc as rpc
from tower_plugins.ai_codex.input import capabilities

UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
TTL = 2.0
_CACHE, _LOCK = {}, threading.Lock()
TERMINAL = ('codex-tui', 'codex_cli_rs', 'codex_exec')  # session_meta.originator：终端里开的
_ORIGIN = {}


def origin(path):
    """transcript 首行 session_meta.originator；按路径缓存（不变量），读不到返回 None 且不缓存。"""
    if path in _ORIGIN:
        return _ORIGIN[path]
    try:
        with open(path, encoding='utf-8') as f:
            meta = json.loads(f.readline(65536))['payload']
        val = meta.get('originator')
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    val = val if isinstance(val, str) else None
    if len(_ORIGIN) > 512:
        _ORIGIN.clear()
    _ORIGIN[path] = val
    return val


STATES = {'active': ('在跑', '#1f9d55'), 'idle': ('空闲', '#8b8d98'),
          'notLoaded': ('不在', '#8b8d98'), 'systemError': ('异常', '#e5484d')}


def convert(thread):
    sid, path = thread.get('id'), thread.get('path')
    if not isinstance(sid, str) or not UUID.fullmatch(sid) or not isinstance(path, str) or not path:
        return None
    source, state = thread.get('source'), thread.get('status') or {}
    if not isinstance(state, dict) or state.get('type') == 'notLoaded':
        return None
    status, color = STATES.get(str(state.get('type')), ('状态未知', '#8b8d98'))
    flags = state.get('activeFlags')
    if isinstance(flags, list) and any(f in ('waitingOnApproval', 'waitingOnUserInput') for f in flags):
        status, color = '等确认', '#e5484d'
    parent = thread.get('parentThreadId')
    if not parent and isinstance(source, dict):
        sub = source.get('subAgent') or source.get('subagent') or {}
        spawn = sub.get('thread_spawn') if isinstance(sub, dict) else None
        parent = spawn.get('parent_thread_id') if isinstance(spawn, dict) else None
    if not isinstance(parent, str) or not UUID.fullmatch(parent):
        parent = None
    name = thread.get('name') or thread.get('agentNickname') or thread.get('preview') or 'Codex'
    return dict(id='codex:' + sid, sid=sid, agent='codex', source='desktop', readonly=True,
                name=str(name)[:160], cwd=thread.get('cwd') if isinstance(thread.get('cwd'), str) else '', status=status, color=color,
                updated_at=thread.get('updatedAt') if type(thread.get('updatedAt')) in (int, float) else None,
                transcript=path, originator=origin(path), parent_thread_id=parent, thread_source=source, **capabilities(thread))


def discover():
    key, now = rpc.socket_path(), time.monotonic()
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and now - cached[0] < TTL:
            return copy.deepcopy(cached[1])
        threads = rpc.loaded()
        result = [p for t in threads or [] if isinstance(t, dict) and (p := convert(t))]
        _CACHE.clear()
        _CACHE[key] = (time.monotonic(), result)
        return copy.deepcopy(result)


def merge(panes, groups):
    """sid 去重优先保留可操作的 herdr；目录仅用来选显示分组，不推断父子。"""
    known = {(p.get('agent_session') or {}).get('value'): p for p in panes if p.get('agent') == 'codex'}
    by_id = {p['id']: p for _, ps in groups for p in ps}
    spaces = {p['id']: name for name, ps in groups for p in ps}
    found = discover()
    # 终端（codex CLI/TUI）开的线程，herdr 里已没有 pane 在跑它 → 后台服务不卸载也不显示；子任务跟随父线程
    gone = {d['sid'] for d in found if d.get('originator') in TERMINAL and d['sid'] not in known}
    for desktop in found:
        if desktop['sid'] in known:
            raw = known[desktop['sid']]
            raw['parent_thread_id'] = desktop.get('parent_thread_id')
            raw['thread_source'] = desktop.get('thread_source')
            if raw['pane_id'] in by_id:
                by_id[raw['pane_id']]['transcript'] = desktop['transcript']
            continue
        if desktop['sid'] in gone or desktop.get('parent_thread_id') in gone:
            continue
        cwd = os.path.realpath(desktop['cwd']) if desktop['cwd'] else None
        neighbor = next((p for p in panes if p.get('cwd') and cwd == os.path.realpath(p['cwd'])
                         and p['pane_id'] in spaces), None)
        workspace = neighbor.get('workspace_id') if neighbor else 'codex-desktop'
        space = spaces[neighbor['pane_id']] if neighbor else 'Codex 桌面'
        raw = dict(desktop, pane_id=desktop['id'], workspace_id=workspace,
                   agent_session={'value': desktop['sid']})
        panes.append(raw)
        target = next((ps for name, ps in groups if name == space), None)
        if target is None:
            target = []
            groups.append((space, target))
        target.append(desktop)
        known[desktop['sid']] = raw
