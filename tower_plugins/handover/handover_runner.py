"""一键接管的执行器：提交交接正文 -> 后台起新会话 -> 核回执 -> 迁移 -> 关旧窗。

为什么要和 HTTP 那侧分开：submit 是**旧会话自己**执行的命令，进程组属于旧窗口。
所以 submit 之后必须用 start_new_session=True 另起一个脱离进程组的进程去跑 continue；
否则关旧窗（或旧窗口退出）时这个后台执行者会被 SIGHUP 一起杀掉，留下迁了一半的作业。

硬纪律：
- 回执没核过，绝不迁移、绝不关旧窗（宁可留 failed 等重试，也不做「看起来成功」的假接管）；
- 迁移全部成功之后才关旧窗，关之前先把旧窗口下的执行者子 pane 收掉（否则主窗一关就没主了）；
- 每一步都先读作业文件再动，可断点续跑。
"""
import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

from tower_app.features.sessions import ai
from tower_app.features.web.core import fail_log
import tower_plugins.handover.handover_ack as handover_ack
import tower_plugins.handover.handover_evidence as evidence
import tower_plugins.handover.handover_migrate as migrate
import tower_plugins.handover.handover_owner as owner
import tower_plugins.handover.handover_store as store
from tower_app.plugin_api import Refused

_HERE = Path(__file__).resolve().parents[2]
_CLI = _HERE / 'skills/central-hub/scripts/handover_cli.py'
PANE_ENV = 'HANDOVER_NEW_PANE_TIMEOUT'
ACK_ENV = 'HANDOVER_ACK_TIMEOUT'


Failed = Refused  # 接管失败：作业落 failed，旧窗口与台账都不动；与 Refused 同类，外部插件无需 import handover


def _cli():
    """优先用当前这份代码里的 handover_cli.py（worktree 里主树还没有它）。"""
    local = _HERE / 'skills/central-hub/scripts/handover_cli.py'
    return local if local.is_file() else store.repo_root() / 'skills/central-hub/scripts/handover_cli.py'


def submit_body(handover_id, generation, body_file, spawn=True):
    """旧会话提交交接正文 -> {status, doc, ...}；落盘后另起脱离进程组的后台接管进程。

    spawn=False 只落盘不起进程：调试与「先看作业、再手动 continue」时用，不影响正文与代次校验。
    **锁只在落盘这一段持有**：拉起子进程必须在释放锁之后，否则子进程的 continue 抢不到非阻塞锁，
    直接撞 BusyError 白跑一轮。

    能正常提交的只有中间态里真正在等正文的那一步（awaiting_doc）；其余阶段一律拒：
    - launching/awaiting_ack/migrating/closing 的后台执行者已经接手，再写正文会盖掉它正在做的事；
    - done/failed/close_failed 是已动手（或已作废）的作业，只能续跑，不许拿新正文把它救回来；
    - 人工解锁过的作业是「这次作废」，重新发起走新作业，绝不能复活旧作业。
    幂等只留给真在等正文的重复提交。
    """
    with store.operation(handover_id):
        job = store.read_job(handover_id)
        if not job:
            raise ValueError(f'接管作业不存在：{handover_id}')
        if str(job.get('generation') or '') != str(generation or ''):
            raise ValueError('代次不符（不是这一轮接管，或作业已被重建）')
        if job.get('unlocked'):
            raise ValueError('这条接管已经人工解锁作废，不能再交正文；要接管请重新发起')
        state = str(job.get('state') or '')
        if state == store.AWAITING_DOC:
            pass  # 唯一收正文的阶段
        elif state in store.MIDWAY + (store.DONE,) and job.get('doc'):
            # 正文已落盘、作业已往后走：这就是同一轮的重复提交，幂等返回，一个字节都不写。
            return {'status': state, 'already': True, 'id': handover_id}
        else:
            raise ValueError(f'这条接管已经走过了「等正文」这一步（阶段 {state or "无"}），'
                             '不再收正文；要接着走请续跑（resume），不要重新提交')
        text = _read_body(body_file)
        store.write_body(handover_id, text)
        meta = _doc_meta(job, text)
        store.write_doc(handover_id, meta, text)
        store.update_job(handover_id, state=store.LAUNCHING,
                         doc={'body_sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(),
                              'bytes': len(text.encode('utf-8')), 'at': store.now()})
        store.log('submit.ok', run=handover_id, bytes=len(text.encode('utf-8')))
    if not spawn:
        return {'status': store.LAUNCHING, 'id': handover_id, 'spawned': False,
                'doc': str(store.doc_path(handover_id))}
    proc = _spawn_or_fail(handover_id)  # 锁已释放，子进程的 continue 能直接拿到锁
    # 这里绝不补心跳：子进程可能已经把作业推到迟了好几步（甚至已落终态），
    # 父进程写一次就会把它退回旧状态、或被判成「执行者还在跑」。
    return {'status': store.LAUNCHING, 'id': handover_id, 'pid': proc.pid,
            'doc': str(store.doc_path(handover_id))}


