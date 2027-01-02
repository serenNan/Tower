"""子会话只交正文；元信息与回执由系统合成。"""
import hashlib
import os
import stat
import time
from pathlib import Path

import tower_plugins.parking.park_auth as park_auth
import tower_plugins.parking.park_lock as park_lock
import tower_plugins.parking.park_store as ps

MAX_BODY = 65536
PLACEHOLDERS = ('上级待定稿', '交接正文尚未提交', '<待填写>', '{{HANDOVER_BODY}}',
                'session-parking-meta')


def body_path(park_id):
    return ps.job_path(park_id).with_suffix('.body.md')


def read_body(park_id, filename):
    expected = body_path(park_id)
    supplied = Path(filename).absolute()
    if supplied != expected.absolute() or supplied.is_symlink():
        raise ValueError('正文必须是本作业的 body 文件，不能使用符号链接')
    fd = os.open(supplied, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('正文不是普通文件')
        raw = stream.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        raise ValueError('正文超过 64KB')
    text = raw.decode('utf-8')
    if not text.strip() or any(word in text for word in PLACEHOLDERS):
        raise ValueError('正文为空或包含占位/伪造元信息')
    return text.strip() + '\n'


def editable(meta, job):
    if meta.get('stage') not in ('check', 'doc', 'verify') or job.get('stage') not in ('check', 'doc', 'verify', None):
        raise ValueError('已过正文提交阶段，不接受改写')
    if job.get('status') in ('parked', 'restored', 'interrupted'):
        raise ValueError('当前作业状态不接受提交')


def submit(park_id, body_file, generation=''):
    try:
        with park_lock.operation(park_id):
            meta, _, doc = ps.load(park_id)
            job = ps.read_job(park_id)
            editable(meta, job)
            if generation and generation != meta['generation']:
                raise ValueError('停放代次不符')
            author = park_auth.source(meta)
            body = read_body(park_id, body_file)
            digest = hashlib.sha256(body.encode()).hexdigest()
            held = job.get('doc') or {}
            if (held.get('by'), held.get('generation'), held.get('body_sha256')) == (author, meta['generation'], digest):
                if ps.load(park_id)[1] == body:
                    got = {'verdict': 'ok', 'idempotent': True, 'body_sha256': digest, 'doc': str(doc),
                           'continue_command': continue_command(park_id, meta['generation'], digest)}
                    return _auto_confirm(park_id, digest, got)
            return _auto_confirm(park_id, digest, _write(meta, body, digest, author, job))
    except (OSError, ValueError) as exc:
        return {'verdict': 'refuse', 'reason': str(exc)}


def _auto_confirm(park_id, digest, got):
    """总管发起且发起人就是上级：会话交完就写确认回执（不再等人），随后由调用方锁外起 continue。

    回执的 by/kind 由 park_auto.receipt 按 verified 的期望给，不自造第三种；写不进去\（如已过确认阶段）
    就退回原来的等待确认流程，不当作已确认。
    """
    import tower_plugins.parking.park_auto as park_auto
    try:
        meta, _, _ = ps.load(park_id)
        job = ps.read_job(park_id)
        receipt = None if job.get('confirmation') else park_auto.receipt(meta)
        if receipt and meta.get('stage') in ('check', 'doc', 'verify'):
            job['confirmation'] = dict(receipt, generation=str(meta['generation']),
                                       body_sha256=digest, confirmed_at=time.time())
            ps.write_job(park_id, job)
            return dict(got, auto_confirmed=True, generation=str(meta['generation']))
    except (OSError, ValueError):
        pass
    return got


def receipt_cli():
    """park_receipt_cli.py 是外部入口，留在 skills/central-hub/scripts/；从仓库根拼（本文件在 features/sessions/parking 下）。"""
    return Path(__file__).resolve().parents[2] / 'skills/central-hub/scripts/park_receipt_cli.py'


def continue_command(park_id, generation, digest):
    import shlex
    import sys
    return shlex.join([sys.executable, str(receipt_cli()),
                      'continue', '--park-id', park_id, '--generation', generation,
                      '--body-sha256', digest])


def _write(meta, body, digest, author, job):
    park_id = meta['id']
    meta['receipt_version'] = 2
    path = ps.write(meta, body)
    job.pop('confirmation', None)
    job.update(receipt_version=2, doc={'by': author, 'generation': meta['generation'],
               'body_sha256': digest, 'submitted_at': time.time(),
               'sha256': hashlib.sha256(path.read_bytes()).hexdigest()},
               status='awaiting_manager', waiting_for='manager' if meta['origin'].get('parent_session') else 'user',
               confirmation_deadline=time.time() + 1800, reason='')
    ps.write_job(park_id, job)
    return {'verdict': 'ok', 'body_sha256': digest, 'doc': str(path),
            'continue_command': continue_command(park_id, meta['generation'], digest)}
