"""恢复一条停放的线：A 续接原会话（默认），B 换新会话读短交接（要用户当次确认）。"""
import os
import re
import subprocess
import sys
import time
import uuid
from urllib.parse import quote

from tower_app.features.sessions import claude_models
import tower_app.features.sessions.launch.mirror_new_session as ns
import tower_plugins.parking.park_handover as ph
import tower_plugins.parking.park_proof as pp
from tower_app.features.sessions import ai

TASKS_PY = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))), 'tower_app', 'tasks.py')
SAFE = re.compile(r'(?!-)[\w./:@+=-]+')  # 进命令行的值：不许以 - 开头，不许空白
SAFE_NAME = re.compile(r'[a-z][a-z0-9_-]*')
B_RUNTIMES = ('claude',)  # 只有 Claude 的取证链读得通；Codex 取不到 agent_session，pi 记录形状读不出


def safe(p, key):
    """停放记录里的可选值 -> 能进命令行的字符串；可疑的一律丢掉。"""
    value = p.get(key)
    return value if isinstance(value, str) and SAFE.fullmatch(value) else ''


def agent_args(p):
    """停放记录 -> 传给 agent 可执行文件的恢复参数；可疑的可选值直接丢掉。"""
    session, model, effort = p['session'], safe(p, 'model'), safe(p, 'effort')
    if p['runtime'] in ('claude', 'codex', 'agy'):
        return ai.need(p['runtime'], 'resume_args', session, model, effort)
    return ['--session', session, *(['--model', model] if model else [])]


def need_sid(p):
    """B 新开要先确认能拿到可信的新会话身份；取不到就保守失败，不拿标题里猜的 UUID 当身份。"""
    if p.get('runtime') in B_RUNTIMES:
        return ''
    return ('这个运行时（' + str(p.get('runtime') or '未知') +
            '）取不到新会话身份，换会话会丢上下文，请用原会话恢复')


def session_id(pane, fallback=''):
    """新 pane 的会话 id；herdr 不报 agent_session 时用明确传入的原 sid。"""
    try:
        value = ((ns._run('agent', 'get', pane).get('agent') or {}).get('agent_session') or {}).get('value') or ''
    except RuntimeError:
        return fallback
    if not value:
        return fallback
    return value.rsplit('_', 1)[-1][:-6] if value.endswith('.jsonl') else value


def transcript_of(sid, runtime):
    try:
        import tower_app.features.web.core.mirror_transcript as mt
        return mt.transcript_path({'sid': sid, 'agent': runtime}) or ''
    except (ImportError, OSError, ValueError):
        return ''


def problem(task):
    """能不能自动恢复 -> '' 或原因。"""
    p = task['parked']
    if p.get('runtime') not in ('claude', 'codex', 'pi', 'agy') or not safe(p, 'session'):
        return '停放记录缺会话或运行时，无法自动恢复'
    if not isinstance(p.get('cwd'), str) or not os.path.isdir(p['cwd']):
        return '原目录已不存在：' + str(p.get('cwd') or '')
    if not re.fullmatch(r'w[A-Za-z0-9]+', str(task.get('space') or '')):
        return '台账里的 space 无效，无法确定开在哪'
    return ''


def evidence(task):
    """资格证据只有一个来源：旧 pane 的实时状态 + 属于本会话的状态文件与记录 + 目录快照。

    herdr 不提供子任务数/审批弹窗字段，这两项只能从会话记录里取；取不到给 None（判 A），不默认成 0/false。
    """
    p = task['parked']
    try:
        agent = (ns._run('agent', 'get', p.get('old_pane')).get('agent') or {}) if p.get('old_pane') else {}
    except (RuntimeError, AttributeError):
        agent = {}  # 旧 pane 已关：状态取不到，不是 idle
    record = ph.record_for(p)
    state = agent.get('agent_status') or ''
    return ({'status': state,
             'subtasks': ph.pending_subtasks(record),
             'async': ph.async_running(record, ph.local_epoch(p.get('at'))),
             'approval': ph.approval_evidence(record, state)},
            record, ph.cached_snapshot(p.get('cwd')))


def start_a(task, pane):
    """A：在原目录新 pane 里续接原会话，然后写回台账。"""
    p, old = task['parked'], str(task['parked'].get('session') or '')
    _start_agent(task, pane, agent_args(p))
    sid = session_id(pane, old)
    if p['runtime'] == 'pi':  # pi 台账记会话路径，A/B 一致，不能只写抽出来的 sid
        sid = transcript_of(sid, 'pi') or old
    return _unpark(task, pane, sid)


