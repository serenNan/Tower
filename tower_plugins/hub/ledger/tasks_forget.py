"""停放终态遗忘与 prepare 补偿；仅由 tasks.py 的锁内写入协议调用。"""
from tower_plugins.hub.ledger.tasks_release import _identity_bad, _parked_task


def cmd_forget(api, args):
    api._require_id_schema()
    def mutate(data):
        if _parked_task(data, args.park_id):
            raise ValueError('仍有保号任务，不能删除停放记录')
        records = data.get('released', [])
        if not isinstance(records, list):
            raise ValueError('released 字段损坏')
        hits = [r for r in records if r.get('park_id') == args.park_id]
        if len(hits) > 1 or any(r.get('generation') != args.generation for r in hits):
            raise ValueError('停放代次不符或记录不唯一')
        if hits:
            resume = hits[0].get('resume') or {}
            if resume and not hits[0].get('restored'):
                raise ValueError('恢复仍在途，不能删除')
            data['released'] = [r for r in records if r not in hits]
        return {'forgotten': args.park_id}
    return api._with_lock(mutate)


def cmd_unprepare(api, args):
    api._require_id_schema()
    def mutate(data):
        task = _parked_task(data, args.park_id)
        if not task:
            raise ValueError('没有对应保号任务，不得撤销')
        held = task['parked']
        if held.get('generation') != args.generation or _identity_bad(task, held):
            raise ValueError('代次或任务身份不符，不得撤销')
        if held.get('anchor', {}).get('pane') != args.expect_pane:
            raise ValueError('原窗口锚点不符，不得撤销')
        if task.get('pane') or task.get('state') != 'parked':
            raise ValueError('任务状态已变，不得撤销')
        task.update(state=held.get('previous_state') or 'active', pane=args.expect_pane, updated=api._now())
        del task['parked']
        return task
    return api._with_lock(mutate)


def add_parsers(sub, api):
    for name, handler in (('park-forget', cmd_forget), ('park-unprepare', cmd_unprepare)):
        parser = sub.add_parser(name)
        parser.add_argument('--park-id', required=True)
        parser.add_argument('--generation', required=True)
        if name == 'park-unprepare':
            parser.add_argument('--expect-pane', required=True)
        parser.set_defaults(func=lambda args, handler=handler: handler(api, args))
