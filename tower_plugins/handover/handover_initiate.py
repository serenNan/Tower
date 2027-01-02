"""发起一键接管：会话页按钮与后续重试共用这一条路。

顺序固定，任何一步不通就当场回状态码、不建作业：
身份就绪 → 资格（证据/忙碌/执行者）→ 建作业 → 注入一次性提示词（旧会话自己写正文提交）。
建作业与注入都在这里做完，之后的事（起新会话、核回执、迁移、关旧窗）全在后台 runner 里跑，
所以旧会话只要提交完正文就可以结束本轮，不必等着自己被关掉。
"""
import uuid

import tower_plugins.handover.handover_migrate as migrate
import tower_plugins.handover.handover_owner as owner
import tower_plugins.handover.handover_runner as runner
import tower_plugins.handover.handover_state as state
import tower_plugins.handover.handover_store as store
import tower_app.features.sessions.session_live as park_ledger


def body_ok(body):
    """请求体：只认 {confirm:true} 与可选 hub，别的键一律 400（不静默忽略）。"""
    if not isinstance(body, dict) or body.get('confirm') is not True:
        return False, '', '只接受 {"confirm": true}'
    if set(body) - {'confirm', 'hub'}:
        return False, '', '只接受 {"confirm": true}'
    hub = body.get('hub')
    if hub is not None and hub not in park_ledger.HUB_CHOICES:
        return False, '', '归属只能是 work 或 personal'
    return True, str(hub or ''), ''


def _record(pane_id, hub=''):
    """按钮资格 + 接管要用的原样信息（模型/档位/目录/归属）一次凑齐。"""
    got = state.handover_state(pane_id, fresh=True)
    if not got.get('eligible'):
        return got
    if got.get('need_hub') and not hub:
        return {**got, 'ok': False, 'status': 'need_hub', 'reason': '这里没有编号归属，先选工作或个人'}
    pane = state._pane(pane_id) or {}
    preview = got.get('preview') or {}
    task = state._task_of(pane_id) or {}
    is_hub = bool(preview.get('is_hub'))
    runtime = str(pane.get('agent') or '')
    model = str(preview.get('model') or '')
    effort = str(preview.get('effort') or '')
    if runtime == 'agy' and effort == '未记录':
        effort = ''  # Agy 档位可能并在模型名里，空档位不阻断；其余运行时缺档位由 runner 拒
    return {'ok': True, 'pane': pane, 'task': {**task, 'is_hub': is_hub},
            'runtime': runtime, 'cwd': str(pane.get('cwd') or ''),
            'workspace': str(pane.get('workspace_id') or pane_id.split(':')[0]),
            'session': str(pane.get('sid') or ''),
            'model': '' if model == '未记录' else model, 'effort': '' if effort == '未记录' else effort,
            'role': '', 'provider': '', 'profile': ''}


def check(pane_id, hub=''):
    """只算不发 -> (code, {'reason'} | record)。202 表示可以发起。"""
    got = _record(pane_id, hub)
    if not got.get('ok'):
        return (409 if got.get('status') == 'running' else 503), {'reason': got.get('reason', '')}
    if not got.get('session'):
        return 503, {'reason': '会话身份还没就绪（拿不到 session id）'}
    if not got.get('cwd'):
        return 503, {'reason': '拿不到会话的工作目录，起不了新窗口'}
    return 202, got


def start(pane_id, hub='', to=None):
    """真发起 -> (code, {'id','state'} | {'reason'})。

    这个入口是**幂等**的：这条会话上已经有作业时，能续跑就原作业续跑（同一个作业号、同一代次），
    执行者还活着或已经起了新会话则 409 说清卡在哪。绝不新建第二个作业去覆盖半截迁移。
    to：换成别的工具时，新会话用什么起（见 handover_switch）；不给就照原样起。
    """
    code, info = check(pane_id, hub)
    if code != 202:
        return code, {'reason': info.get('reason', '')}
    try:
        with store.pane_operation(pane_id):  # 连点两下：一个建/续，另一个等它做完再判
            return _start_locked(pane_id, info, to)
    except store.BusyError as exc:
        return 409, {'reason': str(exc)}
    except runner.Failed as exc:
        return 409, {'reason': str(exc)}
    except (OSError, ValueError) as exc:
        return 503, {'reason': f'接管作业写不了：{exc}'}