def resume(handover_id, spawn=True):
    """同一条作业原地续跑：不动作业号、不动代次、不重建作业，从最近能动的那一步往下走。

    两条入口共用：用户再点一次「一键接管」，和后台执行者死掉后有人接手。
    已经起了新会话的绝不重开窗口（那是另一条会话，提示会发错 pane）。
    """
    with store.operation(handover_id):
        job = store.revive(handover_id, holder=os.getpid() if spawn else 0)
        store.log('resume.ok', run=handover_id, state=str(job.get('state') or ''))
    if not spawn:
        return {'status': job['state'], 'id': handover_id, 'spawned': False}
    proc = _spawn_or_fail(handover_id)
    # 同 submit：子进程已经接手，父进程再写心跳会盖掉它推进的进度。
    return {'status': store.LAUNCHING, 'id': handover_id, 'pid': proc.pid, 'resumed': True}


def _spawn_or_fail(handover_id):
    """拉起后台接管进程；拉不起来就当场落 failed 并带原因，绝不让作业卡死在 launching。"""
    try:
        return _spawn(handover_id)
    except Exception as exc:
        reason = f'拉起后台接管进程失败：{exc}'
        store.update_job(handover_id, state=store.FAILED, reason=reason)
        store.log('spawn.failed', run=handover_id, error=str(exc)[:160])
        raise Failed(reason) from exc


def _read_body(body_file):
    """正文文件：必须是普通文件（不跟符号链接），UTF-8，非空，≤64KB。"""
    path = Path(str(body_file or ''))
    if not str(path) or not path.is_file() or path.is_symlink():
        raise ValueError('交接正文文件不存在或不是普通文件')
    try:
        text = path.read_text(encoding='utf-8')
    except (OSError, ValueError) as exc:
        raise ValueError(f'交接正文文件读不了：{exc}') from exc
    if not text.strip():
        raise ValueError('交接正文不能为空')
    if len(text.encode('utf-8')) > store.MAX_BODY_BYTES:
        raise ValueError(f'交接正文超过 {store.MAX_BODY_BYTES // 1024}KB')
    return text


def _doc_meta(job, text):
    """写进 handover.md 的元信息：新会话要据此知道自己接的是哪条线、原来挂在哪。"""
    task = dict(job.get('task') or {})
    return {'schema': store.SCHEMA, 'id': str(job['id']), 'generation': str(job.get('generation') or ''),
            'created': str(job.get('created') or store.now()),
            'old_pane': str(job.get('old_pane') or ''), 'old_session': str(job.get('old_session') or ''),
            'runtime': str(job.get('runtime') or ''), 'cwd': str(job.get('cwd') or ''),
            'workspace': str(job.get('workspace') or ''),
            'model': str(job.get('model') or ''), 'effort': str(job.get('effort') or ''),
            'is_hub': bool(task.get('is_hub')), 'task': task,
            'body_bytes': len(text.encode('utf-8'))}


def _spawn(handover_id):
    """后台跑 continue：**脱离进程组**（start_new_session），旧窗口关了也不被 SIGHUP 带走。"""
    log = store.log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, 'a', encoding='utf-8') as out:
        return subprocess.Popen([sys.executable, str(_cli()), 'continue', '--id', str(handover_id)],
                                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                start_new_session=True, close_fds=True, cwd=str(_HERE))


