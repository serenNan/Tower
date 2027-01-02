"""pane 登记只读快照与有界生命周期失效锁存；镜像不建库/表、不写失效。"""
import json
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import quote
from tower_app.features.web.core import fail_log

TTL, MAX_ROWS = 2.0, 2048
_CACHE, _INVALID = {}, {}
_LOCK = threading.Lock()


def clear_cache():
    with _LOCK:
        _CACHE.clear()
        _INVALID.clear()


def _query(path):
    if not Path(path).is_file():
        return {}
    uri = 'file:' + quote(str(Path(path).resolve()), safe='/') + '?mode=ro'
    try:
        db = sqlite3.connect(uri, uri=True, timeout=0.02)
        try:
            db.row_factory = sqlite3.Row
            rows = db.execute('SELECT * FROM agent_pane_parents LIMIT ?', (MAX_ROWS + 1,)).fetchall()
            return {r['child_pane']: dict(r) for r in rows} if len(rows) <= MAX_ROWS else None
        finally:
            db.close()
    except sqlite3.OperationalError as e:
        return {} if 'no such table' in str(e) else None
    except (sqlite3.Error, OSError):
        fail_log.note()
        return None


def load(path):
    key = str(path)
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and time.monotonic() - hit[0] < TTL:
            return hit[1]
    result = _query(path)
    with _LOCK:
        _CACHE[key] = time.monotonic(), result
        while len(_CACHE) > 8:
            old = next(iter(_CACHE)); _CACHE.pop(old)
            for k in [k for k in _INVALID if k[0] == old]:
                _INVALID.pop(k)
    return result


def _reason(record, rows):
    if record.get('invalid_reason'):
        return record['invalid_reason']
    try:
        for key in ('child_anchor', 'parent_anchor'):
            saved = json.loads(record[key])
            if not isinstance(saved, dict):
                return '登记锚点不可读'
            current = rows.get(saved['pane'])
            if current is None:
                return '登记的一端已退出'
            actual = {**current, 'pane': current['id'], 'session_id': current.get('sid'),
                      'runtime': current.get('agent')}
            for field, value in saved.items():
                if field == 'session_id' and key == 'child_anchor' and not value:
                    continue
                if actual.get(field) != value:
                    return '登记的生命周期锚点已变化'
    except (KeyError, TypeError, ValueError):
        return '登记锚点不可读'
    return ''


def evaluate(records, rows, path):
    """-> (有效 pane 边, 阻断原因)；登记版本/双端锚点共同限定锁存生命周期。"""
    if records is None:
        return {}, {pid: '归属登记读取失败' for pid in rows}
    active, blocked, namespace = {}, {}, str(path)
    with _LOCK:
        keys = {(namespace, child) for child in records}
        for key in [k for k in _INVALID if k[0] == namespace and k not in keys]:
            _INVALID.pop(key)
        for child, record in records.items():
            version = (record.get('updated_at'), record.get('child_anchor'), record.get('parent_anchor'))
            key = namespace, child
            prior = _INVALID.get(key)
            reason = prior[1] if prior and prior[0] == version else _reason(record, rows)
            if reason:
                if len(_INVALID) >= MAX_ROWS and key not in _INVALID:
                    return {}, {pid: '失效锁存容量已满，请清理旧登记' for pid in records}
                _INVALID[key] = version, reason
                blocked[child] = reason
            else:
                _INVALID.pop(key, None)
                active[child] = json.loads(record['parent_anchor'])['pane']
    return active, blocked
