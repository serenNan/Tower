"""会话原话授权（Mac 端）：hook 写一次性授权，enable 读取并消费。

只防误开，不防恶意：授权文件与 hook 在同一 OS 用户下，同身份进程理论上可伪造。
时间用墙钟秒（授权只在 Mac 本机比较；跨机比较由调用方换成「授权年龄」）。
"""
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

ENABLE_PHRASE = '打开分担'
DISABLE_PHRASE = '关闭分担'
TTL = 300
KEEP_SECONDS = 86400
AUDIT_MAX = 1024 * 1024
BLOCKERS = ('不', '别', '没', '吗', '?', '？', '怎么', '会不会')
HOSTS = ('claude', 'codex')


def grant_dir():
    override = os.environ.get('TOWER_REMOTE_TEST_GRANTS')
    return Path(override) if override else Path.home() / 'Library/Application Support/remote-test/grants'


def is_enable_phrase(text):
    """含口令且整句没有否定/疑问字眼才算（防「别打开分担」「说打开分担会怎样？」误触发）。"""
    return isinstance(text, str) and ENABLE_PHRASE in text and not any(w in text for w in BLOCKERS)


def _prepare():
    folder = grant_dir()
    folder.mkdir(parents=True, exist_ok=True)
    os.chmod(folder, 0o700)
    return folder


def _write(path, value):
    fd, temp = tempfile.mkstemp(prefix='.tmp-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(value, f, ensure_ascii=False)
        os.chmod(temp, 0o600)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _name(session_id):
    return 'grant-' + hashlib.sha256(str(session_id).encode('utf-8')).hexdigest()[:32] + '.json'


def _prune(folder, now):
    """删超过 1 天的授权和 .used（按文件修改时间），清理失败不影响落授权。"""
    for pattern in ('grant-*.json', 'grant-*.used'):
        for path in folder.glob(pattern):
            try:
                if path.stat().st_mtime < now - KEEP_SECONDS:
                    path.unlink()
            except OSError:
                continue


def record(host, session_id, prompt, now=None):
    now = time.time() if now is None else now
    folder = _prepare()
    _prune(folder, now)
    path = folder / _name(session_id)
    _write(path, {'host': host, 'session_id': str(session_id), 'created_at': now, 'expires_at': now + TTL,
                  'prompt_sha256': hashlib.sha256(prompt.encode('utf-8')).hexdigest(),
                  'prompt_excerpt': prompt[:120], 'nonce': os.urandom(8).hex()})
    audit('grant', host=host, session_prefix=str(session_id)[:8], prompt_excerpt=prompt[:120], now=now)
    return path


def record_if_phrase(host, session_id, prompt, now=None):
    if host not in HOSTS or not is_enable_phrase(prompt):
        return None
    return record(host, session_id or 'unknown', prompt, now)


def latest(now=None):
    """最新一枚未消费、未过期的授权；没有返回 None。不消费。"""
    now = time.time() if now is None else now
    best = None
    folder = grant_dir()
    for path in folder.glob('grant-*.json') if folder.is_dir() else []:
        try:
            data = json.loads(path.read_text('utf-8'))
            if data['expires_at'] >= now >= data['created_at'] - 1 and (
                    best is None or data['created_at'] > best['created_at']):
                best = {**data, 'path': str(path)}
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return best


def consume(grant, now=None):
    """把授权标记为已用（改名 .used）；已被用过或不存在返回 False。"""
    path = Path(grant['path'])
    try:
        path.rename(path.with_suffix('.used'))
    except OSError:
        return False
    audit('consume', host=grant['host'], session_prefix=grant['session_id'][:8], now=now)
    return True


def audit(event, now=None, **fields):
    path = _prepare() / 'audit.jsonl'
    try:
        if path.stat().st_size > AUDIT_MAX:
            os.replace(path, path.with_name('audit.jsonl.1'))  # 只留一份旧的
    except OSError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'at': time.time() if now is None else now, 'event': event, **fields},
                           ensure_ascii=False) + '\n')
