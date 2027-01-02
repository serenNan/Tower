"""pane 父子表的事务校验；只由 Store 写入口调用，不从镜像热路径写入。"""
import json
from datetime import datetime, timezone

FIELDS = ('pane', 'terminal_id', 'runtime', 'workspace_id', 'tab_id', 'session_id')


def anchor(peer):
    if not peer or not all(isinstance(peer.get(k), str) and peer[k]
                           for k in FIELDS if k != 'session_id'):
        raise ValueError('pane 缺少终端/工作区/tab 生命周期锚点')
    return {k: peer.get(k) for k in FIELDS}


def invalid_reason(row, peers):
    if row.get('invalid_reason'):
        return row['invalid_reason']
    try:
        for field in ('child_anchor', 'parent_anchor'):
            saved = json.loads(row[field])
            current = peers.get(saved['pane'])
            if not current:
                return '登记的一端已退出'
            for key, value in saved.items():
                if key == 'session_id' and field == 'child_anchor' and not value:
                    continue  # 启动中的子项后来出现 SID，不自动写 SID 关系表。
                if current.get(key) != value:
                    return '登记的生命周期锚点已变化'
    except (KeyError, TypeError, ValueError, AttributeError):
        return '登记锚点不可读'
    return ''


def records(db):
    return [dict(r) for r in db.execute('SELECT * FROM agent_pane_parents')]


def graph(db, peers):
    by_sid = {p['session_id']: p['pane'] for p in peers.values() if p.get('session_id')}
    edges = {by_sid[c]: by_sid[p] for c, p in db.execute(
        'SELECT child_session,parent_session FROM agent_parents') if c in by_sid and p in by_sid}
    for row in records(db):
        if not invalid_reason(row, peers):
            edges.setdefault(row['child_pane'], json.loads(row['parent_anchor'])['pane'])
    return edges


def check_cycle(edges, child, parent):
    node, seen = parent, {child}
    while True:
        if node in seen or len(seen) > 64:
            raise ValueError('父子关系会形成环')
        if node not in edges:
            return
        seen.add(node)
        node = edges[node]


def authorized(db, caller, parent_sid, peers, registrar=None):
    if caller in (parent_sid, registrar):
        return True
    by_sid = {p['session_id']: p['pane'] for p in peers.values() if p.get('session_id')}
    node, target = by_sid.get(parent_sid), by_sid.get(caller)
    edges, seen = graph(db, peers), set()
    while node is not None and node not in seen and len(seen) < 64:
        if node == target:
            return True
        seen.add(node)
        node = edges.get(node)
    return False


def _permission(db, caller, row, peers, allow_registrar=False):
    registrar = row['registered_by'] if allow_registrar else None
    if not authorized(db, caller, row['parent_session'], peers, registrar):
        raise PermissionError('调用方没有此 pane 关系的读取/清除权限')


def read(store, child=None, caller=None, peers=None):
    with store._db() as db:
        if child is None:
            return records(db)
        row = db.execute('SELECT * FROM agent_pane_parents WHERE child_pane=?', (child,)).fetchone()
        if row is None:
            return None
        row = dict(row)
        if caller is not None:
            _permission(db, caller, row, peers)
        return row


def set_edge(store, caller, child, parent_sid, live):
    peers = {p['pane']: p for p in live}
    parent = next((p for p in live if p.get('session_id') == parent_sid), None)
    if child not in peers or parent is None:
        raise ValueError('子 pane 或父 SID 不在当前发现结果中')
    ca, pa = anchor(peers[child]), anchor(parent)
    if (ca['workspace_id'], ca['tab_id']) != (pa['workspace_id'], pa['tab_id']):
        raise ValueError('父子须在同一工作区与 tab 登记')
    with store._db() as db:
        db.execute('BEGIN IMMEDIATE')
        if not authorized(db, caller, parent_sid, peers):
            raise PermissionError('调用方不是父会话或其有效显式祖先')
        existing = db.execute('SELECT * FROM agent_pane_parents WHERE child_pane=?', (child,)).fetchone()
        if existing:
            row = dict(existing)
            if row['parent_session'] != parent_sid or invalid_reason(row, peers):
                raise ValueError('已有 pane 归属或锚点失效；请先 clear_pane_parent')
            return row
        check_cycle(graph(db, peers), child, pa['pane'])
        db.execute('''INSERT INTO agent_pane_parents
            (child_pane,parent_session,child_anchor,parent_anchor,registered_by,updated_at,invalid_reason)
            VALUES(?,?,?,?,?,?,?)''', (child, parent_sid, json.dumps(ca), json.dumps(pa), caller,
                                      datetime.now(timezone.utc).isoformat(), ''))
        return dict(db.execute('SELECT * FROM agent_pane_parents WHERE child_pane=?', (child,)).fetchone())


def clear(store, caller, child, live):
    with store._db() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT * FROM agent_pane_parents WHERE child_pane=?', (child,)).fetchone()
        if row is None:
            return False
        _permission(db, caller, dict(row), {p['pane']: p for p in live}, allow_registrar=True)
        return db.execute('DELETE FROM agent_pane_parents WHERE child_pane=?', (child,)).rowcount > 0


def _backfill_child_sid(row, peers):
    """启动中登记（child_anchor.session_id 为空）后，子项出现真 SID 时回填到 child_anchor。"""
    if row.get('invalid_reason'):
        return None
    try:
        saved = json.loads(row['child_anchor'])
    except (KeyError, TypeError, ValueError):
        return None
    if not isinstance(saved, dict) or saved.get('session_id'):
        return None
    current = peers.get(saved.get('pane'))
    sid = current.get('session_id') if isinstance(current, dict) else None
    if not isinstance(sid, str) or not sid:
        return None
    return json.dumps({**saved, 'session_id': sid})


def invalidate(store, live):
    peers = {p['pane']: p for p in live}
    with store._db() as db:
        rows = records(db)
        need_write = any(
            (invalid_reason(row, peers) and not row['invalid_reason'])
            or (not invalid_reason(row, peers) and _backfill_child_sid(row, peers))
            for row in rows
        )
        if not need_write:
            return  # 每次发现都会走到这里，没有新失效或待回填 SID 就不取写锁
        db.execute('BEGIN IMMEDIATE')
        for row in records(db):
            reason = invalid_reason(row, peers)
            if reason and not row['invalid_reason']:
                db.execute('UPDATE agent_pane_parents SET invalid_reason=? WHERE child_pane=?',
                           (reason, row['child_pane']))
            elif not reason and not row['invalid_reason']:
                updated = _backfill_child_sid(row, peers)
                if updated:
                    db.execute('UPDATE agent_pane_parents SET child_anchor=? WHERE child_pane=?',
                               (updated, row['child_pane']))


def check_sid_edge(db, child_sid, parent_sid, live):
    by_sid = {p['session_id']: p['pane'] for p in live if p.get('session_id')}
    if child_sid in by_sid and parent_sid in by_sid:
        check_cycle(graph(db, {p['pane']: p for p in live}), by_sid[child_sid], by_sid[parent_sid])
