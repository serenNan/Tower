"""会话页停放按钮的资格判定：pane 快照 -> 停放记录（身份/模型/档位/角色/父路由/台账）。

为什么单独一份：这段是会话页每轮增量刷新都要走的**热路径**（`park_state`），判据来自
「这条会话自己的记录文件」+「当下 peers 快照」+「台账」。把它和 /parking 页面的 HTTP 端点、
恢复受理分开，热路径才不和渲染/关窗动作混在一个文件里。

缓存纪律（独立审两条门槛）：
- 显示缓存只包「这条会话自己的记录证据」（`_evidence_for`），父路由与台账每次按当下 peers 重算；
- `post_park` 传 `fresh=True` **绕过显示缓存**；关闭窗口/释放编号前的最终重核在 park_chain，不在这里省。
"""
import os
import threading
import time

from tower_app.features.web.core import fail_log
import tower_plugins.parking.park_route as park_route
import tower_plugins.parking.park_service as park_service

NOT_READY = '证据还没就绪（正在读会话记录）'
STATE_TTL = 15.0  # 会话页每次增量刷新都问一遍，15 秒内复用同一次证据（键含文件大小+mtime，一变即失效；post_park 传 fresh=True 绕过）
ELIGIBLE_TTL = 5.0  # 仅缓存 park_service.eligible（读屏/忙碌态）；父路由与台账仍每次现算，post_park 传 fresh=True 绕过
_STATE_CACHE, _ELIGIBLE_CACHE, _STATE_LOCK = {}, {}, threading.Lock()


def eligible_for(pane_id):
    """会话页按钮资格：父路由、身份、可恢复参数都算进原因；拿不到就不可点，绝不默认 ready。"""
    try:
        return park_state(pane_id)
    except Exception as e:  # 任何读不到都当不可停，不误报可停
        return {'pane': pane_id, 'eligible': False, 'status': 'broken', 'reason': f'读取会话失败：{e}'}


def park_state(pane_id, pane=None, peers=None, fresh=False):
    """面板按钮用的资格：只有当前这一个会话，绝不批量。pane 由调用方给就不再发现一次。"""
    pane = _pane(pane_id) if pane is None else pane
    if not pane:
        return _park_state_now(pane_id, pane, peers)
    return _park_state_now(pane_id, pane, peers, fresh=fresh)


def _park_state_now(pane_id, pane, peers=None, fresh=False):
    if pane is None:
        return {'pane': pane_id, 'eligible': False, 'status': 'broken', 'reason': '找不到这个会话'}
    if not (pane.get('sid') or '').strip():
        return {'pane': pane_id, 'eligible': False, 'status': 'broken', 'reason': '会话 ID 未就绪，记录还在生成'}
    record = _record_for(pane_id, pane, peers=peers, fresh=fresh)
    if record is None:
        return {'pane': pane_id, 'eligible': False, 'status': 'broken', 'reason': '找不到这个会话的记录'}
    verdict = _eligible_cached(pane, record, fresh=fresh)
    if verdict['eligible']:
        why = _blocking(record)
        if why:
            return {'pane': pane_id, 'eligible': False, 'status': 'broken', 'reason': why}
        verdict = dict(verdict, need_hub=missing_hub(record))
    return verdict


def missing_hub(record):
    """这条会话还没定归属 -> True；认不出（含空串）都算没定。

    两种用途不同，但「表单上要问一次」是同一件事：
    - 有编号的线：选完要写回台账（park_store.REQUIRED 会当场拒无 hub 的作业）；
    - 没编号的线（numberless）：写不回台账，选择只用于找总管，不按 space 猜归属。
    """
    import tower_plugins.parking.park_ledger as park_ledger
    task = (record or {}).get('task') or {}
    return str(task.get('hub') or '') not in park_ledger.HUB_CHOICES