# ---------- continue：真接管 ----------

def run_takeover(handover_id):
    """断点续跑一次接管；返回作业。每步失败落 failed（关窗失败落 close_failed）且不改台账。

    有一条短路：回执已核且应迁步骤全绿时只剩关窗（`_finish_only`）。这是现场唯一能到
    `_close` 幂等收尾的入口——旧窗自己先没了的作业，走完整流程会在 `_ack` 就被
    「两端都得 live」挡住，永远收起不了尾。短路仍先核新会话身份，证据不足照原流程拒。
    """
    with store.operation(handover_id):
        job = store.read_job(handover_id)
        if not job:
            raise Failed(f'接管作业不存在：{handover_id}')
        if job.get('state') == store.DONE:
            return job
        if job.get('unlocked'):
            raise Failed('这条接管已经人工解锁作废，不再续跑；要接管请重新发起')
        if str(job.get('state') or '') == store.AWAITING_DOC:
            # 还在等正文：continue 是被误拉的，起窗口之前就停住，别凭空造一次接管。
            raise Failed('这条接管还在等旧会话提交正文，先交正文再续跑')
        try:
            known = owner.ask('handover.adopt', job, job=job, default={})
        except owner.Refused as error:
            known = 409, str(error)
        if isinstance(known, tuple):
            _mark_failed(handover_id, job, 'launch', known[1])
            raise Failed(known[1])
        if known:
            job = store.update_job(handover_id, **known)
        store.heartbeat(handover_id)
        store.log('takeover.start', run=handover_id, state=str(job.get('state') or ''))
        finish_only = _finish_only(job)
        step = 'close' if finish_only else 'launch'
        try:
            if finish_only:
                # 回执已核 + 应迁步骤全绿 = 只剩关窗。此时若旧窗已自己没了，走 _ack/_migrate 那道
                # 「两端都得 live」的闸会把它永远挡在 failed 上，_close 的幂等收尾就永远够不着。
                _confirm_new_identity(job)  # 新会话仍必须是这次接管起的那条，否则一步不动
                store.log('takeover.finish_only', run=handover_id)
                return _close(handover_id, job)
            job = _launch(handover_id, job)
            step = 'ack'
            job = _ack(handover_id, job)
            step = 'migrate'
            job = _migrate(handover_id, job)
            step = 'close'
            return _close(handover_id, job)
        except Failed as exc:
            # 只记日志会让作业停在中间态且没有原因：续跑者看不出卡在哪、用户也拿不到原因。
            _mark_failed(handover_id, job, step, str(exc), exc)
            raise
        except Exception as exc:  # sqlite3.Error / OSError 等意外：落 failed 带原因，不留在中间态
            why = f'接管意外中断（{type(exc).__name__}）：{exc}'
            _mark_failed(handover_id, job, step, why, exc)
            raise Failed(why) from exc


def _finish_only(job):
    """这条作业是否只剩关窗收尾：本代回执已核、且应迁的步骤全都成功。

    证据不足（没回执、或缺任何一步）一律 False，照原流程走，不抄近道。
    """
    return bool((job or {}).get('acked')) and _migration_done(job)


def _mark_failed(handover_id, job, step, why, exc=None):
    """持锁把失败阶段和原因写进作业：关窗阶段失败保留 close_failed，其余落 failed。

    已经在终态的不退回、不覆盖已有 close_failed（否则「关不掉的窗」会被降级成普通失败）。
    """
    job = _job(handover_id, job)
    state = str(job.get('state') or '')
    if state == store.CLOSE_FAILED:
        target = store.CLOSE_FAILED
    elif state == store.CLOSING:
        target = store.CLOSE_FAILED
    else:
        target = store.FAILED
    try:
        store.update_job(handover_id, state=target, reason=str(why)[:300], failed_step=step)
    except (OSError, ValueError) as inner:
        store.log('takeover.mark_failed_failed', run=handover_id, error=str(inner)[:160])
    store.log('takeover.failed', run=handover_id, step=step, state=target,
              error=str(why)[:200])


