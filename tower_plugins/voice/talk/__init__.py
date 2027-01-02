"""语音操作的共用边界：调用时解析配置，不记录消息正文。"""
import contextvars
import functools
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path

from tower_app import local_config
from tower_app.features.web.core.mirror_session_id import PANE_RE

ROOT = Path(__file__).resolve().parents[3]
_run = contextvars.ContextVar('voice_run', default='')


def operation(func):
    @functools.wraps(func)
    def wrapped(*args, **kwargs):
        token = _run.set(_run.get() or uuid.uuid4().hex[:12])
        try:
            return func(*args, **kwargs)
        finally:
            _run.reset(token)
    return wrapped


def log(step, code):
    folder = Path(os.getenv('TOWER_LOG_DIR') or ROOT/'.local')
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/'voice-assistant.log'
    if path.exists() and path.stat().st_size > 5_000_000:
        path.replace(path.with_suffix('.log.1'))
    with path.open('a', encoding='utf-8') as stream:
        print(time.strftime('%F %T'), _run.get() or uuid.uuid4().hex[:12], step, 'rc=', code, file=stream)


def windows_at(key):
    """Windows 那台怎么连。只有正式那份 Tower 才连：worktree 里的预览、试验再起一份会占满显存，用户说话就没人应。环境变量明写了的照用。"""
    if key in os.environ:
        return os.environ[key]
    return '' if '/.claude/worktrees/' in f'{ROOT}/' else local_config.get(key) or ''


def command(*args):
    step = ' '.join(args[:3])
    attempts = 5 if args[:3] == ('herdr', 'agent', 'start') else 1
    try:
        timeout = 45 if args[1:3] == ('agent', 'start') else 10
        proc = None
        for attempt in range(attempts):
            proc = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
            if not proc.returncode:
                break
            match = re.search(r'"code"\s*:\s*"([a-z_]{1,48})"', proc.stderr or '')
            code = match[1] if match else ''
            if code == 'agent_pane_busy' and attempt + 1 < attempts:
                log(step+' agent_pane_busy_retry', proc.returncode)
                time.sleep(0.5)
                continue
            log(step+' '+(code or '命令失败，请检查窗口状态'), proc.returncode)
            raise RuntimeError('会话操作失败，请检查窗口状态')
        data = json.loads(proc.stdout)
        result = data.get('result', data) if isinstance(data, dict) else None
        if not isinstance(result, dict) or data.get('error') or data.get('ok') is False:
            raise ValueError()
        log(step, 0)
        return result
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        log(step+' '+type(error).__name__, -1)
        raise RuntimeError('会话操作结果未知，请先核实，勿重复操作') from error


def panes():
    rows = command('herdr', 'pane', 'list').get('panes')
    if (not isinstance(rows, list) or not all(isinstance(row, dict) and
            re.fullmatch(PANE_RE, str(row.get('pane_id'))) for row in rows)
            or len({row['pane_id'] for row in rows}) != len(rows)):
        raise RuntimeError('无法核实活跃会话')
    return rows


def hubs():
    """每个窗口归工作还是个人：直接用看板的最终归属（含跟随上级会话），和首页页签一致；拿不到就报错，不猜。"""
    import tower_app.features.web.chat.mirror_sessions as mirror_sessions
    groups = mirror_sessions.sessions()
    if groups is None:
        raise RuntimeError('无法核实会话归属')
    found = {}
    for _, rows in groups:
        found.update({card.get('id'): card.get('hub') for row in rows for card in row.get('codex') or []})
    for _, rows in groups:
        found.update({row.get('id'): row.get('hub') for row in rows})
    return found


def sid(row):
    session = row.get('agent_session')
    got = (session.get('value') if isinstance(session, dict) else None) or row.get('session_id') or ''
    if got:
        return got
    from tower_app.features.sessions import ai
    return ai.call(row, 'live_sid', row.get('pane_id')) or ''