def start_b(task, pane):
    """B：生成交接 -> 起新会话 -> 确认读到交接 -> 重验快照未变 -> 才写台账；任一步失败台账不动。"""
    p, tid = task['parked'], str(task['id'])
    agent, record, snap = evidence(task)  # 与 hint 同一套证据，不伪造 idle
    v = ph.verdict(task, agent, record, snap)
    if v['verdict'] != 'B':
        return ns._reply(409, error='这条线不适合换会话，请用原会话恢复：' + v['reason'])
    # 交接是照记录里那一轮写的：生成前记下指纹，读完交接再核一次，变了说明交接已过期
    fp = _record_fp(record)
    if _record_moved(task, fp):
        return ns._reply(409, error='原会话记录在判定后又变了，已放弃切换，台账未改，请用原会话恢复')
    marker = ph.new_marker(tid, task.get('title'))
    text = ph.build(task, record, snap, ph.tail(record), time.time(), marker=marker)
    path = ph.write(task, text)
    if ph.git_snapshot(p.get('cwd')) != snap:  # 起会话前再核一次，变化就不动，免得留个空 pane
        return ns._reply(409, error='原目录在生成交接后有变化，已放弃切换，台账未改，请用原会话恢复')
    # B 是新会话：不续接原会话，只带 SAFE 校验过的 model/effort
    if not ai.can(p['runtime'], 'model_args'):
        return ns._reply(409, error=ai.why_lost(p['runtime']))
    tail = ai.call(p['runtime'], 'model_args', safe(p, 'model'), safe(p, 'effort'))
    _start_agent(task, pane, tail)  # B 只对 claude 开放（B_RUNTIMES），新会话不续接原会话
    ns._run('agent', 'prompt', pane, '--',
            f'先读 {path} 里的短交接，读完把第一行标题原样回复给我，再等我下一步。', timeout=30)
    sid = session_id(pane)
    if not sid or not ph.wait_acked(marker, transcript_of(sid, p['runtime'])):
        raise RuntimeError('新会话还没读到交接（记录里没有复述证据），台账未改，可改回原会话恢复')
    if ph.git_snapshot(p.get('cwd')) != snap:
        raise RuntimeError('生成交接后原目录有变化，已放弃切换，台账未改，可改回原会话恢复')
    moved = _record_moved(task, fp)  # 新会话读过交接之后，原记录也不能变：否则交接内容已不可信
    if moved:
        raise RuntimeError(moved + '，已放弃切换，台账未改，可改回原会话恢复')
    return _unpark(task, pane, sid, message='已换会话恢复', handover=str(path))


def _record_fp(record):
    """生成交接前的原会话记录 -> 路径 + 指纹；读不到指纹返回 None。"""
    path = str((record or {}).get('transcript') or '')
    fp = pp.fingerprint(path) if path else None
    return dict(fp, path=path) if fp else None


def _record_moved(task, before):
    """原会话记录是否已经不是生成交接时那一份 -> '' 或原因。

    有 proof 的线还要对上停放时记的指纹：停放后又写过的记录，证据已经不代表在等你了。
    """
    tr = ((task.get('parked') or {}).get('proof') or {}).get('transcript') or {}
    path = tr.get('path') or ''
    if tr:
        if not before or (before['size'], before['sha256']) != (tr.get('size'), tr.get('sha256')):
            return '原会话记录在停放后又有变化，旧证据不再代表在等你'
    now = pp.fingerprint(path or (before or {}).get('path') or '')
    if not before or not now or (now['size'], now['sha256']) != (before['size'], before['sha256']):
        return '原会话记录在生成交接后有变化，交接内容已经过期'
    return ''


def _start_agent(task, pane, tail_args):
    """起会话并确认就绪；agent 名被占用时换生成名再试一次。"""
    p = task['parked']
    names = ([safe_name(task)] if safe_name(task) else []) + ['tower-' + uuid.uuid4().hex]
    for i, name in enumerate(names):
        try:
            agent = ns._run('agent', 'start', name, '--kind', p['runtime'], '--pane', pane,
                            *(['--'] + list(tail_args) if tail_args else []), timeout=45).get('agent')
            break
        except ns.HerdrError as e:
            if e.code != 'agent_name_taken' or i == len(names) - 1:
                raise
    if not isinstance(agent, dict) or agent.get('interactive_ready') is not True or agent.get('pane_id') != pane:
        raise RuntimeError('新 pane 已创建，但无法确认会话已就绪，请到 Mac 查看')


def safe_name(task):
    name = str(task.get('agent') or '')
    return name if SAFE_NAME.fullmatch(name) else ''


def _unpark(task, pane, sid, message='已恢复', handover=''):
    cmd = [sys.executable, TASKS_PY, 'unpark', str(task['id']), '--pane', pane]
    r = subprocess.run(cmd + (['--session', sid] if sid else []), capture_output=True, text=True, timeout=30)
    if r.returncode:
        return ns._reply(502, error='会话已在新窗口起来，但台账没写回：' + (r.stderr or '').strip()[-200:], pane=pane)
    out = {'pane': pane, 'message': message, 'url': '/s/' + quote(pane, safe='')}
    if handover:
        out['handover'] = handover
    return ns._reply(201, **out)
