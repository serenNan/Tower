"""停放的三段写入：保号准备、释放编号、恢复收尾；外加存量只读统计。

都不新增状态值：prepare 复用既有 state=parked（tasks.py 的 sync 对 parked 已有豁免），
release 才把任务从 tasks[] 移进顶层 released[]，free_id 的判据一行没改，号自然空出。
所有写操作都在 _with_lock 里按 uuid + 代次 + 原窗口锚点核对，陈旧的放行会影响别的新任务。
"""
from collections.abc import Mapping


def _parked_task(data, park_id):
    """按停放标识定位任务；编号只用来展示，绝不作为定位键（号会被复用）。"""
    hits = [t for t in data.get('tasks', [])
            if isinstance(t.get('parked'), Mapping) and t['parked'].get('park_id') == park_id]
    return hits[0] if len(hits) == 1 else None


def _released(data):
    got = data.setdefault('released', [])
    if not isinstance(got, list):
        raise ValueError('released 字段损坏')
    return got


def _released_record(data, park_id):
    hits = [r for r in _released(data) if isinstance(r, Mapping) and r.get('park_id') == park_id]
    return hits[0] if len(hits) == 1 else None


def _anchor(args):
    return {k: str(getattr(args, f'expect_{k}', None) or '') for k in ('pane', 'terminal', 'session')}


IDENTITY_KEYS = ('id', 'title', 'hub', 'space', 'company', 'cat', 'created')


def _source(task):
    """prepare 时把任务身份钉下来：release 在锁内拿它做 CAS，防止中途换了任务。"""
    return {k: task.get(k) for k in IDENTITY_KEYS}


def _identity_bad(task, parked):
    """-> 变了身份的键列表；缺 source（老记录）也算不可信。"""
    got = parked.get('source')
    if not isinstance(got, Mapping) or not got:
        return ['source']
    return [k for k in IDENTITY_KEYS if str(task.get(k) if task.get(k) is not None else '') !=
            str(got.get(k) if got.get(k) is not None else '')]


def _anchor_bad(task, parked):
    """-> (变了或缺失的锚点键, 原窗口号)；没有原窗口号就无法核窗口，一律拒。"""
    anchor = parked.get('anchor') if isinstance(parked.get('anchor'), Mapping) else {}
    bad = [k for k, v in anchor.items() if v and str(task.get(k) or '') not in ('', str(v))]
    pane = str(anchor.get('pane') or '')
    if not pane:
        bad.append('pane')
    return bad, pane


def _sync_session(task, args):
    """prepare 时把台账里过期的 session 跟成窗口里的实时值；窗口/终端对不上仍拒，不改。

    台账 session 常常停在旧会话（换过会话、恢复过），而 herdr 里已经是新的。锚点记的是实时值，
    释放时却拿台账 session 比锚点，就会被永远判「锚点已变化」：窗口关了、号还占着。
    所以只在这一处、且只在 pane 与 terminal 都核过之后才把 session 跟过去；台账记着终端而请求没带
    终端，等于没核窗口，直接拒（宁可不跟，也不要掩盖换了窗口）。
    """
    want_t = str(getattr(args, 'expect_terminal', None) or '')
    have_t = str(task.get('terminal') or '')
    if want_t and have_t and want_t != have_t:
        raise ValueError(f'终端不符：台账里 #{task.get("id")} 记的是 {have_t}，请求写的是 {want_t}；台账未改')
    live = str(getattr(args, 'expect_session', None) or '')
    if live and str(task.get('session') or '') != live:
        if have_t and not want_t:  # 台账记着终端却没带过来：等于没核窗口，不能拿它当同一个窗口改 session
            raise ValueError(f'核对不了终端：台账里 #{task.get("id")} 记着 {have_t}，'
                             '请求没带 --expect-terminal；session 不能跟着改，台账未改')
        task['session'] = live


def _check_anchor_identity(task, held):
    """锚点和任务身份都没变才放行，-> 原窗口号；锁外先核一遍，锁内再核一遍。"""
    bad, pane = _anchor_bad(task, held)
    if bad:
        raise ValueError('原窗口锚点已变化或缺失（' + '、'.join(bad) + '），台账未改')
    changed = _identity_bad(task, held)
    if changed:
        raise ValueError('任务身份与保号时记录的不一致（' + '、'.join(changed) + '），台账未改')
    return pane


