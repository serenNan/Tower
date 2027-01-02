"""停放阶段机的真实执行器：verify / prepare / close / release 四步都接真台账与真 herdr。

为什么单独一个模块：最后两步（关窗、释放编号）必须在**被停放的窗口之外**跑，
窗口自己不能一边关自己一边写台账。所以页面/HTTP 那侧只推进到 doc（等真实上级定稿），
定稿之后由归属总管在自己的窗口里跑：

    python3 skills/central-hub/scripts/park_receipt_cli.py continue --park-id <uuid>

任何一步失败都抛 park_service.StepFailed：保号、保文档、可原地重试。
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import tower_app.features.sessions.session_evidence as park_evidence
import tower_app.features.sessions.session_live as park_live
import tower_plugins.parking.park_receipt as park_receipt
import tower_plugins.parking.park_service as park_service
import tower_plugins.parking.park_store as ps

PANE_RE = re.compile(r'^[A-Za-z0-9_]+:p[A-Za-z0-9]+$')
_HERE = Path(__file__).resolve().parents[2]  # 当前这份代码所在根（worktree 里就在 worktree）


def _tasks_py():
    """优先用当前这份代码里的 tasks.py：worktree 里跑时，主树的 tasks.py 还是旧版、没有 park-* 子命令。"""
    local = _HERE / 'tower_app' / 'tasks.py'
    return local if local.is_file() else ps.repo_root() / 'tower_app' / 'tasks.py'


class Refused(park_service.StepFailed):
    pass


def _tasks(*argv, timeout=60):
    out = subprocess.run([sys.executable, str(_tasks_py()), *argv],
                         capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        raise Refused((out.stderr or out.stdout or 'tasks.py 失败').strip()[:400])
    return out.stdout


def _herdr(*argv, timeout=30):
    herdr = os.environ.get('HERDR_BIN_PATH') or os.path.expanduser('~/.local/bin/herdr')
    out = subprocess.run([herdr, *argv], capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        raise Refused((out.stderr or out.stdout or 'herdr 失败').strip()[:400])
    return out.stdout


def _close_children(park_pane):
    """先收执行者再关主窗口：只认登记关系，任何一个还在干活就一个窗口也不关。

    顺序不能反：主窗口一关，组长就不在了，执行者 pane 没人认领。
    子 pane 关失败也停，reason 如实写进去（不当作已收）。
    """
    import tower_app.features.sessions.session_children as park_children
    try:
        kids = park_children.children(park_pane)
    except LookupError as exc:
        raise Refused(str(exc)) from exc
    if not kids:
        return []
    why = park_children.busy_reason(kids)
    if why:
        raise Refused(why)
    closed = []
    for kid in kids:
        if kid not in _panes(kid.split(':')[0]):
            continue  # 窗口已经不在了：不用关，也不算没收到
        _herdr('pane', 'close', kid)
        if kid in _panes(kid.split(':')[0]):
            raise Refused(f'执行者窗口 {kid} 关了还在，未继续关主窗口')
        closed.append(kid)
    return closed


def _panes(workspace=''):
    args = ['pane', 'list'] + (['--workspace', workspace] if workspace else [])
    data = json.loads(_herdr(*args) or '{}')
    panes = (data.get('result') or {}).get('panes')
    if not isinstance(panes, list):
        raise Refused('herdr pane 列表格式不明，判不了窗口是否还在')
    return {p.get('pane_id') for p in panes if isinstance(p, dict)}


def _meta(park_id):
    return ps.load(park_id)[0]


def _doc_path(park_id):
    return ps.record_dir(park_id) / ps.DOC_NAME


def verify_step(record):
    """子作者提交 + 上级/用户确认，双方钉同代正文。"""
    def step(park_id):
        import tower_plugins.parking.park_confirmation as park_confirmation
        try:
            meta, body, _ = ps.load(park_id)
            park_confirmation.verified(meta, ps.read_job(park_id), body)
        except (OSError, ValueError) as exc:
            raise Refused(str(exc)) from exc
        return {'ok': True}
    return step


def _terminal_of(origin):
    """终端锚点：记录里有的直接用，没有就现问一次窗口；都取不到返回空串（不猜）。"""
    got = str(origin.get('terminal_id') or '')
    if got:
        return got
    pane = str(origin.get('pane') or '')
    return str(park_live.pane_agent(pane).get('terminal') or '') if pane else ''


def prepare_step(record):
    """保号：台账标 parked 并钉死锚点与任务身份（只经 tasks.py 写）。"""
    def step(park_id):
        meta = _meta(park_id)
        task = meta.get('task') or {}
        origin = meta.get('origin') or {}
        if task.get('numberless'):
            return {'ok': True, 'not_applicable': True}
        argv = ['park-prepare', str(task.get('id')), '--park-id', park_id,
                '--generation', str(meta.get('generation') or '')]
        # 台账参数名与记录字段名不同：terminal_id -> --expect-terminal。
        # 终端必须每次都给：台账那边靠它先核窗口，核过了才允许把过期的 session 跟成实时值。
        # 记录里没有时现问一次窗口（同一台会话），问不到才留空。
        anchor = {'pane': origin.get('pane'), 'session': origin.get('session'),
                  'terminal_id': _terminal_of(origin)}
        for field, flag in (('pane', 'pane'), ('session', 'session'), ('terminal_id', 'terminal')):
            val = str(anchor.get(field) or '')
            if val:
                argv += [f'--expect-{flag}', val]
        _tasks(*argv)
        park_service.mark(park_id, prepared=True)
        return {'ok': True}
    return step


def _epoch(stamp):
    """记录里的本地时间串 -> epoch；认不出来给 None（那时按「没有分界时刻」保守处理）。"""
    import datetime
    try:
        return datetime.datetime.strptime(str(stamp or ''), '%Y-%m-%dT%H:%M:%S').timestamp()
    except (TypeError, ValueError):
        return None


def _anchor_problem(origin, live):
    """实况锚点与停放时登记的锚点是否还是同一个会话/窗口；空串=没变。"""
    if not live:
        return ''  # 窗口已经没了：关窗这步可当已关，身份与忙碌仍由上面两道核过
    want, got = str(origin.get('session') or ''), str(live.get('session') or '')
    if not got:
        return '窗口还在，但里面已经没有可核的会话身份了'
    if want != got:
        return f'停放期间会话身份变了：登记的是 {want}，窗口里现在是 {got}'
    if str(live.get('runtime') or '') and str(origin.get('runtime') or '') and \
            str(live['runtime']) != str(origin['runtime']):
        return f'停放期间运行时变了：登记的是 {origin["runtime"]}，现在是 {live["runtime"]}'
    mine, now = str(origin.get('cwd') or ''), str(live.get('cwd') or '')
    if mine and now and os.path.realpath(mine) != os.path.realpath(now):
        return f'停放期间工作目录变了：登记的是 {mine}，现在是 {now}'
    return ''


def _idle_check(origin):
    pane, transcript = origin['pane'], origin['transcript']
    def check():
        ok, reason = park_evidence.check_identity(transcript, str(origin.get('session') or ''),
                                                 str(origin.get('cwd') or ''), str(origin.get('runtime') or ''))
        live = park_live.pane_agent(pane)
        why = _anchor_problem(origin, live)
        if not live and pane in _panes(pane.split(':')[0]):
            raise Refused('窗口仍在但真实会话身份读不到')
        if not ok or why:
            raise Refused(why or reason)
        busy = park_evidence.check({'transcript': transcript, 'runtime': origin.get('runtime')})
        if busy['pending_calls'] is None or busy['background'] is None:
            raise Refused(busy['reason'])
        if busy['verdict'] != 'ok':
            return False
        import tower_plugins.parking.park_wait as park_wait
        if not park_wait.live_idle(live):
            return False
        return park_wait.final_turn(transcript, origin.get('runtime'))
    return check


def _recheck(park_id):
    """关窗/释放前的最终重核本体：新鲜实况 + 记录身份 + 忙碌/后台/审批，任一不符就停。

    早期 verify 只核「文档是真实上级定的」，不等于这条会话现在还能停：等上级定稿的这段时间里
    它可能又接了个工具调用、起了后台任务、换了会话或目录。关窗和释放编号都是不可逆动作，
    所以在这两步之前必须**现问一次**，不拿早前的缓存或快照顶。
    """
    meta = _meta(park_id)
    origin = meta.get('origin') or {}
    pane = str(origin.get('pane') or '')
    if not PANE_RE.fullmatch(pane):
        raise Refused(f'原窗口标识不合法：{pane!r}')
    transcript = str(origin.get('transcript') or '')
    if not transcript:
        raise Refused('停放记录里没有会话记录路径，连身份都核不了，不能关窗')
    ok, why = park_evidence.check_identity(transcript, str(origin.get('session') or ''),
                                          str(origin.get('cwd') or ''),
                                          str(origin.get('runtime') or ''))
    if not ok:
        raise Refused(f'停放期间身份核不上：{why}')
    why = _anchor_problem(origin, park_live.pane_agent(pane))
    if why:
        raise Refused(why)
    import tower_plugins.parking.park_wait as park_wait
    try:
        park_wait.idle(park_id, _idle_check(origin))
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    return {'ok': True}


def recheck_step():
    """给外面当一步用（也方便测试单独跑）。"""
    return _recheck


def close_step(record):
    """关窗并复核：自己所在的窗口不能自关；关完再查一遍，确认不在 herdr 里才算过。"""
    def step(park_id):
        meta = _meta(park_id)
        pane = str((meta.get('origin') or {}).get('pane') or '')
        if not PANE_RE.fullmatch(pane):
            raise Refused(f'原窗口标识不合法：{pane!r}')
        verify_step(record)(park_id)
        recheck_step()(park_id)  # 真发 pane close 之前必须现核一次，不拿早前结论
        own = os.environ.get('HERDR_PANE_ID') or ''
        if own == pane:
            raise Refused('不能由被停放的窗口自己关自己，请让归属总管在自己的窗口里跑 continue')
        ws = pane.split(':', 1)[0]
        _close_children(pane)  # 执行者要先收，不然主窗口一关就没人认领它们
        if pane not in _panes(ws):
            park_service.mark(park_id, closed=True)
            return {'ok': True, 'already_gone': True}  # 已经关了：不算失败
        _herdr('pane', 'close', pane)
        if pane in _panes(ws):
            raise Refused(f'窗口 {pane} 关了还在，关闭未确认')
        park_service.mark(park_id, closed=True)
        return {'ok': True}
    return step


def release_step(record):
    """释放编号：台账把任务移进 released[]，号立刻可复用；文档长期保留。"""
    def step(park_id):
        meta = _meta(park_id)
        task = meta.get('task') or {}
        verify_step(record)(park_id)
        recheck_step()(park_id)  # 释放编号同样不可逆：放号之前再核一遍
        if str((meta.get('origin') or {}).get('pane')) in _panes(str(meta['origin']['pane']).split(':')[0]):
            raise Refused('原窗口仍在，不能释放编号')
        if task.get('numberless'):
            park_service.mark(park_id, released=True, prepared=False)
            return {'ok': True, 'not_applicable': True}
        _tasks('park-release', str(task.get('id')), '--park-id', park_id,
               '--generation', str(meta.get('generation') or ''),
               '--handover', str(_doc_path(park_id)))
        park_service.mark(park_id, released=True, prepared=False)
        return {'ok': True}
    return step


def steps(record):
    """给 park_service.run 的四步；check/doc 由调用方给（页面侧只做到 doc）。"""
    return {'verify': verify_step(record), 'prepare': prepare_step(record),
            'close': close_step(record), 'release': release_step(record)}


def continue_park(park_id, check=None, doc=None):
    """定稿之后继续：默认跳过 check/doc（已完成），从 verify 开始一路到 parked。"""
    import tower_plugins.parking.park_lock as park_lock
    import tower_plugins.parking.park_wait as park_wait
    with park_lock.operation(park_id):
        park_wait.restart_idle(park_id)
        return _continue_park(park_id, check, doc)


def _continue_park(park_id, check, doc):
    job = ps.read_job(park_id)
    if job.get('status') == 'interrupted' and job.get('closed') and not job.get('released'):
        verify_step({})(park_id)
        meta = _meta(park_id)
        pane = meta['origin']['pane']
        if pane in _panes(pane.split(':')[0]):
            raise Refused('原窗口仍在，不能续放编号')
        park_service.mark(park_id, status='closing', stage='release', failed_at='release', reason='')
    def done(*_a, **_k):
        return {'ok': True}
    impl = {'check': check or done, 'doc': doc or done}
    impl.update(steps(_meta(park_id)))
    return park_service.run(park_id, impl)
