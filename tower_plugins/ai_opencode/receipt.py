"""OpenCode 首条任务书的只读应用回执，绝不从最近会话猜 pane 归属。"""
import json, os, sqlite3
from contextlib import closing

from tower_app.features.web.core import fail_log
from tower_plugins.ai_opencode.records import SID, _root


def database():
    return (_root('data') / 'opencode.db').resolve()


def _object(raw):
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError('invalid message object')
    return value


def _first_user(connection, sid, started_ms):
    rows = connection.execute('SELECT id,time_created,data FROM message WHERE session_id=? '
                              'ORDER BY time_created,id', (sid,))
    for mid, created, raw in rows:
        if _object(raw).get('role') != 'user':
            continue
        if not isinstance(created, int) or created < started_ms:
            return None
        texts = []
        parts = connection.execute('SELECT data FROM part WHERE session_id=? AND message_id=? '
                                   'ORDER BY time_created,id', (sid, mid))
        for (data,) in parts:
            part = _object(data)
            if part.get('type') != 'text' or part.get('synthetic') or part.get('ignored'):
                continue
            text = part.get('text')
            if not isinstance(text, str):
                return None
            texts.append(text)
        return '\n'.join(texts) if texts else None
    return None


def accepted(record, prompt, run):
    """返回经 Herdr 与本次新根 session 双重核实的 sid；未知/错误返回 None。"""
    pane = record.get('pane')
    if not pane:
        return None
    try:
        agent = run('agent', 'get', pane, timeout=2).get('agent')
        if not isinstance(agent, dict) or (agent.get('pane_id'), agent.get('agent'), agent.get('name')) != (
                pane, 'opencode', record['name']):
            return None
        session = agent.get('agent_session')
        sid = session.get('value') if isinstance(session, dict) else None
        if not isinstance(sid, str) or not SID.fullmatch(sid):
            return None
        with closing(sqlite3.connect(database().as_uri() + '?mode=ro', uri=True, timeout=0.1)) as c:
            c.execute('PRAGMA query_only=ON')
            c.execute('BEGIN')
            rows = c.execute('SELECT parent_id,directory,time_created FROM session WHERE id=?', (sid,)).fetchall()
            if len(rows) != 1:
                return None
            parent, directory, created = rows[0]
            if parent is not None or not isinstance(directory, str) or not os.path.isabs(directory):
                return None
            if os.path.realpath(directory) != record['cwd'] or not isinstance(created, int) or created < record['started_ms']:
                return None
            return sid if _first_user(c, sid, record['started_ms']) == prompt else None
    except (OSError, RuntimeError, sqlite3.Error, ValueError, TypeError, KeyError, AttributeError):
        fail_log.note()
        return None