def cmd_park_prepare(api, args):
    """保号准备：写 parked 中态（编号仍占用、sync 不把它当掉线），并记下本次代次与原窗口锚点。"""
    api._require_id_schema()
    # 锁外先做便宜的核对：陈旧请求没必要进临界区
    current = api._find(api._with_lock(lambda d: d, read_only=True), args.id)
    if current is None:
        raise LookupError(f'task id {args.id} 不存在')
    if current.get('state') == 'closed':
        raise ValueError(f'task {args.id} 当前 state=closed，不能停放')
    parked = current.get('parked') if isinstance(current.get('parked'), Mapping) else {}
    if parked and str(parked.get('generation') or '') not in ('', str(args.generation)):
        raise ValueError('停放代次不符（陈旧请求或不是这一次停放），台账未改')
    if not parked and (current.get('pane') or '') != str(args.expect_pane or ''):
        raise ValueError(f'窗口不符：台账里 #{args.id} 现在是 {current.get("pane") or "空"}，'
                         f'请求写的是 {args.expect_pane}；台账未改')

    def mutate(data):
        task = api._find(data, args.id)
        if task is None:
            raise LookupError(f'task id {args.id} 不存在')
        if task.get('state') == 'closed':
            raise ValueError(f'task {args.id} 当前 state=closed，不能停放')
        held = task.get('parked') if isinstance(task.get('parked'), Mapping) else {}
        anchor = _anchor(args)
        if held:
            if held.get('park_id') != args.park_id:
                raise ValueError('这条线已经登记了另一个停放标识（' + str(held.get('park_id')) +
                                 '），先处理它；台账未改')
            if str(held.get('generation') or '') != str(args.generation):
                raise ValueError('停放代次不符（陈旧请求或不是这一次停放），台账未改')
            old = held.get('anchor') if isinstance(held.get('anchor'), Mapping) else {}
            moved = [k for k, v in anchor.items() if v and str(old.get(k) or '') not in ('', v)]
            if moved:
                raise ValueError('停放锚点不符（同一次停放的重复请求必须锚点一致），台账未改')
            if _identity_bad(task, held):
                raise ValueError('任务身份与保号时记录的不一致，台账未改')
            return task  # 同一次停放重复准备：幂等，不改字节
        if (task.get('pane') or '') != str(args.expect_pane or ''):
            raise ValueError(f'窗口不符：台账里 #{args.id} 的窗口在准备过程中变了；台账未改')
        _sync_session(task, args)
        now = api._now()
        task['parked'] = {'park_id': args.park_id, 'generation': str(args.generation),
                          'park': 'parked', 'previous_state': task.get('state'), 'anchor': anchor, 'source': _source(task), 'at': now}
        task['state'], task['pane'], task['updated'] = 'parked', '', now
        task.setdefault('stages', []).append({'stage': '保号准备', 'at': now})
        return task
    return api._with_lock(mutate)


def cmd_park_release(api, args):
    """释放编号：原窗口确认不在 herdr 之后，才把任务移进 released[]，号立刻可复用。"""
    api._require_id_schema()
    current = api._with_lock(lambda d: d, read_only=True)
    task = _parked_task(current, args.park_id)
    if task is None:
        done = _released_record(current, args.park_id)
        if done is not None:
            _released_retry(done, args)
            return done  # 重复释放：幂等，不重复移除、不重复登记
        raise ValueError(f'台账里没有停放标识 {args.park_id} 的保号记录；台账未改')
    held = task['parked']
    if task.get('id') != args.id:
        # 位置参数只是展示用的号：指到别的线上就是发错了请求，不放行
        raise ValueError(f'这个停放标识属于 #{task.get("id")}，不是 #{args.id}；台账未改')
    if str(held.get('generation') or '') != str(args.generation):
        raise ValueError('停放代次不符（陈旧回执或不是这一次停放），台账未改')
    pane = _check_anchor_identity(task, held)
    gone, why = api_pane_gone(api, pane)
    if not gone:
        raise ValueError(f'{why or ("窗口 " + pane + " 仍在 herdr 里")}，窗口没确认关闭就不能释放编号；台账未改')

    def mutate(data):
        held_task = _parked_task(data, args.park_id)
        if held_task is None:
            done = _released_record(data, args.park_id)
            if done is not None:
                _released_retry(done, args)
                return done
            raise ValueError(f'台账里没有停放标识 {args.park_id} 的保号记录；台账未改')
        got = held_task['parked']
        if str(got.get('generation') or '') != str(args.generation):
            raise ValueError('停放代次不符（陈旧回执或不是这一次停放），台账未改')
        # 锁内重核：中途换了锚点或换了任务，绝不能凭陈旧的锁外结论移走
        _check_anchor_identity(held_task, got)
        now = api._now()
        record = {'park_id': got['park_id'], 'task_id': held_task['id'], 'generation': str(args.generation),
                  'handover': str(args.handover), 'released_at': now,
                  'title': str(held_task.get('title') or ''), 'hub': str(held_task.get('hub') or ''),
                  'space': str(held_task.get('space') or ''), 'company': str(held_task.get('company') or ''),
                  'cat': str(held_task.get('cat') or '')}
        data['tasks'] = [t for t in data['tasks'] if t is not held_task]
        _released(data).append(record)
        return record
    return api._with_lock(mutate)


