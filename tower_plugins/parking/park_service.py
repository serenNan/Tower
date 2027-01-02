"""停放作业编排：阶段机（check→doc→verify→prepare→close→release→parked）+ 并发锁 + 重启标中断。

一条作业只由 steps 里的六个函数驱动，编排层不做业务判断：谁失败就停在谁那儿，保号保文档，
可原地重试；进程重启时把「跑到一半」的作业标 interrupted，绝不自动重跑（重跑可能重复关窗/重复释放编号）。
"""
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import tower_app.features.sessions.session_evidence as park_evidence
import tower_plugins.parking.park_route as park_route
import tower_plugins.parking.park_store as ps

_HERE = Path(__file__).resolve().parents[2] / 'skills/central-hub/scripts'
request_args = park_route.request_args

STAGES = ('check', 'doc', 'verify', 'prepare', 'close_verified', 'release', 'parked')
# 执行顺序 -> 失败后停在的阶段（close 失败停 close_verified：窗口没确认关，号不能放）
ORDER = (('check', 'check'), ('doc', 'doc'), ('verify', 'verify'), ('prepare', 'prepare'),
         ('close', 'close_verified'), ('release', 'release'), ('done', 'parked'))
STATUS_OF_FAILURE = {'close': 'awaiting_close', 'release': 'closing'}


class StepFailed(Exception):
    pass


def _now():
    return datetime.now().isoformat(timespec='seconds')


def lock_path(park_id):
    """锁文件独立于台账：锁 tasks.json 会让台账自己写不进去。"""
    return ps.jobs_root() / f'{park_id}.lock'


from tower_plugins.parking.park_lock import acquire, release_lock


def _job(park_id, **patch):
    job = ps.read_job(park_id)
    job.update(patch)
    ps.write_job(park_id, job)
    return job


def _stage_index(stage):
    names = [s for s, _ in ORDER]
    stage = {'close_verified': 'close', 'parked': 'done'}.get(stage, stage)
    return names.index(stage) if stage in names else 0


def run(park_id, steps, now=None):
    """持作业锁推进；中断不自动重跑，显式续放由 park_chain 重新核证。"""
    now = now or (lambda: '')
    holder = acquire(park_id)
    if holder is None:
        return {'status': 'busy', 'stage': '', 'reason': '这条停放正在被处理'}
    try:
        try:
            job = ps.read_job(park_id)
        except ValueError:
            # 作业文件读不出 prepared/closed：以台账为准判保号（没有保号就不撤），收口成
            # failed + abandoned 才可删除/可重新停放；只说「可删除」而台账还保着号就是骗人。
            import tower_plugins.parking.park_recover as park_recover
            job = park_recover.corrupt(park_id)
            ps.write_job(park_id, job)
        if job.get('status') in ('parked', 'interrupted'):
            return job
        if job.get('status') == 'failed' and job.get('abandoned'):
            # 重启收口的作业：显式确认重试会先把状态改成 confirming，这里只拦「没人管却重跑一遍」
            return job
        if job.get('deleting'):
            return {'status': 'failed', 'reason': '正在删除'}
        return _run_locked(park_id, job, steps, now)
    finally:
        release_lock(holder)


def _run_locked(park_id, job, steps, now):
    start = _stage_index(str(job.get('stage') or 'check'))
    if start <= _stage_index('doc') and (job.get('doc') or {}).get('sha256'):
        start = _stage_index('verify')  # 已提交不重复注入提示词
    if job.get('status') in STATUS_OF_FAILURE.values():
        start = max(start, _stage_index(str(job.get('failed_at') or 'check')))
    for name, stage in ORDER[start:]:
        if name == 'done':
            _job(park_id, stage='parked', status='parked', at=now())
            ps.set_stage(park_id, 'parked')
            return {'status': 'parked', 'stage': 'parked'}
        _job(park_id, stage=stage, status='running', at=now(), failed_at='', reason='')
        ps.set_stage(park_id, stage)
        try:
            got = steps[name](park_id)
        except StepFailed as exc:
            return _failed(park_id, name, stage, exc, now)
        if isinstance(got, dict) and got.get('deferred'):
            _job(park_id, stage=stage, status='awaiting_manager', at=now(), failed_at='',
                 waiting_for=got.get('waiting_for', 'manager'), reason=got.get('reason', ''))
            return {'status': 'awaiting_manager', 'stage': stage, 'deferred': name}
        _job(park_id, stage=stage, status='running', at=now(), failed_at='', reason='')
    return {'status': 'parked', 'stage': 'parked'}


