"""恢复一条已释放编号的停放线：真锁 → 绑代次 → 建新窗口（先登记）→ 分新号 → 起会话 → 等 ACK → 收尾。

为什么这几步必须在一个地方串起来：恢复代次必须**建新窗口之前**写进台账，否则迟到的旧请求
会被当成结果收尾；新窗口必须**分号之前**登记进台账，否则 add 失败就丢了已建出来的窗口（孤儿 pane）；
新号必须由 `tasks.py add --pane` 分（不是拿历史号），台账才会把它当活线；收尾必须等到**新会话自己**
在正文里回出这一次的 marker——身份存在不等于读过文档。任何一步失败都保号（恢复代次已绑）、
保文档、保已建窗口，可原地重试；重试复用登记过的窗口，不再开第二个。

整段恢复都在 `park_service.acquire` 的 job 锁里：同一 uuid 并发只允许一个在执行。

归属总管在自己的窗口里跑：`park_receipt_cli.py resume --park-id <uuid>`。
"""
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import tower_plugins.parking.park_ack as park_ack
import tower_plugins.parking.park_ledger as park_ledger
import tower_plugins.parking.park_receipt as rc
import tower_app.features.sessions.session_panes as panes
import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as ps
from tower_app.features.sessions.session_panes import NAME_RE, Refused  # 同一异常/正则只有一份，不做两套

SPACE_RE = re.compile(r'^w[A-Za-z0-9]+$')
SAFE = re.compile(r'(?!-)[\w./:@+=-]+')  # 进命令行的值：不许以 - 开头、不许空白
MISSING = ('', '未记录', '未配置')
_HERE = Path(__file__).resolve().parents[2]


def _tasks_py():
    local = _HERE / 'tower_app' / 'tasks.py'
    return local if local.is_file() else ps.repo_root() / 'tower_app' / 'tasks.py'