def _released_retry(record, args):
    """已释放记录的重复请求：代次与交接文档都要与首次一致，不能拿错的请求当幂等成功。"""
    if str(record.get('generation') or '') != str(args.generation):
        raise ValueError('停放代次不符（陈旧回执或不是这一次停放），台账未改')
    if str(record.get('handover') or '') != str(args.handover):
        raise ValueError('交接文档与首次释放记录的不一致，台账未改')


from tower_plugins.hub.ledger.tasks_release_resume import cmd_park_resume_claim, cmd_park_resume_pane, cmd_park_resume_created, cmd_park_resolved


def cmd_park_report(api, args):
    """存量只读统计：只数旧 state=parked，不迁移、不写盘；本版不提供批量迁移写入口。"""
    api._require_id_schema()
    data = api._with_lock(lambda d: d, read_only=True)
    legacy = [t for t in data.get('tasks', []) if t.get('state') == 'parked']
    return {'dry_run': True, 'migrated': False, 'legacy_parked': len(legacy),
            'legacy_task_ids': [t.get('id') for t in legacy],
            'released': [], 'note': '旧保号记录只读展示，本版不做批量迁移、也不把它们当已释放'}


def api_pane_gone(api, pane):
    """窗口是否确实不在 herdr 里；查不到一律不算已关闭（宁可拒绝也不误释放编号）。"""
    from tower_plugins.hub.ledger import tasks_park
    return tasks_park.pane_gone(api.HERDR, pane)


def add_parsers(sub, api):
    from tower_plugins.hub.ledger import tasks_forget
    tasks_forget.add_parsers(sub, api)
    sp = sub.add_parser('park-prepare')
    sp.add_argument('id', type=api.task_ids.parse_id)
    sp.add_argument('--park-id', required=True)
    sp.add_argument('--generation', required=True)
    sp.add_argument('--expect-pane', required=True)
    for name in ('terminal', 'session'):
        sp.add_argument(f'--expect-{name}')
    sp.set_defaults(func=lambda args: cmd_park_prepare(api, args))
    sp = sub.add_parser('park-release')
    sp.add_argument('id', type=api.task_ids.parse_id)
    sp.add_argument('--park-id', required=True)
    sp.add_argument('--generation', required=True)
    sp.add_argument('--handover', required=True)
    sp.set_defaults(func=lambda args: cmd_park_release(api, args))
    sp = sub.add_parser('park-resume-claim')
    sp.add_argument('--park-id', required=True)
    sp.add_argument('--generation', required=True)
    sp.add_argument('--resume-generation', required=True)
    sp.add_argument('--marker', default='', help='本次恢复的 ACK marker（代次+正文 hash+nonce）')
    sp.add_argument('--body-sha256', default='')
    sp.set_defaults(func=lambda args: cmd_park_resume_claim(api, args))
    sp = sub.add_parser('park-resume-pane')
    sp.add_argument('--park-id', required=True)
    sp.add_argument('--resume-generation', required=True)
    sp.add_argument('--new-pane', required=True)
    sp.set_defaults(func=lambda args: cmd_park_resume_pane(api, args))
    sp = sub.add_parser('park-resume-created')
    sp.add_argument('--park-id', required=True)
    sp.add_argument('--resume-generation', required=True)
    sp.add_argument('--new-pane', required=True)
    sp.add_argument('--task', type=api.task_ids.parse_id, required=True)
    sp.set_defaults(func=lambda args: cmd_park_resume_created(api, args))
    sp = sub.add_parser('park-resolved')
    sp.add_argument('--park-id', required=True)
    sp.add_argument('--resume-generation', required=True)
    sp.add_argument('--new-pane', required=True)
    sp.add_argument('--new-session', required=True)
    sp.add_argument('--task', type=api.task_ids.parse_id, required=True)
    sp.set_defaults(func=lambda args: cmd_park_resolved(api, args))
    sp = sub.add_parser('park-report')
    sp.add_argument('--dry-run', action='store_true', help='只读统计（本版唯一模式，不接受 --apply）')
    sp.set_defaults(func=lambda args: cmd_park_report(api, args))