def _failed(park_id, name, stage, exc, now):
    import tower_plugins.parking.park_rollback as park_rollback
    park_rollback.unprepare(park_id)
    job = ps.read_job(park_id)
    compensated = name == 'close' and job.get('prepared') is False and not job.get('closed')
    failed = 'failed' if compensated else STATUS_OF_FAILURE.get(name, 'failed')
    if compensated:
        stage = 'verify'
    _job(park_id, stage=stage, status=failed, failed_at=name, reason=str(exc),
         at=now(), retry={'from': name, 'at': now()})
    return {'status': failed, 'stage': stage, 'failed_at': name, 'reason': str(exc)}


def recover(stage=''):
    """进程启动时把在途作业收口；规则与出口见 park_recover。"""
    import tower_plugins.parking.park_recover as park_recover
    return park_recover.recover(stage)


def _safe(row):
    """给页面的行：脱敏（去 nonce / 哈希 / 内部字段），字段固定。"""
    task = row.get('task') if isinstance(row.get('task'), dict) else {}
    origin = row.get('origin') if isinstance(row.get('origin'), dict) else {}
    job = ps.read_job(row['id'])
    restored = job.get('restored') if isinstance(job.get('restored'), dict) else None
    out = {
        'park_id': row['id'], 'task_id': task.get('id'), 'title': str(task.get('title') or ''),
        'hub': str(task.get('hub') or ''), 'space': str(task.get('space') or ''),
        'company': str(task.get('company') or ''), 'cat': str(task.get('cat') or ''),
        'stage': str(row.get('stage') or ''), 'status': str(job.get('status') or 'draft'),
        'reason': str(job.get('reason') or ''), 'waiting_for': str(job.get('waiting_for') or ''),
        'created': str(row.get('created') or ''), 'updated': str(job.get('at') or row.get('created') or ''),
        'doc': f'{row["id"]}/handover.md', 'origin_pane': str(origin.get('pane') or ''),
        # 纯文本原样给：恢复要按原模型/档位起会话，页面也要能看见；转义统一由 UI 做，后端不预 escape
        'runtime': str(origin.get('runtime') or ''), 'model': str(origin.get('model') or ''),
        'effort': str(origin.get('effort') or ''), 'role': str(origin.get('role') or ''),
    }
    if row.get('approval_kind') == 'user' and not origin.get('parent_session'):
        out.update(approval_kind='user', approval_note=str(row.get('approval_note') or ''),
                   generation=row['generation'],
                   body_sha256=(job.get('doc') or {}).get('body_sha256', ''),
                   can_confirm=bool((job.get('doc') or {}).get('body_sha256')) and
                   (job.get('status') in ('awaiting_manager', 'awaiting_close', 'failed') or
                    job.get('closed') and not job.get('released') and job.get('status') in ('closing', 'interrupted', 'awaiting_close')))
    elif origin.get('parent_session') and job.get('status') == 'awaiting_close' and (job.get('doc') or {}).get('body_sha256'):
        from tower_plugins.parking.park_submit import continue_command
        out['continue_command'] = continue_command(row['id'], row['generation'], job['doc']['body_sha256'])
    import tower_plugins.parking.park_delete as park_delete
    try:
        park_delete.deletable(job)
        out['can_delete'] = True
    except ValueError:
        out['can_delete'] = False
    if restored:
        out['restored'] = {'task_id': restored.get('task_id'), 'pane': str(restored.get('pane') or ''),
                           'session': str(restored.get('session') or ''),
                           'new_url': f'/s/{restored["pane"]}' if restored.get('pane') else ''}
    return out


def _status_row(row):
    """先探锁再核档，目录原子写入窗口不能被误判为坏档。"""
    park_id = row['id']
    pane = str((row.get('origin') or {}).get('pane') or '')  # 忙和坏档也要认得出是谁的，休眠守卫靠它拦
    holder = None
    try:
        holder = acquire(park_id, reentrant=True)
        if holder is None:
            task = row.get('task') or {}
            return {'park_id': park_id, 'status': 'busy', 'reason': '正在处理',
                    'origin_pane': pane,
                    'title': str(task.get('title') or ''), 'task_id': task.get('id'),
                    'can_confirm': False, 'can_delete': False}
        import tower_plugins.parking.park_wait as park_wait
        # list_all 的 error/元信息可能来自刚结束的原子写入；锁内重新读取。
        current = ps.load(park_id)[0]
        if not ps.read_job(park_id).get('deleting'):
            park_wait.expire(park_id)
        return _safe(current)
    except (OSError, ValueError) as exc:
        return {'park_id': park_id, 'status': 'broken', 'reason': str(exc), 'origin_pane': pane}
    finally:
        release_lock(holder)