def _blocking(record):
    """能过证据判据、但还不能点的原因：身份不对、没有真实上级、恢复参数没采到、执行者还在干活。空串=可以点。"""
    record = record or {}
    if record.get('identity_error'):
        return str(record['identity_error'])
    if record.get('parent_reason'):
        return str(record['parent_reason'])
    if not str(record.get('parent_session') or '').strip() and record.get('approval_kind') != 'user':
        return '解析不到真实上级（会话和窗口都没登记父子），请上级手工接手'
    if record.get('evidence_error'):
        return str(record['evidence_error'])
    for key, label in (('model', '模型'), ('effort', '思考档位')):
        if str(record.get(key) or '') in ('', '未记录'):
            return f'恢复参数没采到（{label}未记录），现在停放恢复不回来'
    # 执行者窗口要跟着一起收：有子 pane 还在干活就先不能停（读取限时 + 2 秒缓存，不拖慢页面）
    import tower_app.features.sessions.session_children as park_children
    return park_children.blocking(str(record.get('pane') or ''))


def _cache_key(pane, transcript):
    """记录一变判断就得重算：键里带记录的大小和 mtime；取不到就每次重算，不冒险复用。

    键只包「这条会话自己的记录」——父路由与台账不进这个缓存（变化要立刻反映到按钮）。
    """
    try:
        st = os.stat(transcript)
        stamp = (st.st_size, st.st_mtime_ns)
    except (OSError, TypeError, ValueError):
        return None
    return (pane.get('id'), pane.get('sid'), pane.get('agent'), pane.get('cwd'), transcript, stamp)


def _eligible_cached(pane, record, fresh=False):
    ck = None if fresh else _cache_key(pane, record.get('transcript'))
    if ck is None:
        return park_service.eligible(record)
    key = (ck, pane.get('status'), record.get('identity_error'), record.get('parent_reason'))
    now = time.monotonic()
    with _STATE_LOCK:
        hit = _ELIGIBLE_CACHE.get(key)
        if hit and now - hit[0] < ELIGIBLE_TTL:
            return dict(hit[1])
    got = park_service.eligible(record)
    with _STATE_LOCK:
        _ELIGIBLE_CACHE[key] = (time.monotonic(), dict(got))
        while len(_ELIGIBLE_CACHE) > 32:
            _ELIGIBLE_CACHE.pop(next(iter(_ELIGIBLE_CACHE)))
    return got


def _cached(pane, transcript, fn, fresh=False):
    key = None if fresh else _cache_key(pane, transcript)
    if key is None:
        return fn()
    now = time.monotonic()
    with _STATE_LOCK:
        hit = _STATE_CACHE.get(key)
        if hit and now - hit[0] < STATE_TTL:
            return dict(hit[1])
    got = fn()
    with _STATE_LOCK:
        _STATE_CACHE[key] = (time.monotonic(), dict(got))
        while len(_STATE_CACHE) > 32:
            _STATE_CACHE.pop(next(iter(_STATE_CACHE)))
    return got


def _pane(pane_id):
    import tower_app.features.web.chat.mirror_sessions as sess
    return next((p for _, ps in sess.sessions() or [] for p in ps if p['id'] == pane_id), None)


def _peers():
    """真会话快照：用网页共用的那份会话名单，格式和消息桥一致，不猜 pane 名。

    会话页每次刷新都要算停放资格，这里不能走 snapshot()：那是给新开进程现查用的，不走缓存，Codex 后台没应答时会卡 3 秒。"""
    import agent_message_bridge
    import tower_app.features.web.chat.mirror_sessions as sess
    return agent_message_bridge.rows(sess.sessions())


def _evidence_for(pane, transcript, fresh=False):
    """这条会话自己的记录证据（身份 + 模型/档位/角色）：只有这段贵，且只按记录文件缓存。

    父路由、台账、忙碌判定都不进这个缓存：那些要在每次显示时对当下的 peers/台账重算，
    否则上级登记变了、按钮还拿着旧结论说可停。
    """
    return _cached(pane, transcript, lambda: _evidence_now(transcript, pane), fresh=fresh)


