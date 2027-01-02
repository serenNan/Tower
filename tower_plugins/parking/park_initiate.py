"""发起停放的唯一实现：网页按钮（POST /s/<pane>/park）与总管批量命令共用这条路。

顺序要求跟页面按钮一致，任何一步不通就当场回状态码，不建作业：
身份就绪 → 资格（证据）→ 阻断原因（上级/恢复参数/执行者还在干活）→ 缺归属 → 建作业 → 推进到 doc。
HTTP 层只是薄壳（mirror_park_api.post_park），批量命令也一样（park_batch）。
"""
import datetime
import re
import uuid

import tower_plugins.parking.mirror_park_state as state
import tower_plugins.parking.park_service as park_service

USER = {'kind': 'user'}
PANE_SPACE_RE = re.compile(r'^(w[A-Za-z0-9]+):p[A-Za-z0-9]+$')


def ensure_space(task, pane):
    """任务拷贝缺 space（没有这个键、空串、纯空白）-> 用已核身份窗格 w…:p… 的 w… 前缀补上。

    -> (task 拷贝, 原因)；只改这次作业里的拷贝，不写台账。space 非空就原样保留（合法性留给后面校验）；
    窗格号不合法补不出来就返回原因，调用方当场拒绝，不许先写归属、不许建作业。
    """
    task = dict(task or {})
    if str(task.get('space') or '').strip():
        return task, ''
    hit = PANE_SPACE_RE.fullmatch(str(pane or ''))
    if not hit:
        return task, f'台账里这条线没有 space，也无法从窗格号 {pane or "未记录"} 判出工作区'
    task['space'] = hit.group(1)
    return task, ''


def now():
    return datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S')


def evidence_check(record):
    import tower_app.features.sessions.session_evidence as park_evidence
    return park_evidence.check(record)


def steps(record):
    """只推进到 doc：check 采证据、doc 注入提示词等来源会话自行提交。

    verify/prepare/close/release 都要真关窗、真写台账，而且是「在别的窗口里做」的操作，
    绝不能由被停放的窗口自己一路跑到 parked——那会是关窗没发生、号没释放的假成功。
    来源提交、上级审读确认后由归属总管跑 `park_receipt_cli.py continue --park-id <uuid>` 走完（见 park_chain）。
    """
    def done(*_a, **_k):
        return {'ok': True, 'deferred': True}

    def check(park_id):
        v = evidence_check(record)
        if v['verdict'] != 'ok':
            raise park_service.StepFailed(v['reason'])
        job = park_service._job(park_id, evidence={
            'captured_at': now(), 'runtime': v.get('runtime', ''),
            'model': record.get('model'), 'effort': record.get('effort'),
            'role': record.get('role'), 'provider': record.get('provider'),
            'profile': record.get('profile'), 'transcript': record.get('transcript')})
        return {'ok': True, 'evidence': job.get('evidence')}

    def doc(park_id):
        import tower_plugins.parking.park_prompt as park_prompt
        return park_prompt.inject(park_id)

    return {'check': check, 'doc': doc, 'verify': done, 'prepare': done,
            'close': done, 'release': done}


def check(pane_id):
    """只算不发 -> (code, {'reason'} | {'record'|'task'|'pane'})；202 表示可以发起。"""
    pane = state._pane(pane_id)
    if pane is None:
        return 404, {'reason': '找不到这个会话'}
    if not str(pane.get('sid') or '').strip():
        return 503, {'reason': '会话身份还没就绪（拿不到 session id）'}
    record = state._record_for(pane_id, pane, fresh=True)  # 一定绕过显示缓存：拿当下的身份与忙碌
    if record.get('identity_error'):  # 身份/记录对不上：先给真原因，别掩盖成一句「证据不足」
        return 503, {'reason': record['identity_error']}
    verdict = park_service.eligible(record)
    if not verdict['eligible']:
        return 409, {'reason': verdict['reason']}
    # 证据过了不代表能停：身份/上级/恢复参数缺一样就当场拒，不建作业、不出 202
    why = state._blocking(record)
    if why:
        return 503, {'reason': why}
    task, why = ensure_space(record.get('task') or state._task_of(pane_id), pane_id)
    if why:
        return 503, {'reason': why}
    return 202, {'record': record, 'task': task, 'pane': pane, 'notice': verdict.get('notice', '')}


def start(pane_id, hub='', initiated_by=None, record=None, task=None, seen=False):
    """真发起 -> (code, {'park_id','stage','status'} | {'reason'})。initiated_by 记进作业元信息。

    seen：用户看过「认不出后台命令」的提示；没看过而此刻正有这句提示，就先退回去让他看。"""
    if record is None:
        code, info = check(pane_id)
        if code != 202:
            return code, {'reason': info.get('reason', '')}
        if info.get('notice') and not seen:
            return 409, {'reason': '还没停放。上面这句看过、确认没问题，再点一次', 'notice': info['notice']}
        record, task = info['record'], info['task']
    else:
        task, why = ensure_space(task if task is not None else record.get('task'), record.get('pane'))
        if why:
            return 503, {'reason': why}
    import tower_plugins.parking.park_hub as park_hub
    # 缺归属必须在这一次动作里问清并写回台账：缺 hub 的作业连文档都写不进去（park_store.REQUIRED）
    task, refused = park_hub.resolve(task or {}, hub)
    if refused:
        return refused.code, {'reason': refused.reason}
    record = park_hub.route_again(record, task)  # 没编号的线：选的归属只用来找总管，不写台账
    park_id = str(uuid.uuid4())
    record = dict(record, id=park_id, generation='gen' + uuid.uuid4().hex[:9], created=now(),
                  task=task, initiated_by=dict(initiated_by or USER))
    try:
        park_service.create(record)
    except (OSError, ValueError) as e:
        return 503, {'reason': f'作业文件写不了：{e}'}
    got = park_service.run(park_id, steps(record))
    if got.get('status') == 'busy':
        return 409, {'reason': '这条停放正在被处理'}
    out = {'park_id': park_id, 'stage': got.get('stage', ''), 'status': got.get('status', '')}
    import tower_plugins.parking.park_auto as park_auto
    if park_auto.receipt(record) is not None:
        # 发起人就是这条线的上级：会话交完交接书就自动确认，但关窗/放号得在发起人自己的窗口里跑
        ok, note = park_auto.spawn(park_id)
        if ok:
            out['waiting_continue'] = True
        else:
            out['continue_note'] = note
    elif str(record['initiated_by'].get('kind') or '') == 'manager':
        out['continue_note'] = '发起人不是这条线的上级，仍等真实上级确认'
    return 202, out
