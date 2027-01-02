"""一键接管的台账原地重绑：把一条线的 pane/session 换成新会话，其余字段一动不动。

为什么必须原地改而不是关旧线开新线：编号、创建时刻、quadrant、stages、topic（Telegram 话题）
都是这条线的身份，重建会把历史与看板排序全打散。所以这里只动 pane/session/runtime/updated，
并在锁内核对「台账现在指的仍是旧窗口」——中途被别人换过就不能硬改，否则会把两条线的身份串起来。

幂等口径：台账已经指向新窗口就返回成功（重试安全）；指向第三个窗口就拒（不猜谁对）。
"""
import tower_plugins.hub.ledger.task_ids as task_ids


def _pane_of(task):
    return str(task.get('pane') or (task.get('anchor') or {}).get('pane') or '')


def cmd_handover_rebind(api, args):
    api._require_id_schema()
    old_pane, new_pane = str(args.old_pane or ''), str(args.new_pane or '')
    if not old_pane or not new_pane:
        raise ValueError('--old-pane 与 --new-pane 都必须给')
    if old_pane == new_pane:
        raise ValueError('新旧窗口相同，无需重绑')
    if not str(args.new_session or '').strip():
        raise ValueError('--new-session 不能为空：新窗口没有会话身份就接管不了')

    def mutate(data):
        task = api._find(data, args.id)
        if task is None:
            raise LookupError(f'task id {args.id} 不存在')
        current = _pane_of(task)
        if current == new_pane:
            return {'task': task, 'changed': False}  # 幂等：已经绑过一次
        if current != old_pane:
            raise ValueError(f'task {args.id} 的窗口已不是 {old_pane}（现为 {current or "空"}），'
                             '不能把它绑到新窗口上')
        if any(t is not task and t.get('state') != 'closed' and _pane_of(t) == new_pane for t in data['tasks']):
            raise ValueError(f'新窗口 {new_pane} 已被另一条未关的线占着')
        now = api._now()
        task['pane'] = new_pane
        task['session'] = str(args.new_session)
        if args.runtime:
            task['runtime'] = args.runtime
        task['updated'] = now
        # stages 是历史流水：只追加一条「接管」，当前 stage 不动（阶段条只认既有阶段表）
        task.setdefault('stages', []).append({'stage': '接管', 'at': now})
        return {'task': task, 'changed': True}
    got = api._with_lock(mutate)
    task = got['task']
    return {'id': task.get('id'), 'pane': task.get('pane'), 'session': task.get('session'),
            'runtime': task.get('runtime') or '', 'changed': got['changed'],
            'rebound_from': old_pane}


def add_parsers(sub, api):
    sp = sub.add_parser('handover-rebind', help='一键接管：把这条线的窗口原地换成新会话')
    sp.add_argument('id', type=task_ids.parse_id)
    sp.add_argument('--old-pane', required=True)
    sp.add_argument('--new-pane', required=True)
    sp.add_argument('--new-session', required=True)
    sp.add_argument('--runtime', choices=api.RUNTIMES)
    sp.set_defaults(func=lambda args: cmd_handover_rebind(api, args))