def _start_locked(pane_id, info, to=None):
    if to and (info.get('task') or {}).get('is_hub'):
        return 409, {'reason': '总管手上有台账和任务线，不能直接换工具，请让它走交接'}
    busy = store.active_job_for(pane_id)
    if busy and store.abandoned_awaiting_doc(busy):
        # 旧会话发起后没交正文就退出了：这条作业再也等不到正文，留着只会把按钮永久挡死。
        # 就地作废（写 unlocked，与人工解锁同一个记号）。但只有**这条作业登记的身份**与
        # 当前被点的会话精确相等时才直接重发；窗口已 gone 就到此为止，让人重新选会话——
        # 绝不替用户挑一个窗口接着发起（那可能是别人的会话）。
        try:
            busy, mode, live = store.supersede_awaiting_doc(str(busy.get('id') or ''))
        except store.BusyError as exc:
            return 409, {'reason': str(exc)}
        except ValueError as exc:  # 锁内重读发现证据变了：不动作业，照旧说清卡在哪
            store.log('initiate.supersede_refused', run=str(busy.get('id') or ''), error=str(exc)[:160])
        else:
            if mode != 'resend' or not live or live != str(info.get('session') or ''):
                store.log('initiate.superseded_pick', run=str(busy.get('id') or ''), mode=mode)
                return 409, {'reason': f'这条接管已经作废（旧窗口已不在）。原来的会话窗口没了，'
                                       f'请重新选择要接管的会话再发起；作业 {busy.get("id")}'}
            store.log('initiate.superseded_resend', run=str(busy.get('id') or ''))
            busy = None
    if busy and to:
        return 409, {'reason': '这个会话正在交接，先等它完成'}
    if busy:
        return _busy_reply(busy)
    carry = store.reusable_for(pane_id)
    if carry and to:
        return 409, {'reason': '上次交接做到一半停住了，先把那次重试完或取消，再换工具'}
    if carry:
        # 旧代不可重放：上次已经起了新会话/迁了一半，再点一次只能续跑同一条作业。
        store.log('initiate.resume_carry', run=str(carry.get('id') or ''),
                  state=str(carry.get('state') or ''))
        return _resume_reply(carry)
    try:
        owned = owner.ask('handover.claim', pane_id, info['session'], info.get('runtime') or '', default={})
    except owner.Refused as error:
        owned = 409, str(error)
    if isinstance(owned, tuple):
        # 认得出有插件在管、但核不出身份：当场拒，不落通用接管作业（那条路关窗会误关它的窗口）。
        store.log('initiate.owner_refused', pane=pane_id, reason=str(owned[1])[:200])
        return 409, {'reason': str(owned[1])}
    if to and owned.get('owner'):
        return 409, {'reason': '这个会话绑在别的页面上，不能在这里换工具'}
    handover_id = store.new_id()
    generation = 'gen' + uuid.uuid4().hex[:9]
    job = {'schema': store.SCHEMA, 'id': handover_id, 'created': store.now(),
           'generation': generation, 'nonce': uuid.uuid4().hex[:8], 'state': store.AWAITING_DOC,
           'old_pane': pane_id, 'old_session': info['session'], 'runtime': info['runtime'],
           'cwd': info['cwd'], 'workspace': info['workspace'],
           'model': info['model'], 'effort': info['effort'], 'role': info['role'],
           'provider': info['provider'], 'profile': info['profile'],
           'task': info['task'], 'migrated': {}}
    job.update(to or {})  # 换工具：runtime 仍记旧会话用的，new_* 是新会话的
    job.update(owned)  # 哪个插件在管、接管时要用的快照；内容只有那个插件看得懂
    store.write_job(handover_id, job)
    store.log('initiate', run=handover_id, pane=pane_id, runtime=info['runtime'])
    try:
        import tower_plugins.handover.handover_prompt as prompt
        prompt.inject(handover_id)
    except Exception as exc:  # 任何注入失败都落 failed：不留在 awaiting_doc 成僵尸作业
        # 注入失败不留在 awaiting_doc：那是僵尸作业，会挡住用户重试发起
        try:
            store.update_job(handover_id, state=store.FAILED, reason=str(exc))
        except (OSError, ValueError):
            store.log('initiate.mark_failed_failed', run=handover_id, error=str(exc)[:160])
        return 503, {'reason': f'接管已建作业 {handover_id}，但提示词发不进旧会话：{exc}'}
    return 202, {'id': handover_id, 'state': store.AWAITING_DOC}


