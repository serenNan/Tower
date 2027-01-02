"""只读 herdr 实况（脚本侧自己问，只用标准库：别的项目 cwd 下也能跑）。

只做只读事：某个 pane 的会话身份/是否还在、工作区里的 pane 列表。不改台账、不关窗口。
和 park_panes 的分工：那边判「停放前窗口是否还活着」，这边给停放/恢复脚本提供统一读取和会话 id 规范化。
"""
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path

from tower_app.features.web.core import fail_log

WS_RE = re.compile(r'w[A-Za-z0-9]+')
HUB_CHOICES = ('work', 'personal')
HUB_NAMES = {'work': '工作总管', 'personal': '个人总管'}
HUB_ALIASES = {'work': ('工作总管',), 'personal': ('个人总管', '想法总管')}


def msg_db_path():
    override = os.environ.get('TOWER_AGENT_MESSAGES_DB')
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[3] / '.local' / 'agent-messages.sqlite3'


def msg_db_rows(sql, params=()):
    """读消息库 -> 行列表；库不存在或读不了返回 None（不拿空当「没有上级」）。"""
    path = msg_db_path()
    if not path.exists():
        return None
    try:
        con = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, params)]
        finally:
            con.close()
    except sqlite3.Error:
        fail_log.note()
        return None


def herdr_bin():
    return os.environ.get('HERDR_BIN_PATH') or os.path.expanduser('~/.local/bin/herdr')


def session_id(value):
    """herdr 给的会话值规范化成会话 id：去目录、去 .jsonl、去时间戳前缀（各运行时命名不一）。"""
    text = str(value or '').strip().replace('\\', '/').rsplit('/', 1)[-1]
    if text.endswith('.jsonl'):
        text = text[:-6]
    return text.rsplit('_', 1)[-1] if '_' in text else text


def row_session(row):
    """窗口那一行里的会话 id；有的工具不上报：Codex 第一句话之前写在终端标题里，Agy 记在自己的对应表里，由接入插件认。"""
    from tower_app.features.sessions import ai
    row = row if isinstance(row, dict) else {}
    held = row.get('agent_session') if isinstance(row.get('agent_session'), dict) else {}
    agent = str(row.get('agent') or '')
    return session_id(held.get('value')) or str(ai.call(agent, 'title_sid', row) or ai.call(agent, 'live_sid', str(row.get('pane_id') or '')) or '')


def _run(*args, timeout=10):
    got = subprocess.run([herdr_bin(), *args], capture_output=True, text=True, timeout=timeout)
    if got.returncode:
        raise RuntimeError((got.stderr or got.stdout or 'herdr 失败').strip()[:300])
    try:
        result = json.loads(got.stdout or '{}').get('result')
    except ValueError:
        raise RuntimeError('herdr 返回的不是 JSON') from None
    if not isinstance(result, dict):
        raise RuntimeError('herdr 返回格式不明')
    return result


def panes(workspace='', timeout=10):
    """pane 列表；指定 workspace 就只问那个工作区（不指定时 herdr 只列当前工作区）。"""
    args = ['pane', 'list'] + (['--workspace', workspace] if workspace else [])
    got = _run(*args, timeout=timeout).get('panes')
    if not isinstance(got, list):
        raise RuntimeError('herdr pane 列表格式不明')
    return [p for p in got if isinstance(p, dict) and isinstance(p.get('pane_id'), str)]


def pane_agent(pane):
    """pane 里正在跑的会话 -> {runtime, session, cwd, terminal}；pane 不在或 herdr 异常返回 {}。"""
    ws = str(pane or '').split(':', 1)[0]
    if not WS_RE.fullmatch(ws):
        return {}
    try:
        rows = panes(ws)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return {}
    for row in rows:
        if row.get('pane_id') != pane:
            continue
        session = row.get('agent_session') if isinstance(row.get('agent_session'), dict) else {}
        return {'runtime': row.get('agent') or '', 'cwd': row.get('cwd') or '',
                'session': session_id(session.get('value')), 'status': row.get('agent_status') or '',
                'terminal': row.get('terminal_id') or ''}
    return {}


def pane_exists(pane):
    ws = str(pane or '').split(':', 1)[0]
    if not WS_RE.fullmatch(ws):
        return False
    try:
        return any(r.get('pane_id') == pane for r in panes(ws))
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return False
