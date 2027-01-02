"""会话页「一键接管」按钮的资格判定：pane 快照 -> 能不能交给新会话原地接续。

这是会话页每轮增量刷新都要走的**热路径**，所以只算「这一个 pane」，绝不批量；贵的那一步
（读会话记录）+ herdr 只读状态都挂短缓存，POST 时传 fresh=True 强制现算一遍。

判据全部来自实况：pane 快照给身份/工作目录/运行时，会话自己的记录给模型与未完成调用，
父子登记表给「有没有执行者在干活」，台账给标题/归属。读不到一律判不可接管并说清原因，
绝不默认 ready（默认 ready 会把人骗进一个迁了一半的作业）。
"""
import os
import threading
import time

from tower_app.features.web.core import fail_log
import tower_plugins.handover.handover_evidence as evidence
import tower_app.features.sessions.session_live as park_ledger

NOT_READY = '证据还没就绪（正在读会话记录）'
STATE_TTL = 15.0
ELIGIBLE_TTL = 5.0
RUNNING = ('在跑', 'working')
_CACHE, _LOCK = {}, threading.Lock()


def eligible_for(pane_id):
    """按钮资格；任何异常都收成不可接管（不把读失败当成可接管）。"""
    try:
        return handover_state(pane_id)
    except Exception as exc:
        return {'pane': pane_id, 'eligible': False, 'status': 'broken', 'reason': f'读取会话失败：{exc}'}


def handover_state(pane_id, pane=None, fresh=False):
    """-> {pane, eligible, status, reason, preview, need_hub}；只有当前这一个会话。"""
    pane = _pane(pane_id) if pane is None else pane
    if pane is None:
        return {'pane': pane_id, 'eligible': False, 'status': 'broken', 'reason': '找不到这个会话'}
    if not str(pane.get('sid') or '').strip():
        return {'pane': pane_id, 'eligible': False, 'status': 'broken', 'reason': '会话 ID 未就绪，记录还在生成'}
    if str(pane.get('agent') or '') == 'opencode':
        return _refuse(pane_id, 'unsupported', evidence.OPENCODE_WHY)
    if pane.get('status') in RUNNING:
        return _refuse(pane_id, 'running', '这条会话还在跑，等它回到空闲再接管（否则会丢在途工具输出）')
    transcript = _transcript_of(pane)
    if not transcript:
        return _refuse(pane_id, 'broken', '解析不到这条会话自己的记录文件，采不到模型和档位')
    record = _record(pane, transcript, fresh=fresh)
    task = _task_of(pane_id) or {}
    if record.get('identity_error'):
        return _refuse(pane_id, 'broken', str(record['identity_error']))
    verdict = _evidence(pane, transcript, record, fresh=fresh)
    if verdict['verdict'] != 'ok':
        status = 'unsupported' if '不支持' in verdict.get('reason', '') else 'running'
        return _refuse(pane_id, status, str(verdict.get('reason') or '证据不足'))
    why = evidence.children_blocking(pane_id, fresh=fresh)
    if why:
        return _refuse(pane_id, 'runner', why)
    is_hub = evidence.is_hub(_hub_name(pane, task))
    return {'pane': pane_id, 'eligible': True, 'status': 'idle', 'reason': '',
            'preview': _preview(pane, task, verdict, is_hub),
            'need_hub': bool(task.get('id')) and not is_hub
                        and str(task.get('hub') or '') not in park_ledger.HUB_CHOICES}


def _refuse(pane_id, status, reason):
    return {'pane': pane_id, 'eligible': False, 'status': status, 'reason': str(reason or ''),
            'need_hub': False}


def _preview(pane, task, verdict, is_hub):
    """接管确认层要显示的原样信息：不脱敏，也不预 escape（转义统一由 UI 做）。"""
    return {'task_id': task.get('id'), 'title': str(task.get('title') or pane.get('name') or ''),
            'cwd': str(pane.get('cwd') or ''), 'runtime': str(pane.get('agent') or ''),
            'model': str(verdict.get('model') or '未记录'), 'effort': str(verdict.get('effort') or '未记录'),
            'is_hub': bool(is_hub), 'hub_label': evidence.hub_label(_hub_name(pane, task)),
            'quadrant': str(task.get('quadrant') or '')}


