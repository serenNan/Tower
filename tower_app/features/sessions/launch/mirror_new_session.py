"""会话看板启动器：限定已有 space/项目，只在本次新建 pane 启动 agent。"""
import json, os, re, subprocess, threading, time, uuid
from pathlib import Path
from urllib.parse import quote

import tower_app.features.sessions.ai as ai
from tower_app.features.sessions import ai_state

RUNTIMES = ai.plugins.AI_OWN
NAMES = {}
# 模型/命令一律服务端写死，客户端传不了任意值。
_LOCK, _RECENT = threading.Lock(), {}
_LIMIT, _REPEAT_SECONDS = 64, 30


def _reply(code, **data):
    return code, json.dumps(data, ensure_ascii=False)


class HerdrError(RuntimeError):
    def __init__(self, command, code=None):
        super().__init__('herdr 没有响应或操作失败')
        self.command, self.code = command, code


def _error_code(stderr):
    try:
        code = json.loads(stderr or '{}').get('error', {}).get('code')
        return code if isinstance(code, str) else None
    except (ValueError, TypeError, AttributeError):
        return None


def _run(*args, timeout=10):
    try:
        r = subprocess.run(['herdr', *args], capture_output=True, text=True, timeout=timeout)
        if r.returncode:
            raise HerdrError(tuple(args[:2]), _error_code(r.stderr))
        d = json.loads(r.stdout or '{}')
        if not isinstance(d.get('result'), dict):
            raise ValueError('command failed')
        return d['result']
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
        raise RuntimeError('herdr 没有响应或操作失败') from None


BRANCH_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._/-]{0,59}$')


def _is_git_dir(cwd):
    """向上查找 .git 文件或目录（纯本地 stat，不拉子进程）。"""
    d = os.path.realpath(cwd)
    while True:
        if os.path.lexists(os.path.join(d, '.git')):
            return True
        up = os.path.dirname(d)
        if up == d:
            return False
        d = up


def tools():
    """能新建哪些工具的会话：[{key, name, short, note, first}]；short=没起名时用的名字，first=必须写首条消息。"""
    ours = [{'key': one, 'name': NAMES[one], 'short': NAMES[one], 'note': '', 'first': False} for one in RUNTIMES]
    extra = [(ai.fact(key, 'ORDER', 50), idx,
              {'key': key, 'name': ai.fact(key, 'TITLE', one.name), 'short': ai.fact(key, 'SHORT', one.name),
               'note': ai.fact(key, 'MODEL_NOTE', ''), 'first': ai.fact(key, 'FIRST_MESSAGE', False)})
             for idx, one in enumerate(ai.plugins.ALL) if one.ai
             for key in [one.ai['key']] if ai.can(key, 'launch') or ai.can(key, 'start_args')]
    return ours + [item for _, _, item in sorted(extra, key=lambda x: (x[0], x[1]))]


def _inventory():
    workspaces = _run('workspace', 'list').get('workspaces')
    panes = _run('pane', 'list').get('panes')
    if not isinstance(workspaces, list) or not isinstance(panes, list):
        raise RuntimeError('herdr 返回的会话列表无效')
    labels = {w['workspace_id']: str(w.get('label') or w['workspace_id']) for w in workspaces
              if isinstance(w, dict) and isinstance(w.get('workspace_id'), str)}
    locations = {}
    for p in panes:
        if not isinstance(p, dict):
            continue
        ws, cwd = p.get('workspace_id'), p.get('foreground_cwd') or p.get('cwd')
        if not isinstance(ws, str) or ws not in labels or not isinstance(cwd, str) or not os.path.isabs(cwd) or not os.path.isdir(cwd):
            continue
        cwd = os.path.realpath(cwd)
        locations[ws, cwd] = {'workspace': ws, 'cwd': cwd, 'label': labels[ws] + ' · ' + cwd, 'is_git': _is_git_dir(cwd)}
    return list(locations.values()), panes


def options():
    try:
        locations, _ = _inventory()
        return _reply(200, locations=locations, tools=[one for one in tools() if ai_state.installed(one['key'])])  # 没装的不列
    except RuntimeError as e:
        return _reply(503, error=str(e))


def _short(runtime):
    one = ai.plugin(runtime)
    return NAMES.get(runtime) or ai.fact(runtime, 'SHORT') or (one.name if one else runtime)


def _valid_branch(b):
    return (not b) or (bool(BRANCH_RE.fullmatch(b)) and '..' not in b and '//' not in b
                       and not b.endswith(('/', '.')) and not b.endswith('.lock'))


