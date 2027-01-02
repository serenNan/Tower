"""已释放停放记录的恢复代次、窗口、任务与收尾登记。"""
from collections.abc import Mapping

from tower_plugins.hub.ledger.tasks_release import _parked_task, _released_record


def cmd_park_resume_claim(api, args):
    """恢复代次先绑定：在起新窗口之前写台账，之后只认这一个代次。

    accept 不许自己决定代次：请求超时后用户重试会换成新代次，迟到的旧代次回执
    必须永远被拒，否则会把过期请求当成恢复结果收尾。顺带把这次恢复的 ACK marker
    存进台账（代次 + 正文 hash + nonce）：正文已定稿，不能恢复时再追加末行改它。
    """
    api._require_id_schema()
    gen, rgen = str(args.generation), str(args.resume_generation)

    def mutate(data):
        record = _released_record(data, args.park_id)
        if record is None:
            raise ValueError(f'台账里没有停放标识 {args.park_id} 的已释放记录；台账未改')
        if str(record.get('generation') or '') != gen:
            raise ValueError('停放代次不符（陈旧请求或不是这一次停放），台账未改')
        if record.get('restored'):
            raise ValueError('这条停放已经收尾过，不能再登记恢复代次；台账未改')
        resume = record.get('resume') if isinstance(record.get('resume'), Mapping) else {}
        if str(resume.get('generation') or '') == rgen:
            return record  # 同一个恢复代次重发：幂等
        # 上一次恢复已经建出新窗口/新任务但还没收尾：不许再开一个（会多占一个号、留孤儿会话）
        if resume.get('created_pane') or resume.get('created_task'):
            raise ValueError('上一次恢复已在途（新窗口 %s / 新任务 %s），还没收尾；'
                             '重试请用同一个恢复代次 %s，或先清理那次失败的资源；台账未改'
                             % (resume.get('created_pane') or '无', resume.get('created_task') or '无',
                                resume.get('generation') or ''))
        superseded = [str(x) for x in (resume.get('superseded') or []) if isinstance(x, str)]
        if resume.get('generation'):
            superseded.append(str(resume['generation']))
        fresh = {'generation': rgen, 'superseded': superseded, 'claimed_at': api._now()}
        if getattr(args, 'marker', ''):
            fresh['marker'] = str(args.marker)
        if getattr(args, 'body_sha256', ''):
            fresh['body_sha256'] = str(args.body_sha256)
        record['resume'] = fresh
        return record
    return api._with_lock(mutate)

def cmd_park_resume_pane(api, args):
    """窗口一建出来就登记（在 tasks add 之前）：add 失败也不会丢掉这个已建出来的窗口。"""
    api._require_id_schema()
    rgen, pane = str(args.resume_generation), str(args.new_pane)

    def mutate(data):
        record = _released_record(data, args.park_id)
        if record is None:
            raise ValueError(f'台账里没有停放标识 {args.park_id} 的已释放记录；台账未改')
        resume = record.get('resume') if isinstance(record.get('resume'), Mapping) else {}
        if str(resume.get('generation') or '') != rgen:
            raise ValueError('恢复代次不符（不是当前这一次恢复），台账未改')
        held = str(resume.get('created_pane') or '')
        if held == pane:
            return record  # 同一次恢复重复登记：幂等
        if held:
            raise ValueError(f'这次恢复已经登记过窗口 {held}，不能再换成 {pane}；台账未改')
        record['resume'] = dict(resume, created_pane=pane, created_at=api._now())
        return record
    return api._with_lock(mutate)

def cmd_park_resume_created(api, args):
    """登记这次恢复已经建出的新窗口/新任务：并发重试据此拒绝，不会开出第二个 pane、多占一个号。"""
    api._require_id_schema()
    rgen = str(args.resume_generation)

    def mutate(data):
        record = _released_record(data, args.park_id)
        if record is None:
            raise ValueError(f'台账里没有停放标识 {args.park_id} 的已释放记录；台账未改')
        resume = record.get('resume') if isinstance(record.get('resume'), Mapping) else {}
        if str(resume.get('generation') or '') != rgen:
            raise ValueError('恢复代次不符（不是当前这一次恢复），台账未改')
        held_pane = str(resume.get('created_pane') or '')
        if held_pane and held_pane != str(args.new_pane):
            raise ValueError('这次恢复登记的窗口是 %s，与现在的 %s 不一致；台账未改'
                             % (held_pane, args.new_pane))
        held_task = resume.get('created_task')
        if str(held_task or '') == str(args.task):
            return record  # 同一次恢复重复登记：幂等
        if held_task:
            raise ValueError('这次恢复已经登记过新任务 #%s，不能再登记 #%s；台账未改'
                             % (held_task, args.task))
        record['resume'] = dict(resume, created_task=args.task,
                                created_pane=held_pane or str(args.new_pane),
                                created_at=api._now())
        return record
    return api._with_lock(mutate)

def cmd_park_resolved(api, args):
    """恢复收尾：按 uuid + 恢复代次核对真实新窗口/新会话/新任务登记，通过才标 restored。"""
    api._require_id_schema()
    new_pane, new_session = str(args.new_pane or ''), str(args.new_session or '')

    def mutate(data):
        record = _released_record(data, args.park_id)
        if record is None:
            if _parked_task(data, args.park_id) is not None:
                raise ValueError(f'停放 {args.park_id} 还没释放编号，先走完关闭与释放；台账未改')
            raise ValueError(f'台账里没有停放标识 {args.park_id} 的已释放记录；台账未改')
        resume = record.get('resume') if isinstance(record.get('resume'), Mapping) else {}
        current = str(resume.get('generation') or '')
        if not current:
            raise ValueError('还没登记恢复代次，不能收尾（恢复代次必须在建新窗口前绑定）；台账未改')
        if current != str(args.resume_generation):
            raise ValueError(f'恢复代次不符：当前是 {current}，回执写的是 {args.resume_generation}；台账未改')
        if record.get('restored'):
            got = record['restored']
            if (got.get('task_id'), got.get('pane'), got.get('session'),
                    got.get('resume_generation')) == (args.task, new_pane, new_session, str(args.resume_generation)):
                return record  # 同一份回执重发：幂等，保留第一次绑定
            raise ValueError('这条停放已经收尾过，回执与首次绑定不一致；台账未改')
        hits = [t for t in data['tasks']
                if t.get('id') == args.task and (t.get('state') or '') != 'closed']
        if not hits:
            raise ValueError(f'台账里没有未关闭的任务 #{args.task}，恢复收尾必须指向新分配的那条；台账未改')
        target = hits[0]
        if (target.get('pane') or '') != new_pane:
            raise ValueError(f'任务 #{args.task} 现在的窗口是 {target.get("pane") or "空"}，'
                             f'回执写的是 {new_pane}；台账未改')
        if str(target.get('session') or '') not in ('', new_session):
            raise ValueError(f'任务 #{args.task} 登记的会话与回执的 {new_session} 不一致；台账未改')
        now = api._now()
        record['restored'] = {'task_id': args.task, 'pane': new_pane, 'session': new_session,
                              'resume_generation': str(args.resume_generation), 'at': now}
        record['resume_generation'] = str(args.resume_generation)
        return record
    return api._with_lock(mutate)