def _tasks(*argv, timeout=60):
    out = subprocess.run([sys.executable, str(_tasks_py()), *argv],
                         capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        raise Refused((out.stderr or out.stdout or 'tasks.py 失败').strip()[:400])
    return out.stdout


from tower_plugins.parking.park_resume_config import _agent_args, _doc_body, _released, _safe


def resume_park(park_id, resume_generation=''):
    """整条恢复闭环 -> {verdict, ...}。失败抛出前已绑代次/已建窗口一律保留。"""
    holder = park_service.acquire(park_id)
    if holder is None:
        raise Refused('这条恢复正在被另一个窗口处理（同一停放已有恢复在跑），不会重复开窗口')
    try:
        return _resume_locked(park_id, resume_generation)
    finally:
        park_service.release_lock(holder)


def _resume_locked(park_id, resume_generation):
    """锁内四步：核参数并绑代次 -> 备好一个窗口 -> 分新号 -> 起会话、等 ACK、收尾。"""
    if ps.read_job(park_id).get('deleting'):
        raise Refused('停放正在删除，不能恢复')
    numberless = ps.load(park_id)[0]['task'].get('numberless')
    restored = (ps.read_job(park_id).get('restored') if numberless else park_ledger.restored_of(park_id))
    if restored:
        return {'verdict': 'ok', 'idempotent': True, 'restored': restored}
    ctx = _claim(_context(park_id, resume_generation))
    ctx = _assign(_window(ctx))
    return _launch(ctx)


def _context(park_id, resume_generation):
    """读台账与文档、校验能不能起、算出这次唯一的 marker（还没动台账、没建窗口）。"""
    rec, meta = _released(park_id)
    numberless = meta['task'].get('numberless')
    if numberless:
        job = ps.read_job(park_id)
        if job.get('status') not in ('parked', 'resuming', 'awaiting_ack', 'resume_failed'):
            raise Refused('无编号会话尚未停放完成')
        rec = dict(meta['task'], resume=job.get('resume') or {})
    if rec is None:
        raise Refused(f'台账里没有停放标识 {park_id} 的已释放记录（还没停放完，或编号未释放）')
    origin = meta.get('origin') or {}
    space = str(rec.get('space') or '')
    if not space.strip():
        space = str(meta['task'].get('space') or '')
    cwd = str(origin.get('cwd') or '')
    if not SPACE_RE.fullmatch(space):
        raise Refused(f'台账里的 space 无效（{space!r}），判不了开在哪')
    if not cwd or not os.path.isdir(cwd):
        raise Refused(f'原目录已不存在：{cwd or "未记录"}')
    # 参数校验放在建窗口之前：起不来的会话不许先占一个 pane
    tail = _agent_args(origin)
    bound = str((rec.get('resume') or {}).get('generation') or '')
    if bound and not resume_generation:
        resume_generation = bound  # 重试沿用台账已绑的代次
    rgen = str(resume_generation or 'rgen-' + uuid.uuid4().hex)
    job = ps.read_job(park_id)
    body_sha = park_ack.body_sha(_doc_body(park_id))
    marker = park_ack.make(rgen, body_sha,
                           str((job.get('resume') or {}).get('nonce') or uuid.uuid4().hex[:8]))
    return {'park_id': park_id, 'rec': rec, 'meta': meta, 'space': space, 'cwd': cwd,
            'tail': tail, 'runtime': str(origin.get('runtime') or ''),
            'gen': str(meta.get('generation') or ''), 'rgen': rgen,
            'body_sha': body_sha, 'marker': marker}


def _claim(ctx):
    """建新窗口之前先绑代次 + 存本次唯一 marker（正文已定稿，不许追加末行改它）。"""
    park_id, rgen = ctx['park_id'], ctx['rgen']
    if ctx['meta']['task'].get('numberless'):
        job = ps.read_job(park_id)
        held = job.get('resume') or {}
        if held.get('generation') and held['generation'] != rgen:
            raise Refused('已有恢复代次，不能另起恢复')
        held.update(generation=rgen, marker=ctx['marker'], body_sha256=ctx['body_sha'])
        park_service.mark(park_id, resume=held, status='resuming')
        return {**ctx, 'rec': dict(ctx['rec'], resume=held)}
    _tasks('park-resume-claim', '--park-id', park_id, '--generation', ctx['gen'],
           '--resume-generation', rgen, '--marker', ctx['marker'],
           '--body-sha256', ctx['body_sha'])
    return {**ctx, 'rec': park_ledger.released(park_id) or ctx['rec']}


def _window(ctx):
    """上次恢复已登记过窗口就复用（在活才算）；否则新建并**立刻**登记进台账，add 失败也不丢窗口。"""
    rec, space, park_id = ctx['rec'], ctx['space'], ctx['park_id']
    pane = _reuse_pane(rec, space)
    if pane:
        return {**ctx, 'pane': pane}
    title = str(rec.get('title') or ctx['meta'].get('task', {}).get('title') or '')
    prefix = f"#{rec['task_id']} " if rec.get('task_id') is not None else ''
    pane = _new_pane(space, ctx['cwd'], prefix + title)
    if ctx['meta']['task'].get('numberless'):
        park_service.mark(park_id, resume=dict(ps.read_job(park_id)['resume'], created_pane=pane))
    else:
        _tasks('park-resume-pane', '--park-id', park_id, '--resume-generation', ctx['rgen'],
               '--new-pane', pane)
    return {**ctx, 'pane': pane}


def _assign(ctx):
    """新号由 tasks.py add --pane 分（不拿历史号）；已分过就沿用，不重复开线。"""
    rec, pane = ctx['rec'], ctx['pane']
    if ctx['meta']['task'].get('numberless'):
        return {**ctx, 'task_id': None}
    tid = (park_ledger.resume_of(ctx['park_id']) or {}).get('created_task')
    if tid:
        return {**ctx, 'task_id': tid}
    if not ctx.get('runtime'):
        raise Refused('停放记录缺少运行时，无法分号')
    argv = ['add', '--title', str(rec.get('title') or ctx['meta'].get('task', {}).get('title') or ''),
            '--hub', str(rec.get('hub') or 'work'), '--space', ctx['space'], '--pane', pane,
            '--runtime', ctx['runtime']]
    for key, flag in (('company', '--company'), ('cat', '--cat')):
        if str(rec.get(key) or ''):
            argv += [flag, str(rec[key])]
    tid = json.loads(_tasks(*argv) or '{}').get('id')
    if tid is None:
        raise Refused('新号没分出来（tasks.py add 没有返回 id），编号与窗口已登记，可原地重试')
    _tasks('park-resume-created', '--park-id', ctx['park_id'], '--resume-generation', ctx['rgen'],
           '--new-pane', pane, '--task', str(tid))
    return {**ctx, 'task_id': tid}


def _launch(ctx):
    """按原模型/档位/角色起会话，等它自己回出这次 marker，四项都对上才写 restored。"""
    rec, pane, tid, park_id = ctx['rec'], ctx['pane'], ctx['task_id'], ctx['park_id']
    name = NAME_RE.fullmatch(str(rec.get('agent') or '')) and str(rec['agent']) or ''
    _start(pane, ctx['runtime'], ctx['tail'], name)
    doc = ps.record_dir(park_id) / ps.DOC_NAME
    original = f'#{rec["task_id"]}' if rec.get('task_id') is not None else '无编号'
    current = f'#{tid}' if tid is not None else '无编号'
    _prompt(pane, f'你在接手一条停放的线（原 {original}，现 {current}）。'
                  f'先读 {doc} 这份交接。{park_ack.prompt_line(ctx["marker"])}')
    park_service.mark(park_id, status='awaiting_ack',
                      ack={'marker': ctx['marker'], 'pane': pane, 'task_id': tid, 'at': _now()})
    session = _session_of(pane)
    if not park_ack.wait_ack(_transcript_of(session, pane), ctx['marker']):
        raise Refused(f'等了 {int(park_ack.wait_ack_timeout())} 秒没等到新会话的读文档 ACK'
                      f'（{ctx["marker"]}）；新窗口 {pane}（{current}）已保留，可原地重试')
    got = rc.accept(park_id, ctx['gen'], ctx['rgen'], pane, session, tid, str(doc),
                    rc.sha256_file(doc), pane_exists=_pane_known, pane_session=_session_of,
                    task_of=None if ctx['meta']['task'].get('numberless') else _task_of, ledger_resume=ctx['rgen'])
    if got.get('verdict') != 'ok':
        raise Refused('恢复回执没收下：' + str(got.get('reason') or ''))
    if not ctx['meta']['task'].get('numberless'):
        _tasks('park-resolved', '--park-id', park_id, '--resume-generation', ctx['rgen'],
               '--new-pane', pane, '--new-session', session, '--task', str(tid))
    park_service.mark(park_id, status='restored', ack={'marker': ctx['marker'], 'at': _now()},
                      restored={'task_id': tid, 'pane': pane, 'session': session,
                                'resume_generation': ctx['rgen']})
    return {'verdict': 'ok', 'park_id': park_id, 'task_id': tid, 'pane': pane,
            'session': session, 'resume_generation': ctx['rgen'], 'marker': ctx['marker'],
            'url': f'/s/{pane}', 'doc': str(doc)}


def _now():
    import datetime
    return datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S')


def _task_of(task_id):
    try:
        return json.loads(_tasks('get', str(task_id)) or '{}')
    except (Refused, ValueError):
        return None


# ---- 窗口动作（真建 tab / 起会话 / 认身份）在 park_resume_panes；这里转发，保持既有调用与 patch 点 ----
def _new_pane(space, cwd, label):
    return panes.new_pane(space, cwd, label)


def _start(pane, runtime, tail, name):
    return panes.start(pane, runtime, tail, name)


def _prompt(pane, text, timeout=30):
    return panes.prompt(pane, text, timeout=timeout)


def _session_of(pane):
    return panes.session_of(pane)


def _reuse_pane(rec, space):
    return panes.reuse_pane(rec, space)


def _transcript_of(session, pane):
    return panes.transcript_of(session, pane)


def _pane_known(pane):
    return panes.pane_known(pane)