def _valid(data):
    req = {'runtime', 'workspace', 'cwd', 'name', 'prompt'}
    if not isinstance(data, dict) or not (req <= set(data) <= req | {'worktree', 'branch'}):
        return False
    if not all(isinstance(data[k], str) for k in req):
        return False
    if 'worktree' in data and not isinstance(data['worktree'], bool):
        return False
    branch = data.get('branch', '')
    if not isinstance(branch, str) or not _valid_branch(branch.strip()):
        return False
    kind = next((one for one in tools() if one['key'] == data['runtime']), None)
    if not kind or len(data['name']) > 80 or any(ord(c) < 32 or ord(c) == 127 for c in data['name']):
        return False
    if len(data['prompt']) > 4000 or '\0' in data['prompt'] or kind['first'] and not data['prompt'].strip():
        return False
    if not os.path.isabs(data['cwd']) or len(data['cwd']) > 4096 or not re.fullmatch(r'w[A-Za-z0-9]+', data['workspace']):
        return False
    return True


def _make_worktree(cwd, branch='', name=''):
    """在所选目录对应主仓库的 .worktrees/ 下新建独立工作树，返回 (工作树路径, 分支名)。"""
    try:
        top = subprocess.run(['git', '-C', cwd, 'rev-parse', '--show-toplevel'], capture_output=True, text=True, timeout=8)
        if top.returncode != 0 or not top.stdout.strip():
            raise ValueError('所选目录不是 Git 仓库，无法创建独立工作树')
        common = subprocess.run(['git', '-C', top.stdout.strip(), 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                capture_output=True, text=True, timeout=8)
        main_root = str(Path(common.stdout.strip()).parent) if common.returncode == 0 and common.stdout.strip() else top.stdout.strip()
        br = branch.strip()
        if not br:
            slug = re.sub(r'[^a-z0-9]+', '-', (name or '').lower()).strip('-')[:24]
            br = (f'{slug}-' if slug else f'wt-{time.strftime("%m%d-%H%M")}-') + uuid.uuid4().hex[:4]
        folder = re.sub(r'[^A-Za-z0-9._-]+', '-', br).strip('-') or ('wt-' + uuid.uuid4().hex[:6])
        wt_dir = Path(main_root) / '.worktrees' / folder
        if wt_dir.exists():
            wt_dir = Path(main_root) / '.worktrees' / f'{folder}-{uuid.uuid4().hex[:4]}'
        wt_dir.parent.mkdir(parents=True, exist_ok=True)
        add = subprocess.run(['git', '-C', main_root, 'worktree', 'add', '-b', br, str(wt_dir), 'HEAD'],
                             capture_output=True, text=True, timeout=15)
        if add.returncode != 0:
            err = (add.stderr or add.stdout or '创建工作树失败').strip().splitlines()[0][:160]
            raise RuntimeError(f'创建工作树失败：{err}')
        return os.path.realpath(str(wt_dir)), br
    except subprocess.SubprocessError:
        raise RuntimeError('创建工作树超时或失败') from None


def _new_pane(created, data, panes, run=None):
    run = run or _run
    tab = created.get('tab')
    if not isinstance(tab, dict) or not isinstance(tab.get('tab_id'), str) or tab.get('workspace_id') != data['workspace']:
        raise RuntimeError('新建标签页返回信息无效，未启动会话')
    old = {p.get('pane_id') for p in panes if isinstance(p, dict)}
    root = created.get('root_pane')
    fresh = [root] if isinstance(root, dict) else run('pane', 'list', '--workspace', data['workspace']).get('panes') or []
    candidates = [p for p in fresh if isinstance(p, dict) and p.get('tab_id') == tab['tab_id']
                  and p.get('workspace_id') == data['workspace'] and p.get('pane_id') not in old]
    if len(candidates) != 1 or not isinstance(candidates[0].get('pane_id'), str):
        raise RuntimeError('新标签页已创建，但无法确认唯一的新 pane，未启动会话')
    return candidates[0]['pane_id']


def _identity(pane, runtime, name):
    try:
        agent = _run('agent', 'get', pane).get('agent')
    except RuntimeError:
        agent = None
    if isinstance(agent, dict) and agent.get('pane_id') == pane and agent.get('agent') == runtime and agent.get('name') == name:
        session = agent.get('agent_session')
        if isinstance(session, dict) and isinstance(session.get('value'), str) and session['value'].strip():
            return _reply(201, pane=pane, message='已启动', url='/s/' + quote(pane, safe=''))
    return _reply(201, pane=pane, message='已启动，稍后会在看板出现')


def _fixed_args(runtime):
    """固定起法：接入插件写了 start_args 的问它。"""
    if ai.can(runtime, 'start_args'):
        return ai.call(runtime, 'start_args')
    raise RuntimeError(f'{runtime} 没有固定起法')


def _start_agent(data, pane, fixed=None):
    runtime = data['runtime']
    name = 'tower-' + uuid.uuid4().hex[:26]  # herdr 限 ^[a-z][a-z0-9_-]{0,31}$，'tower-' 占 6 位
    args = ['agent', 'start', name, '--kind', runtime, '--pane', pane]
    args += ['--'] + (_fixed_args(runtime) if fixed is None else list(fixed))
    try:
        agent = _run(*args, timeout=45).get('agent')  # agent start 已在内部等到就绪，这里只核返回
    except HerdrError as e:
        if e.code == 'agent_not_ready' and (why := ai.fact(runtime, 'NOT_READY')):
            raise RuntimeError(why) from None
        raise
    if not isinstance(agent, dict) or agent.get('interactive_ready') is not True or agent.get('pane_id') != pane:
        raise RuntimeError('新 pane 已创建，但无法确认 agent 已就绪，请到 Mac 查看')
    if data['prompt'].strip():
        _run('agent', 'prompt', pane, data['prompt'], timeout=15)  # herdr 只收 <TARGET> <TEXT>：整段当一个 argv
    return _identity(pane, runtime, name)


def _start(data, panes, fixed=None):
    pane, tab, attempted = None, None, False
    try:
        args = ['tab', 'create', '--workspace', data['workspace'], '--cwd', os.path.realpath(data['cwd']),
                '--label', data['name'].strip() or _short(data['runtime']) + ' · 新会话', '--no-focus']
        attempted = True
        created = _run(*args, timeout=15)
        made = created.get('tab')
        tab = made.get('tab_id') if isinstance(made, dict) else None
        pane = _new_pane(created, data, panes)
        return _start_agent(data, pane, fixed)
    except (OSError, RuntimeError) as e:
        error = str(e) if isinstance(e, RuntimeError) else '无法准备新会话'
        state = '；新 pane 已保留，请到 Mac 查看' if pane else '；新标签页已创建，请到 Mac 查看' if tab else '；创建结果尚未确认，请先到 Mac 检查' if attempted else ''
        return _reply(502, error=error + state, pane=pane, tab=tab)


def create(data, fixed=None, fresh=False):
    """fixed：调用方已核过的启动参数，不传用固定起法。fresh：调用方自己防重复，每次都真开新的，不拿也不留 30 秒内的旧结果。"""
    if not _valid(data):
        return _reply(400, error='请选择有效的会话类型、位置及名称')
    if not _LOCK.acquire(blocking=False):
        return _reply(409, error='正在新建会话，请稍候')
    try:
        own = ai.can(data['runtime'], 'launch')  # 接入插件自己管启动和防重复
        key, now = (os.path.realpath(data['cwd']), data['runtime']), time.monotonic()
        for old in [k for k, (at, _) in _RECENT.items() if now - at >= _REPEAT_SECONDS]:
            del _RECENT[old]
        if not own and not fresh and key in _RECENT:
            return _RECENT[key][1]
        try:
            locations, panes = _inventory()
        except (OSError, RuntimeError) as e:
            return _reply(503, error=str(e))
        if not any(loc['workspace'] == data['workspace'] and loc['cwd'] == os.path.realpath(data['cwd']) for loc in locations):
            return _reply(400, error='该 space 或项目位置已不可用，请重新选择')
        launch_data = data
        wt_branch = ''
        if data.get('worktree'):
            try:
                wt_path, wt_branch = _make_worktree(os.path.realpath(data['cwd']), data.get('branch', ''), data['name'])
            except ValueError as e:
                return _reply(400, error=str(e))
            except RuntimeError as e:
                return _reply(502, error=str(e))
            launch_data = {**data, 'cwd': wt_path}
        if own:
            code, result = ai.call(launch_data['runtime'], 'launch', launch_data, panes, _run, _new_pane)
            if wt_branch and code == 201:
                result = {**result, 'worktree': launch_data['cwd'], 'branch': wt_branch}
            return _reply(code, **result)
        result = _start(launch_data, panes, fixed)
        if wt_branch and result[0] == 201:
            body = json.loads(result[1])
            body['worktree'], body['branch'] = launch_data['cwd'], wt_branch
            body['message'] = (body.get('message') or '已启动') + f'（工作树 {wt_branch}）'
            result = (201, json.dumps(body, ensure_ascii=False))
        if not wt_branch and not fresh:
            _RECENT[key] = time.monotonic(), result
            while len(_RECENT) > _LIMIT:
                del _RECENT[next(iter(_RECENT))]
        return result
    finally:
        _LOCK.release()


def get(handler, path):
    result = options() if path == '/sessions/new/options' else _reply(404, error='not found')
    handler.reply(*result, 'application/json')
    return True


def post(handler, path):
    result = create(handler._json(32768)) if path == '/sessions/new' else _reply(404, error='not found')
    handler.reply(*result, 'application/json')
    return True