def _job(handover_id, job):
    return store.read_job(handover_id) or job


def _launch(handover_id, job):
    """第 1–2 步：同 workspace/cwd 开 tab、照样起会话、拿到新会话身份。

    续跑时先把上次起过的窗口身份**核回**（pane 还活着、会话 id 没变）：认不出就落 failed 等人看，
    绝不再开一个 tab 顶替——那样会有两条新会话，提示可能发到错的那条。
    """
    if job.get('new_pane') and job.get('new_session'):
        _confirm_new_identity(job)
        if str(job.get('state') or '') == store.LAUNCHING:
            store.update_job(handover_id, state=store.AWAITING_ACK)
        return store.read_job(handover_id)
    if str(job.get('new_pane') or '') and not str(job.get('new_session') or ''):
        raise Failed(f'上次起的窗口 {job.get("new_pane")} 还没拿到会话身份，续跑不做二次开窗')
    space, cwd = str(job.get('workspace') or ''), str(job.get('cwd') or '')
    if not space or not cwd:
        raise Failed('作业缺工作区或工作目录，起不了新会话')
    pane, name = _open_pane(job, space, cwd)
    store.heartbeat(handover_id, new_pane=pane, new_agent=name, state=store.LAUNCHING)
    session = _session_of(pane, _new_runtime(job), str(job["id"]))
    owner.ask('handover.confirm', job, pane, session, job=job)  # 有插件在管的，由它核新会话的身份，核不过就不往下走
    store.update_job(handover_id, new_session=session, state=store.AWAITING_ACK)
    store.log('launch.ok', run=handover_id, new_pane=pane, new_session=session)
    return store.read_job(handover_id)


def _live_identity(job, side):
    """窗口实况（唯一判据在 store.side_state）：发提示、迁移、关窗、解锁共用同一份判断。

    返回 store.side_state 那份 dict；`where` 只有 live / gone / other / unknown 四种，
    unknown 里再用 `readable` 区分「herdr 问不到」与「窗口在但身份读不出/没登记会话 id」。
    """
    return store.side_state(job, side)


def _both_live(job):
    """发提示与迁移的前置：**新旧两端都 live 且身份精确相等**，任何一端不合就拒绝。

    gone（窗口没了）、other（窗口号被复用）、unknown（读不出是谁/没登记会话 id）一律拒：
    宁可停在 failed 等人看，也不向错窗口发提示、不把台账指到错会话上。
    """
    old, new = _live_identity(job, 'old'), _live_identity(job, 'new')
    for side, got in (('old', old), ('new', new)):
        if got['where'] == store.LIVE:
            continue
        raise Failed(_why_not_this_side(side, got))
    return old['live'], new['live']


def _why_not_this_side(side, got):
    """「这端不是那次接管的它」的人话原因：发提示、迁移、关窗共用，措辞一致便于排障。"""
    label = '旧窗口' if side == 'old' else '新窗口'
    pane = got['pane'] or '（未登记）'
    why = {store.GONE: '已经不在了',
           store.OTHER: f'里现在是会话 {got["got"]}，不是登记的 {got["want"]}',
           store.UNKNOWN: '的会话身份认不出（读不到实况或没登记会话 id）'}[got['where']]
    return f'{label} {pane} {why}，不敢动现场'


def _verify_old_identity(job):
    """关窗/收子窗、迁移之前的旧端核准：认不出、换了人一律拒绝。

    例外只有一种：旧窗已自己消失——那时没什么可关的、也不会误伤别人，由调用方决定
    是否允许幂等跳过（迁移没做完时调用方仍会拒）。
    """
    got = _live_identity(job, 'old')
    pane = str(job.get('old_pane') or '')
    if got['where'] == store.GONE:
        return True  # 旧窗已自己没了：不用关，也不会误伤别人
    if got['where'] == store.UNKNOWN:
        raise Failed(f'旧窗口 {pane or "（未登记）"} 的会话身份认不出（读不到实况或没登记会话 id），'
                     '不迁移也不关窗')
    if got['where'] == store.OTHER:
        raise Failed(f'窗口 {pane} 里现在是会话 {got["got"]}，不是接管时的 {got["want"]}，'
                     '拒绝迁移或关窗')
    return True