def _hub_name(pane, task):
    """总管识别用的名字：台账标题 -> 会话名 -> 显示名，取第一个非空。"""
    for value in (task.get('title'), pane.get('name'), pane.get('title')):
        if str(value or '').strip():
            return str(value)
    return ''


def _record(pane, transcript, fresh=False):
    """这条会话自己的记录证据（身份 + 模型/档位）；只按记录文件缓存。"""
    key = None if fresh else _key(pane, transcript)
    if key is None:
        return _record_now(pane, transcript)
    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(key)
        if hit and now - hit[0] < STATE_TTL:
            return dict(hit[1])
    got = _record_now(pane, transcript)
    with _LOCK:
        _CACHE[key] = (time.monotonic(), dict(got))
        while len(_CACHE) > 32:
            _CACHE.pop(next(iter(_CACHE)))
    return got


def _record_now(pane, transcript):
    import tower_app.features.sessions.session_evidence as park_evidence
    runtime = str(pane.get('agent') or '')
    check = evidence.agy_identity if runtime == 'agy' else park_evidence.check_identity
    ok, why = check(transcript, str(pane.get('sid') or ''), str(pane.get('cwd') or ''), runtime)
    if ok and runtime == 'agy' and evidence.agy_live(pane.get('id')) != pane.get('sid'):  # 台账可能还记着上一条会话
        ok, why = False, '窗口里现在的 Agy 会话和登记的对不上，发一句话再试'
    return {'identity_error': '' if ok else str(why)}


def _evidence(pane, transcript, record, fresh=False):
    """能不能接管的核心证据：未完成调用 / 后台任务 / Agy 空闲；键含记录指纹，一变即重算。"""
    key = None if fresh else _key(pane, transcript)
    if key is None:
        return _evidence_now(pane, transcript)
    now = time.monotonic()
    with _LOCK:
        hit = _CACHE.get(('ev',) + key)
        if hit and now - hit[0] < ELIGIBLE_TTL:
            return dict(hit[1])
    got = _evidence_now(pane, transcript)
    with _LOCK:
        _CACHE[('ev',) + key] = (time.monotonic(), dict(got))
        while len(_CACHE) > 64:
            _CACHE.pop(next(iter(_CACHE)))
    return got


def _evidence_now(pane, transcript):
    return evidence.check({'transcript': transcript, 'runtime': str(pane.get('agent') or '')})


def _key(pane, transcript):
    """记录一变判断就得重算；取不到指纹就每次重算，不冒险复用。"""
    try:
        st = os.stat(transcript)
    except (OSError, TypeError, ValueError):
        return None
    return (pane.get('id'), pane.get('sid'), pane.get('agent'), pane.get('cwd'), st.st_size, st.st_mtime_ns)


def _pane(pane_id):
    try:
        import tower_app.features.web.chat.mirror_sessions as sess
        return next((p for _, rows in sess.sessions() or [] for p in rows if p.get('id') == pane_id), None)
    except Exception:
        fail_log.note()
        return None


def _transcript_of(pane):
    try:
        from tower_app.features.web.core.mirror_transcript import transcript_path
        return transcript_path(pane) or ''
    except Exception:
        fail_log.note()
        return ''


def _task_of(pane_id):
    """pane -> 台账任务（编号/标题/归属/象限）；读不到返回 {}，不猜编号也不写台账。"""
    import json
    try:
        import tower_app.features.web.home.mirror_docs_index as dix
        tasks = json.loads(dix.tasks_path().read_text(encoding='utf-8')).get('tasks', [])
    except Exception:
        fail_log.note()
        return {}
    for t in tasks:
        if not isinstance(t, dict) or isinstance(t.get('parked'), dict) or t.get('state') == 'closed':
            continue
        if (t.get('pane') or (t.get('anchor') or {}).get('pane')) == pane_id:
            return {k: t.get(k) for k in ('id', 'title', 'hub', 'space', 'company', 'cat',
                                          'quadrant', 'runtime') if k in t}
    return {}
