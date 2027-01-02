"""台账命令处理；显式API上下文保留入口的mock与运行时配置。"""

def cmd_close_line(api, args):
    from tower_plugins.hub.ledger import task_close_protocol
    return task_close_protocol.command(api, args)


def cmd_pin_refresh(api, args):
    """`tasks.py pin-refresh` 隐藏子命令: 真正执行置顶刷新命令,拿 flock 排他锁串行化。
    两个 _refresh_pin() 并发触发时(如两个 close 同时发生),后触发的这个进程会阻塞在
    flock 上等前一个跑完,而不是各自看到旧 hash、各发一条重复置顶消息。"""
    api._require_id_schema()
    repo = api._repo_root() if hasattr(api, "_repo_root") else api.os.path.dirname(api.os.path.dirname(api.os.path.abspath(api.__file__)))
    cmd = api.os.environ.get('TOWER_PIN_CMD')
    if cmd is None:
        hub_board = api.os.path.join(repo, 'skills', 'central-hub', 'scripts', 'hub_board.py')
        tg_board = api.os.path.join(repo, 'skills', 'central-hub', 'scripts', 'tg_board.sh')
        cmd = f'"{api.sys.executable}" "{hub_board}" | sh "{tg_board}"'
    if not cmd:
        return {'pin_refresh': None}
    lock_path = api._pin_lock_path()
    api.os.makedirs(api.os.path.dirname(lock_path), exist_ok=True)
    with open(lock_path, 'a+', encoding='utf-8') as lockf:
        api.fcntl.flock(lockf, api.fcntl.LOCK_EX)
        try:
            rc = api.subprocess.run(cmd, shell=True).returncode
        finally:
            api.fcntl.flock(lockf, api.fcntl.LOCK_UN)
    return {'pin_refresh': rc}


def cmd_add(api, args):
    if getattr(args, 'hub', None) == 'work' and (not (args.cat and args.company)):
        raise ValueError('工作线开线必须带 --cat 和 --company：--cat company(公司专属)|fix(问题单修复)|general(通用改进)，--company 写公司全名，通用改进写「通用」；例：--cat fix --company 乙方')

    def mutate(data):
        now = api._now()
        hub = api.task_ids.effective_hub(vars(args))
        task = {'id': api._free_id(data, hub), 'state': 'running', 'awaiting': '', 'ask': '', 'brief': '', 'advice': '', 'kind': '', 'problem': '', 'solved': '', 'created': now, 'updated': now}
        for k in api.FIELDS:
            # 默认值给 None：旧调用方（或旧 Namespace）没有新参数时不该 AttributeError
            task[k] = getattr(args, k, None) or ''
        if getattr(args, 'hub', None) is not None:
            task['hub'] = args.hub
        task['problem'] = getattr(args, 'problem', None) or ''
        task['quadrant'] = getattr(args, 'quadrant', None) or 'q2'
        if isinstance(task['id'], int):
            data['next_id'] = max(data['next_id'], task['id'] + 1)
        data['tasks'].append(task)
        return task
    task = api._with_lock(mutate)
    result = api._topic_action('createForumTopic', name=f"#{task['id']} {task['title']}")
    if result and result.get('message_thread_id'):
        task['topic'] = result['message_thread_id']
        api._persist_topic(task['id'], task['topic'])
    from tower_app.features.web.core import session_meta
    session_meta.sync_from_task(task)
    api._refresh_pin()
    return task


class IdentityMismatch(LookupError):
    """`--expect-*` 身份与锁内取到的记录不一致：编号可复用，旧页面会拿同号的另一条来改。"""


def _expect(args):
    """调用方要求核身份时给的 pane/created（网页写入口用；CLI 不传就是 None，行为不变）。"""
    expect = getattr(args, 'expect', None)
    return expect if isinstance(expect, dict) else None


def cmd_set(api, args):
    before = {}
    expect = _expect(args)

    def mutate(data):
        # 身份核对必须在锁内、在用同一 _find 取到的那条记录上做：锁外先查再写会 TOCTOU，
        # 同一编号的 closed/在用记录会串。
        task = api._find(data, args.id)
        if task is None:
            raise LookupError(f'task id {args.id} 不存在')
        if expect is not None and (str(task.get('pane') or '') != str(expect.get('pane', ''))
                                   or str(task.get('created') or '') != str(expect.get('created', ''))):
            raise IdentityMismatch('编号/会话/创建时间与台账当前记录不一致')
        candidate = dict(task)
        for key in ('hub', 'space'):
            value = getattr(args, key, None)
            if value is not None:
                candidate[key] = value
        if api.task_ids.effective_hub(candidate) != api.task_ids.effective_hub(task):
            raise ValueError('不能用 set 跨工作/个人归属；请使用显式迁移流程')
        before['state'] = task.get('state')
        before['title'] = task.get('title')
        before['topic'] = task.get('topic')
        before['pane'] = task.get('pane')
        before['session'] = task.get('session')
        for k in api.FIELDS + ['state', 'awaiting', 'ask', 'brief', 'advice', 'kind', 'problem', 'solved', 'quadrant', 'hub']:
            v = getattr(args, k, None)
            if v is not None:
                task[k] = v
        task['updated'] = api._now()
        api.stages.apply(task, task['updated'], getattr(args, 'stage', None), getattr(args, 'flow', None))
        if task['state'] == 'closed' and before['state'] != 'closed':
            api.stages.apply(task, task['updated'], '关闭')
        return task
    task = api._with_lock(mutate)
    if before['topic'] and task['state'] == 'closed' and (before['state'] != 'closed'):
        if api._delete_topic(before['topic']):
            api._clear_topic_if_matches(task['id'], before['topic'])
            task['topic'] = ''
        else:
            api._add_pending_delete(before['topic'])
    elif task.get('topic') and task['title'] != before['title']:
        api._topic_action('editForumTopic', message_thread_id=task['topic'], name=f"#{task['id']} {task['title']}")
    if task['state'] == 'closed' and before['state'] != 'closed':
        api._refresh_pin()
    from tower_app.features.web.core import session_meta
    if task.get('state') == 'closed':
        session_meta.clear(before.get('pane') or task.get('pane') or '', before.get('session') or task.get('session') or '')
    else:
        if before.get('pane') and before['pane'] != task.get('pane'):
            session_meta.clear(before['pane'], '')
        session_meta.sync_from_task(task)
    return task


