"""OpenCode 创建意图的持久预留；未知结果永不按缓存超时自动重建。"""
import fcntl, hashlib, json, math, os, re
from contextlib import contextmanager
from pathlib import Path

from tower_app.features.web.core import safe_save


def _directory():
    launch = Path(os.environ.get('TOWER_OPENCODE_LAUNCH_STATE') or
                  Path(__file__).resolve().parents[2] / '.local/opencode-state')
    return Path(os.environ.get('TOWER_OPENCODE_DELIVERY_STATE') or launch / 'attempts')


def fingerprint(data):
    identity = [data['workspace'], os.path.realpath(data['cwd']), data['prompt']]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()


def record_path(data):
    return (_directory() / (fingerprint(data) + '.json')).resolve()


def save(path, record):
    """先 fsync 再原子替换；调用方在外部副作用前完成此步骤。"""
    safe_save.write(path, json.dumps(record, ensure_ascii=False), sync=True)
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _load(path, key, data):
    if not path.exists():
        return None
    try:
        record = json.loads(path.read_text())
        valid = isinstance(record, dict) and record.get('fingerprint') == key
        valid = valid and record.get('state') in {'unknown', 'accepted', 'failed'}
        valid = valid and all(isinstance(record.get(k), str) for k in ('name','workspace','cwd'))
        valid = valid and isinstance(record.get('started_ms'), int)
        valid = valid and all(record.get(k) is None or isinstance(record[k], str) for k in ('pane','tab'))
        valid = valid and record.get('workspace') == data['workspace'] and record.get('cwd') == os.path.realpath(data['cwd'])
        if valid and record['state'] == 'failed':
            valid = record.get('failure_code') in {'workspace_not_found', 'invalid_env'}
            valid = valid and record.get('pane') is None and record.get('tab') is None
        if valid and record['state'] == 'accepted':
            stamp, sid = record.get('accepted_at'), record.get('session')
            valid = isinstance(stamp, (int,float)) and math.isfinite(stamp)
            valid = valid and isinstance(sid, str) and bool(re.fullmatch(r'ses_[A-Za-z0-9_]+', sid))
            valid = valid and all(isinstance(record.get(k), str) and record[k] for k in ('pane','tab','name'))
        if valid:
            return record
    except (ValueError, TypeError, KeyError):
        pass
    raise RuntimeError('原投递记录无法读取；请先核对原会话，未重新创建')


@contextmanager
def locked(data):
    folder, key = _directory().resolve(), fingerprint(data)
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / (key + '.json')
    with open(folder / (key + '.lock'), 'a', opener=lambda p, f: os.open(p, f, 0o600)) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield path, _load(path, key, data)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