def _confirm_new_identity(job):
    """发提示前核新端：必须 live 且身份精确相等，gone / other / unknown 一律不发。"""
    got = _live_identity(job, 'new')
    pane = got['pane'] or '（未登记）'
    if got['where'] == store.GONE:
        raise Failed(f'新窗口 {pane} 已经不在了，发不了提示（那条新会话的回执也等不到了）')
    if got['where'] == store.UNKNOWN:
        raise Failed(f'新窗口 {pane} 的会话身份认不出（读不到实况或没登记会话 id），不敢向它发提示')
    if got['where'] == store.OTHER:
        raise Failed(f'窗口 {pane} 里的会话 {got["got"]} 不是这次接管起的 {got["want"]}，'
                     '拒绝向它发提示')
    return got['live']


def _migration_done(job):
    """迁移是否已经全部做完（收尾幂等只认这个，不认「看着差不多」）。"""
    done = dict((job or {}).get('migrated') or {})
    return all((done.get(name) or {}).get('ok') for name in migrate.steps_for(job))


def _missing_steps(job):
    """还没迁成功的步骤名，用来说清「旧窗没了我为什么还不许收尾」。"""
    done = dict((job or {}).get('migrated') or {})
    left = [name for name in migrate.steps_for(job) if not (done.get(name) or {}).get('ok')]
    return '、'.join(left) or '无'


def _transcript_once(job):
    try:
        return _transcript(job, strict=False)
    except Failed:
        return ''


def _new_runtime(job):
    """新会话用的工具：没指定换就和旧的一样。"""
    return str((job or {}).get('new_runtime') or (job or {}).get('runtime') or '')


def _open_pane(job, space, cwd):
    """开 tab 并起会话：复用 hangover 已有的窗口动作（认定唯一新 pane、认不出就拒）。"""
    from tower_app.features.sessions import session_panes as panes
    title = str((job.get('task') or {}).get('title') or '')
    label = f'#{job["task"]["id"]} {title}' if (job.get('task') or {}).get('id') else (title or '接管')
    runtime = _new_runtime(job)
    name = 'handover-' + str(job['id']).split('-')[0]
    pane = owner.ask('handover.launch', job, space, cwd, label, name, job=job)
    if pane:
        return pane, name
    pane = panes.new_pane(space, cwd, label)
    if job.get('new_runtime'):
        try:
            panes.start(pane, runtime, list(job.get('new_args') or []), name)
        except (panes.Refused, RuntimeError) as exc:
            raise Failed(f'新工具没起来：{exc}') from exc
    elif runtime == 'agy':
        _start_agy(pane, name, str(job.get('model') or ''), str(job.get('effort') or ''))
    else:
        tail = _agent_args(job, runtime)
        panes.start(pane, runtime, tail, name)
    return pane, name


def _agent_args(job, runtime):
    """按原运行时/模型/档位起会话；有插件在管、且有专属规则和工具的，用它给的启动参数。"""
    own = owner.ask('handover.args', job, runtime, job=job)
    if own is not None:
        return own
    from tower_app.features.sessions import session_panes as panes
    origin = {'runtime': runtime, 'model': job.get('model'), 'effort': job.get('effort'),
              'role': job.get('role'), 'provider': job.get('provider'), 'profile': job.get('profile')}
    try:
        return panes.agent_args(origin)
    except Exception as exc:
        raise Failed(str(exc)) from exc


AGY_QUIET = 4.0  # 先等它自己报；报不出来再发开场白


def _start_agy(pane, name, model, effort):
    """Agy：模型档位并在 --model 里，参数由接入插件统一给（含完全权限开关）。"""
    if not model:
        raise Failed('接管作业里没有 Agy 模型，不能凭空起一个')
    from tower_app.features.sessions import session_panes as panes
    try:
        panes.start(pane, 'agy', ai.need('agy', 'model_args', model, effort), name)
    except (panes.Refused, RuntimeError) as exc:
        raise Failed(str(exc)) from exc