def _resume_reply(busy):
    """原作业续跑：同一个作业号、同一代次，不新建作业。

    执行者其实还在跑（连点第二下、或脉还没过期）时，绝不报「作业写不了」那种像是坏了的话——
    这是正常的「别重复发起」，原话说清就行。
    """
    handover_id = str(busy.get('id') or '')
    state = str(busy.get('state') or '')
    try:
        got = runner.resume(handover_id)
    except ValueError as exc:
        return 409, {'reason': f'{exc}（作业 {handover_id}）'}
    store.log('initiate.resume', run=handover_id, state=state)
    return 202, {'id': handover_id, 'state': got.get('status') or state, 'resumed': True}


def _busy_reply(busy):
    """已有作业：能原地续跑就续跑，否则说清卡在哪、该怎么办（不再只给一句「请勿重复发起」）。"""
    handover_id = str(busy.get('id') or '')
    state = str(busy.get('state') or '')
    if store.recoverable(busy) or store.has_progress(busy):
        return _resume_reply(busy)
    if state in store.MIDWAY:
        return 409, {'reason': f'已有进行中的接管（阶段 {state}），等它落定再点；'
                               f'执行者真的没了会在心跳过期后可续跑（作业 {handover_id}）'}
    return 409, {'reason': f'已有进行中的接管（阶段 {state}），先等它落定；作业 {handover_id}'}


def resume(handover_id):
    """显式续跑一条作业 -> (code, 行)。与按钮走同一条路，不另开作业、不重换代次。"""
    try:
        job = store.read_job(handover_id)
    except (OSError, ValueError) as exc:
        return 409, {'reason': str(exc)}
    if not job:
        return 404, {'reason': 'not found'}
    try:
        with store.pane_operation(str(job.get('old_pane') or '')):
            got = runner.resume(handover_id)
    except store.BusyError as exc:
        return 409, {'reason': str(exc)}
    except runner.Failed as exc:
        return 409, {'reason': str(exc)}
    except (OSError, ValueError) as exc:
        return 409, {'reason': str(exc)}
    return 202, {'id': handover_id, 'state': got.get('status') or '', 'resumed': True}


def unlock(handover_id):
    """安全解锁僵尸作业（没起新会话、没迁过、执行者也死了）-> (code, 行)。"""
    try:
        job = store.unlock(handover_id)
    except ValueError as exc:
        return 409, {'reason': str(exc)}
    except OSError as exc:
        return 503, {'reason': f'解锁写不了：{exc}'}
    return 200, {'id': str(job.get('id') or handover_id), 'state': str(job.get('state') or '')}


def status(handover_id):
    """给页面的行：脱敏（不给 worker pid、不给内部锚点、不给正文哈希），字段固定。

    `status` 与 `stage` 同值：页面按阶段画进度，`stage` 是对外合同里的名字。
    """
    try:
        job = store.read_job(handover_id)
    except (OSError, ValueError) as exc:
        return {'id': handover_id, 'handover_id': handover_id, 'state': 'broken', 'status': 'broken',
                'stage': 'broken', 'reason': str(exc)}
    if not job:
        return None
    task = job.get('task') or {}
    state = str(job.get('state') or '')
    return {'id': job.get('id'), 'handover_id': str(job.get('id') or ''),
            'state': state, 'status': state, 'stage': state,
            'reason': str(job.get('reason') or ''),
            'old_pane': str(job.get('old_pane') or ''), 'new_pane': str(job.get('new_pane') or ''),
            'new_url': str(job.get('new_url') or ''), 'title': str(task.get('title') or ''),
            'task_id': task.get('id'), 'created': str(job.get('created') or ''),
            'acked': bool(job.get('acked')),
            'recoverable': bool(store.recoverable(job)),
            'resumed': int(job.get('resumed') or 0),
            'steps': [name for name in migrate.order(job.get('migrated') or {}) if job['migrated'][name]]}
