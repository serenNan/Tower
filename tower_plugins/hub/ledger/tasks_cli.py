"""任务台账CLI参数与输出；入口模块通过api参数传入。"""
import argparse

from tower_plugins.hub.ledger import tasks_park


def _close_line_parsers(sub, api):
    from tower_plugins.hub.ledger import task_close_protocol
    from tower_plugins.hub.ledger import tasks_commands
    sub.add_parser('close-line-capabilities').set_defaults(func=lambda args: task_close_protocol.capabilities())
    sp = sub.add_parser('close-line')
    sp.add_argument('id', type=api.task_ids.parse_id)
    for name in ('protocol', 'expected-pane', 'expected-created', 'manifest', 'data-root', 'actor'):
        sp.add_argument(f'--{name}', required=True)
    sp.set_defaults(func=lambda args: tasks_commands.cmd_close_line(api, args))

def _migration_parsers(sub, api):
    sp = sub.add_parser('migrate-ids')
    sp.add_argument('--manifest', required=True)
    sp.add_argument('--expected-digest', required=True)
    sp.add_argument('--backup')
    sp.add_argument('--apply', action='store_true')
    sp.set_defaults(func=api.cmd_migrate_ids)
    sp = sub.add_parser('rollback-ids')
    sp.add_argument('--backup', required=True)
    sp.add_argument('--apply', action='store_true')
    sp.set_defaults(func=api.cmd_rollback_ids)



def _add_fields(sp, api, title_required=False):
    sp.add_argument('--title', required=title_required)
    sp.add_argument('--hub', choices=('work', 'personal'))
    kwargs = {'topic': {'type': int}, 'runtime': {'choices': api.RUNTIMES}, 'cat': {'choices': api.CATS},
              # 来源允许空串：set --opened-by "" 把误填清回「未登记」；不传仍是 None（不改）
              'opened_by': {'choices': api.BY_SOURCES + ('',)},
              'requested_by': {'choices': api.BY_SOURCES + ('',)}}
    for k in api.FIELDS[1:]:
        sp.add_argument(f'--{k.replace("_", "-")}', **kwargs.get(k, {'type': str}))  # opened_by -> --opened-by


def _task_write_parsers(sub, api):
    sp = sub.add_parser('add')
    _add_fields(sp, api, True)
    # 开线就写清任务说明（做什么/完成标准/范围）；brief 仍是 ≤20 字现状，两者不混用
    sp.add_argument('--problem')
    sp.add_argument('--quadrant', choices=api.QUADRANTS, default='q2')
    sp.set_defaults(func=api.cmd_add)
    sp = sub.add_parser('set')
    sp.add_argument('id', type=api.task_ids.parse_id)
    _add_fields(sp, api)
    sp.add_argument('--state')
    sp.add_argument('--awaiting')
    sp.add_argument('--ask')
    sp.add_argument('--brief')
    sp.add_argument('--advice')
    sp.add_argument('--kind')
    sp.add_argument('--problem')
    sp.add_argument('--solved')
    sp.add_argument('--quadrant', choices=api.QUADRANTS)
    sp.add_argument('--stage')
    sp.add_argument('--flow', choices=tuple(api.stages.FLOWS))
    sp.set_defaults(func=api.cmd_set)


def _task_lifecycle_parsers(sub, api):
    sp = sub.add_parser('get')
    sp.add_argument('id', type=api.task_ids.parse_id)
    sp.set_defaults(func=api.cmd_get)
    sp = sub.add_parser('list')
    sp.add_argument('--state')
    sp.add_argument('--quadrant', choices=api.QUADRANTS)
    sp.set_defaults(func=api.cmd_list)
    sp = sub.add_parser('renumber')
    sp.add_argument('id', type=api.task_ids.parse_id)
    sp.add_argument('to', type=api.task_ids.parse_id)
    sp.set_defaults(func=api.cmd_renumber)
    sp = sub.add_parser('close')
    sp.add_argument('id', type=api.task_ids.parse_id)
    sp.set_defaults(func=api.cmd_close)
    sp = sub.add_parser('reopen')
    sp.add_argument('id', type=api.task_ids.parse_id)
    sp.add_argument('--pane', required=True)
    for name in ('session', 'agent'):
        sp.add_argument(f'--{name}')
    sp.add_argument('--runtime', choices=api.RUNTIMES)
    sp.set_defaults(func=api.cmd_reopen)


def build_parser(api):
    p = argparse.ArgumentParser(prog='tasks.py')
    sub = p.add_subparsers(dest='cmd', required=True)
    _migration_parsers(sub, api)
    _close_line_parsers(sub, api)

    _task_write_parsers(sub, api)
    _task_lifecycle_parsers(sub, api)
    tasks_park.add_parsers(sub, api)
    from tower_plugins.hub.ledger import tasks_handover
    tasks_handover.add_parsers(sub, api)
    from tower_plugins.hub.ledger import tasks_release
    tasks_release.add_parsers(sub, api)
    sp = sub.add_parser('sync')
    sp.set_defaults(func=lambda args: api.sync())
    sp = sub.add_parser('pin-refresh')
    sp.set_defaults(func=api.cmd_pin_refresh)
    sp = sub.add_parser('topic-import')
    sp.add_argument('--file')
    sp.set_defaults(func=api.cmd_topic_import)
    return p


def _with_line_cost(api, tasks):
    """list 输出给在线的线加 session_age / cost_est（只读 .local/line-cost.json；读不到就不加，不写台账）。"""
    try:
        from tower_app.features.web.core import mirror_plugins as plugins
        out = []
        for t in tasks:
            d = plugins.ask('quota.line_cost_of', t.get('id'), t.get('created') or '', default=None, safe=True) if t.get('state') not in ('closed', 'parked') else None
            got = plugins.ask('quota.line_cost_pieces', d, default=None, safe=True) if d else None
            if got:
                age, cost = got[:2]
                t = {**t, 'session_age': age, 'cost_est': cost}
            out.append(t)
        return out
    except Exception as e:  # 装饰信息，出错不能拖垮 list
        print(f'line-cost 读取失败：{type(e).__name__}: {e}', file=api.sys.stderr)
        return tasks


def main(api, argv=None):
    args = build_parser(api).parse_args(argv)
    try:
        result = args.func(args)
    except (LookupError, ValueError) as e:
        print(str(e), file=api.sys.stderr)
        return 1
    if args.cmd == 'list':
        result = _with_line_cost(api, result)
    print(api.json.dumps(result, ensure_ascii=False, indent=2))
    return result.get('exit_code', 0) if args.cmd == 'close-line' else 0