def cmd_renumber(api, args):
    """把任务改成另一个编号: 目标号被未关闭任务占着就拒绝 (closed 的可复用)。"""

    def mutate(data):
        task = api._find(data, args.id)
        if task is None:
            raise LookupError(f'task id {args.id} 不存在')
        target = api.task_ids.parse_id(args.to)
        if api.task_ids.id_hub(target) != api.task_ids.effective_hub(task):
            raise ValueError('工作编号须为正整数，个人编号须为字母')
        taken = {api.task_ids.parse_id(t['id']) for t in data['tasks'] if t.get('state') != 'closed' and t is not task and (api.task_ids.effective_hub(t) == api.task_ids.effective_hub(task))}
        if target in taken:
            raise ValueError(f'编号 {args.to} 被未关闭任务占着')
        task['id'] = target
        task['updated'] = api._now()
        if isinstance(target, int):
            data['next_id'] = max(data['next_id'], target + 1)
        return task
    task = api._with_lock(mutate)
    from tower_app.features.web.core import session_meta
    session_meta.sync_from_task(task)
    return task


CLOSE_PROGRESS_KEYS = ('close_line', 'outcome', 'closed_reason', 'finish_cleanup')


def cmd_reopen(api, args):
    """已关线正规重开：清掉旧 close_line 进度/收尾凭据，stages 历史保留并追加「重开」。
    已重开过的线（带 reopened 记录）也接受，用于换 pane 复位或清掉再关时的残留。"""
    api._require_id_schema()

    def mutate(data):
        task = api._find(data, args.id)
        if task is None:
            raise LookupError(f'task id {args.id} 不存在')
        if task.get('state') == 'parked':
            raise ValueError(f'task {args.id} 已停放，恢复请用 unpark')
        if task.get('state') != 'closed' and not task.get('reopened'):
            raise ValueError(f'task {args.id} 当前 state={task.get("state")}，只有 closed 的线能重开')
        now = api._now()
        task['state'] = 'open'
        for key in CLOSE_PROGRESS_KEYS:
            task.pop(key, None)
        for key in ('pane', 'session', 'runtime', 'agent'):
            value = getattr(args, key, None)
            if value is not None:
                task[key] = value
        task['updated'] = now
        reopened = task.setdefault('reopened', {'count': 0})
        reopened['count'] = reopened.get('count', 0) + 1
        reopened['at'] = now
        # stages 是历史流水，只追加「重开」事件；当前 stage 不动（「重开」不在阶段表里，
        # 改 stage 会让步骤条失效、并破坏只读线的阶段推断）。
        task.setdefault('stages', []).append({'stage': '重开', 'at': now})
        return task
    task = api._with_lock(mutate)
    from tower_app.features.web.core import session_meta
    session_meta.sync_from_task(task)
    return task


def cmd_get(api, args):
    task = api._find(api._with_lock(lambda d: d, read_only=True), args.id)
    if task is None:
        raise LookupError(f'task id {args.id} 不存在')
    return task


def cmd_list(api, args):
    tasks = sorted(api._with_lock(lambda d: d, read_only=True)['tasks'], key=api.task_ids.task_order)
    if args.state:
        tasks = [t for t in tasks if t['state'] == args.state]
    if getattr(args, 'quadrant', None):
        tasks = [t for t in tasks if (t.get('quadrant') or 'q2') == args.quadrant]
    return tasks


def cmd_close(api, args):
    args.state = 'closed'
    return api.cmd_set(args)


def cmd_topic_import(api, args):
    """并入旧的 tg-topics.json({"任务id":thread}):只写未关闭且无 topic 的任务,不覆盖、不删旧文件。"""
    base_repo = api._repo_root() if hasattr(api, "_repo_root") else api.os.path.dirname(api.os.path.dirname(api.os.path.abspath(api.__file__)))
    path = args.file or api.os.environ.get('TOWER_TG_TOPICS_FILE') or api.os.path.join(base_repo, '.local', 'tg-topics.json')
    with open(path, encoding='utf-8') as f:
        mapping = api.json.load(f)

    def mutate(data):
        imported = 0
        for tid_str, thread in mapping.items():
            task = api._find(data, api.task_ids.parse_id(tid_str))
            if task is None or task.get('state') == 'closed' or task.get('topic'):
                continue
            task['topic'], task['updated'] = (thread, api._now())
            imported += 1
        return imported
    return {'imported': api._with_lock(mutate)}


def cmd_migrate_ids(api, args):
    from tower_plugins.hub.ledger import task_id_migration as migration
    with open(args.manifest, encoding='utf-8') as stream:
        manifest = api.json.load(stream)

    def mutate(data):
        return migration.run(data, manifest, args.expected_digest, args.apply, args.backup)
    return api._with_lock(mutate, migration=True)


def cmd_rollback_ids(api, args):
    from tower_plugins.hub.ledger import task_id_migration as migration
    return api._with_lock(lambda data: migration.restore(data, args.backup, args.apply), migration=True)