def _evidence_now(transcript, pane):
    import tower_app.features.sessions.session_evidence as park_evidence
    runtime = str(pane.get('agent') or '')
    ok, why = (park_evidence.check_identity(transcript, str(pane.get('sid') or ''),
                                            str(pane.get('cwd') or ''), runtime) if transcript else
               (False, '解析不到这条会话自己的记录文件，采不到模型和档位'))
    evidence = park_evidence.capture(transcript, runtime) if ok else {}
    return {
        'transcript': transcript,
        'model': str(evidence.get('model') or '未记录'),
        'effort': str(evidence.get('effort') or '未记录'),
        'role': str(evidence.get('role') or '未配置'),
        'provider': str(evidence.get('provider') or ''),
        'profile': str(evidence.get('profile') or ''),
        'identity_error': '' if ok else str(why),
        'evidence_error': '' if ok else NOT_READY,
    }


def _record_for(pane_id, pane=None, peers=None, fresh=False):
    """pane -> 停放记录（meta 要的四段都在这里凑齐），只按这一个 pane 取。

    身份、cwd、运行时、记录路径都来自同一个实况锚点（pane 快照），模型/档位/角色从**这条会话自己的记录**采，
    不从台账假取（台账 FIELDS 里没有 model/effort），也不猜默认值：采不到就写「未记录」并说明原因。
    记录证据可短期缓存，父路由每次按当下 peers 重算（父登记变了按钮要立刻变）。
    """
    pane = _pane(pane_id) if pane is None else pane
    if pane is None:
        return None
    session = str(pane.get('sid') or '')
    runtime = str(pane.get('agent') or '')
    cwd = str(pane.get('cwd') or '')
    transcript = _transcript_of(pane)
    evidence = _evidence_for(pane, transcript, fresh=fresh)
    peers = _peers() if peers is None else peers
    task = _task_of(pane_id) or {'id': None, 'numberless': True, 'hub': '未配置',
                                   'space': pane_id.split(':')[0],
                                   'title': pane.get('title') or pane.get('name') or session}
    parent = park_route.resolve(pane=pane_id, session=session, peers=peers,
                                hub=str(task.get('hub') or '')) or {}
    return {
        'pane': pane_id, 'session': session, 'runtime': runtime, 'cwd': cwd,
        'terminal_id': pane.get('terminal_id') or '', 'workspace_id': pane.get('workspace_id') or '',
        'tab_id': pane.get('tab_id') or '',
        **evidence,
        'parent_pane': parent.get('parent_pane', ''),
        'parent_session': parent.get('parent_session', ''),
        'parent_runtime': parent.get('parent_runtime', ''),
        'parent_reason': str(parent.get('reason') or ''),
        'approval_kind': parent.get('approval_kind') or 'manager',
        'approval_note': str(parent.get('approval_note') or ''),
        'task': task,
    }


def _transcript_of(pane):
    from tower_app.features.web.core.mirror_transcript import transcript_path
    return transcript_path(pane) or ''


def _task_of(pane_id):
    """pane -> 台账任务（编号/归属/标题），读不到返回 {}（不猜编号、不写台账）。"""
    import json
    try:
        import tower_app.features.web.home.mirror_docs_index as dix
        tasks = json.loads(dix.tasks_path().read_text(encoding='utf-8')).get('tasks', [])
        for t in tasks:
            if isinstance(t, dict) and isinstance(t.get('parked'), dict):
                continue
            pane = t.get('pane') or (t.get('anchor') or {}).get('pane')
            if pane == pane_id and t.get('state') != 'closed':
                return {k: t.get(k) for k in ('id', 'title', 'hub', 'space', 'company', 'cat',
                                              'quadrant', 'runtime', 'model', 'effort') if k in t}
    except Exception:
        fail_log.note()
        return {}
    return {}