def list_status(pane=None):
    """给 /parking 与状态路由的行：锁忙显示处理中，真坏档单行降级。给了 pane 就只看这个会话的。"""
    return [_status_row(row) for row in (ps.list_all() if pane is None else ps.list_of(pane))]


def status_of(park_id):
    for row in list_status():
        if row.get('park_id') == str(park_id):
            return row
    return None


def eligible(record):
    """能不能停 -> {pane, eligible, status, reason}，能停时另有 notice（停之前要提示的话）；不能停也要给出原因，不隐藏按钮。"""
    record = record or {}
    pane = str(record.get('pane') or '')
    verdict = park_evidence.check(record)
    if verdict['verdict'] == 'ok':
        return {'pane': pane, 'eligible': True, 'status': 'idle', 'reason': '',
                'notice': verdict.get('notice', '')}
    status = 'unsupported' if '不支持' in verdict.get('reason', '') else 'running'
    return {'pane': pane, 'eligible': False, 'status': status, 'reason': verdict.get('reason', '')}


def mark(park_id, patch=None, **fields):
    """把作业文件的字段改一改（只动作业文件，台账不在这里写）。"""
    job = ps.read_job(park_id)
    job.update(patch or {})
    job.update(fields)
    ps.write_job(park_id, job)
    return job


# 可注入的消息发送口：None = 走既有 notify_send 子进程；测试或自定义环境可换成内存实现，
# 这样 notify_parent 仍是真实逻辑（不 patch 它本身），但绝不真的发给线上上级。
TRANSPORT = None


def _default_transport(payload):
    """真发一条消息：走既有的 notify_send 子进程（JSON stdin），不在这里另造一套发送。"""
    if TRANSPORT is not None:
        return TRANSPORT(payload)
    got = subprocess.run([sys.executable, str(_HERE / 'agent_message_notify_send.py')],
                         input=json.dumps(payload, ensure_ascii=False, sort_keys=True),
                         capture_output=True, text=True, timeout=60)
    if got.returncode:
        raise RuntimeError((got.stdout or got.stderr or '消息没发出去').strip()[:300])
    return json.loads(got.stdout or '{}')


def notify_parent(park_id, meta=None, transport=None, doc=''):
    """旧代发已下线；由来源会话按固定提示词报告，本入口只返回归属。"""
    meta = meta or ps.load(park_id)[0]
    return str((meta.get('origin') or {}).get('parent_session') or '')


def create(record, body=''):
    """开一条停放作业：把调用方给的平铺记录拆成 meta 的四段，写记录与作业文件，返回 (park_id, path)。"""
    r = dict(record)
    meta = {
        'schema': 1, 'receipt_version': 2, 'approval_kind': r.get('approval_kind') or 'manager', 'id': str(r['id']), 'created': str(r.get('created') or ''),
        'approval_note': str(r.get('approval_note') or ''),
        'stage': str(r.get('stage') or 'check'), 'generation': str(r.get('generation') or ''),
        'task': dict(r.get('task') or {}),
        'origin': dict(r.get('origin') or {k: r.get(k) for k in (
            'pane', 'session', 'runtime', 'model', 'effort', 'role', 'cwd', 'branch', 'worktree',
            'provider', 'profile', 'terminal_id', 'workspace_id', 'tab_id',
            'parent_pane', 'parent_session', 'parent_runtime', 'transcript')}),
        'evidence': dict(r.get('evidence') or {'captured_at': str(r.get('created') or '')}),
    }
    meta['origin'].setdefault('role', '未配置')
    meta['origin'].setdefault('session', meta['origin'].get('pane') or '')
    meta['task'].setdefault('title', '')
    path = ps.write(meta, body or '交接正文尚未提交\n')
    ps.write_job(meta['id'], {'stage': meta['stage'], 'status': 'draft', 'receipt_version': 2, 'at': meta['created']})
    return meta['id'], path