def _session_of(pane, runtime, run=''):
    """新会话身份：Agy 轮询 pane 映射表，其余问 herdr 的 agent_session。
    Agy 收到第一句话才生成会话：等几秒还没有，就先发一句开场白（只发一次），交接正文仍等核过身份才发。"""
    if runtime != 'agy':
        from tower_app.features.sessions import session_panes as panes
        try:
            return panes.session_of(pane)
        except panes.Refused as exc:
            raise Failed(str(exc)) from exc
    from tower_app.features.sessions import session_panes as panes
    deadline, hello = time.monotonic() + _timeout(), time.monotonic() + AGY_QUIET
    while time.monotonic() < deadline:
        if hello and time.monotonic() >= hello:
            hello = 0
            try:
                panes.prompt(pane, f'这个会话刚被一键接管过来（接管标识 {run}）。交接内容马上发来，先只回一个「好」，别做别的。')
            except panes.Refused as exc:
                raise Failed(f'Agy 的开场白发不出：{exc}') from exc
        sid = str(ai.call('agy', 'live_sid', pane) or '')
        if sid and ai.call('agy', 'find', sid):
            return sid
        time.sleep(1.0)
    raise Failed('Agy 新会话起来了，但等不到它的会话身份（记录还没生成）')


def _ack_timeout():
    """等回执的上限（秒）；没配就用 ack 自己的默认值，绝不无界。"""
    raw = os.environ.get(ACK_ENV)
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return None


def _timeout():
    try:
        return float(os.environ.get(PANE_ENV) or 120)
    except (TypeError, ValueError):
        return 120.0


def _ack(handover_id, job):
    """第 3–4 步：喂「读交接书 + 回执一行」，到新会话自己的记录里核这一行。"""
    if job.get('acked'):
        # 回执已核过也要重查身份：回执之后窗口完全可能换人，拿旧结论去迁移是错的。
        _confirm_new_identity(job)
        return job
    marker = handover_ack.marker_of(job)
    if not marker:
        raise Failed('作业缺代次或正文哈希，不能生成接管回执')
    _both_live(job)  # 发送提示之前：新旧两端都得 live 且身份精确相等
    owner.ask('handover.confirm', job, str(job.get('new_pane') or ''), str(job.get('new_session') or ''), job=job)
    path = _transcript_once(job)  # 记录文件常在提示之后才生成，这里只取现成的
    prompt = (f'这个会话刚被一键接管过来（接管标识 {job["id"]}）。'
              f'请先读全文 {store.doc_path(handover_id)}，然后按里面的下一步继续。'
              f'{handover_ack.prompt_line(marker)}'
              + ('\n之后直接接着原来的对话往下答，不要提到交接、接管或交接文件。' if job.get('new_runtime') else ''))
    from tower_app.features.sessions import session_panes as panes
    if not job.get('prompted'):
        # 续跑时提示可能上一轮已投递成功，重发会让新会话读两遍交接书；同一作业只补一次。
        try:
            panes.prompt(str(job['new_pane']), prompt)
        except panes.Refused as exc:
            raise Failed(f'提示词发不出：{exc}') from exc
        store.update_job(handover_id, prompted=store.now())
        store.log('ack.prompted', run=handover_id, new_pane=str(job.get('new_pane') or ''))
    store.heartbeat(handover_id, acked=False)
    if not handover_ack.wait(path, marker, _new_runtime(job),
                             timeout=_ack_timeout(),
                             heartbeat=lambda: store.heartbeat(handover_id),
                             resolve=lambda: _transcript_once(job)):
        raise Failed(f'找不到新会话 {job.get("new_session") or ""} 的记录文件，等不到新会话的接管回执'
                     '（可能没读交接书或还在读）；旧窗口未关、台账未改')
    store.update_job(handover_id, acked=True, acked_at=store.now())
    store.log('ack.ok', run=handover_id, new_pane=str(job.get('new_pane') or ''))
    return store.read_job(handover_id)


