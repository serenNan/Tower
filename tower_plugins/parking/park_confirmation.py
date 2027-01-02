"""对子会话已提交正文登记独立确认，所有确认和推进共享作业锁。"""
import hashlib
import time
from pathlib import Path

import tower_plugins.parking.park_auth as park_auth
import tower_plugins.parking.park_lock as park_lock
import tower_plugins.parking.park_store as ps


def submitted(meta, job, body):
    doc = job.get('doc') or {}
    digest = hashlib.sha256(body.encode()).hexdigest()
    expected = (meta['origin']['session'], meta['generation'], digest)
    actual = (doc.get('by'), doc.get('generation'), doc.get('body_sha256'))
    if job.get('receipt_version') != 2 or actual != expected:
        raise ValueError('缺有效子会话提交回执或正文哈希不符，须重新 submit')
    return digest


def verified(meta, job, body):
    digest = submitted(meta, job, body)
    receipt = job.get('confirmation') or {}
    user = meta.get('approval_kind') == 'user' and not meta['origin'].get('parent_session')
    by = 'user' if user else meta['origin'].get('parent_session')
    expected = (by, 'user' if user else 'manager', meta['generation'], digest)
    actual = tuple(receipt.get(k) for k in ('by', 'kind', 'generation', 'body_sha256'))
    if not by or actual != expected:
        raise ValueError('缺上级/用户对本代正文的确认回执')
    return digest


def confirm(park_id, generation, body_sha, *, user=False, session=''):
    try:
        with park_lock.operation(park_id):
            meta, body, _ = ps.load(park_id)
            job = ps.read_job(park_id)
            if str(generation) != meta['generation']:
                raise ValueError('停放代次不符')
            digest = submitted(meta, job, body)
            if digest != body_sha:
                raise ValueError('确认正文哈希不符')
            is_user = meta.get('approval_kind') == 'user' and not meta['origin'].get('parent_session')
            if user != is_user:
                raise ValueError('确认者不是本作业的上级')
            author = 'user' if user else park_auth.manager(meta, session)
            receipt = {'by': author, 'kind': 'user' if user else 'manager',
                       'generation': generation, 'body_sha256': digest}
            old = job.get('confirmation') or {}
            if all(old.get(k) == v for k, v in receipt.items()):
                return {'verdict': 'ok', 'idempotent': True}
            if meta.get('stage') not in ('check', 'doc', 'verify'):
                raise ValueError('已过确认阶段')
            job.update(confirmation=dict(receipt, confirmed_at=time.time()), reason='')
            ps.write_job(park_id, job)
            return {'verdict': 'ok'}
    except (OSError, ValueError) as exc:
        return {'verdict': 'refuse', 'reason': str(exc)}


def ready(park_id, generation, stage, doc_sha, session='', doc=''):
    try:
        with park_lock.operation(park_id):
            meta, body, path = ps.load(park_id)
            if stage != 'doc':
                raise ValueError('阶段不支持：ready 仅用于确认 doc')
            if doc and Path(doc).resolve() != path.resolve():
                raise ValueError('不是这条停放的交接文档')
            if hashlib.sha256(path.read_bytes()).hexdigest() != doc_sha:
                raise ValueError('交接文档哈希不符')
            return confirm(park_id, generation, hashlib.sha256(body.encode()).hexdigest(), session=session)
    except (OSError, ValueError) as exc:
        return {'verdict': 'refuse', 'reason': str(exc)}