def _transcript(job, strict=True):
    """新会话的记录路径：先按会话 id 找，Agy 走 brain 目录；找不到就拒（不猜别的会话）。"""
    from tower_app.features.sessions import session_panes as panes
    session = str(job.get('new_session') or '')
    try:
        got = panes.transcript_of(session, str(job.get('new_pane') or ''))
    except Exception:
        fail_log.note()
        got = ''
    if got:
        return str(got)
    path = str(evidence.agy_path(session) if _new_runtime(job) == 'agy' else '')
    if not path and strict:
        raise Failed(f'找不到新会话 {session} 的记录文件，没法核接管回执')
    return path


def _migrate(handover_id, job):
    """第 5 步：原地迁移全部位置与状态；失败就停（旧窗口仍在，台账已部分迁移可重跑）。"""
    try:
        _both_live(job)  # 迁移前后两端都在、身份都对得上，才敢把台账指过去
        store.heartbeat(handover_id)
        migrate.migrate_all(handover_id)
    except migrate.StepFailed as exc:
        store.update_job(handover_id, state=store.FAILED, reason=str(exc))
        raise Failed(str(exc)) from exc
    except Exception as exc:  # sqlite3.Error / OSError 等：落 failed 带原因，不留在 migrating
        why = f'迁移意外中断（{type(exc).__name__}）：{exc}'
        store.update_job(handover_id, state=store.FAILED, reason=why[:300])
        store.log('migrate.failed', run=handover_id, error=str(exc)[:160])
        raise Failed(why) from exc
    return store.read_job(handover_id)


def _close(handover_id, job):
    """关旧窗。有插件在管的，由它在自己的绑定锁里再核一次，核过了才来关；它不放行就一窗也不关。"""
    if owner.has('handover.close', job):
        return owner.ask('handover.close', job, lambda: _close_verified(handover_id, job), job=job)
    return _close_verified(handover_id, job)


def _close_verified(handover_id, job):
    """第 6 步：先收执行者子 pane，再关旧窗并复核已消失；关不掉记 close_failed。

    动手之前重查旧身份（收子窗也是动手）：这个窗口里已经不是接管时的会话，就一个窗口也不关。
    旧窗已自己消失时，只有「迁移全部做完」才允许幂等收尾；迁移没做完就消失必须拒——
    绝不允许对着一个已经没了的窗口去收它名下的子窗，也绝不把「旧窗没了」当成「接管成功」。
    """
    old_pane = str(job.get('old_pane') or '')
    got = _live_identity(job, 'old')
    if got['where'] == store.GONE:
        if not _migration_done(job):
            raise Failed(f'旧窗口 {old_pane} 已经不在了，但迁移还没做完（{_missing_steps(job)}），'
                         '不收子窗也不假装接管完成')
        done = store.update_job(handover_id, state=store.DONE, closed_at=store.now(),
                                closed_children=[], new_url='/s/' + str(job.get('new_pane') or ''))
        store.log('takeover.done', run=handover_id, old_pane=old_pane, gone_already=True)
        return done
    _verify_old_identity(job)
    store.update_job(handover_id, state=store.CLOSING)
    from tower_app.features.sessions import session_panes as panes
    try:
        kids = panes.close_children(old_pane)
        if old_pane in panes.pane_ids(old_pane.split(':')[0]):
            panes.herdr_result('pane', 'close', old_pane, timeout=30)
        gone = old_pane not in panes.pane_ids(old_pane.split(':')[0])
    except Exception as exc:
        store.update_job(handover_id, state=store.CLOSE_FAILED, reason=str(exc)[:300])
        store.log('close.failed', run=handover_id, pane=old_pane, error=str(exc)[:160])
        raise Failed(f'迁移已完成，但旧窗口关不掉：{exc}') from exc
    if not gone:
        store.update_job(handover_id, state=store.CLOSE_FAILED, reason=f'旧窗口 {old_pane} 关了还在')
        raise Failed(f'迁移已完成，但旧窗口 {old_pane} 关了还在')
    done = store.update_job(handover_id, state=store.DONE, closed_at=store.now(),
                            closed_children=kids, new_url='/s/' + str(job.get('new_pane') or ''))
    store.log('takeover.done', run=handover_id, new_pane=str(job.get('new_pane') or ''))
    return done
