"""台账入口拥有的固定关闭协议；不接受调用方流水或回调。"""
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

PROTOCOL = 'tower.tasks.close-line/v1'
CODE_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = CODE_ROOT / 'skills/central-hub/scripts'
CLOSEOUT_DIR = CODE_ROOT / 'tower_plugins/hub/closeout'


def capabilities():
    return dict(protocol=PROTOCOL, scope='company-through-tasks-lock',
                code_root=str(CODE_ROOT), id_schema_version=2)


def checker():
    """只载入安装代码根的固定模块；数据根/manifest 不能提供可执行路径。close_line_* 里的包内模块走正常 import。"""
    for name in ('close_line_adapter', 'close_line'):
        allowed = {(SCRIPTS / f'{name}.py').resolve(), (CLOSEOUT_DIR / f'{name}.py').resolve()}
        module = sys.modules.get(name)
        if module is not None:
            if Path(module.__file__).resolve() not in allowed:
                raise ValueError(f'拒绝非安装代码：{name}')
            continue
        path = CLOSEOUT_DIR / f'{name}.py'
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules['close_line']


def response(code, **fields):
    return dict(protocol=PROTOCOL, complete=False, exit_code=code, done=[], pending=[], **fields)


def command(api, args):
    if args.protocol != PROTOCOL:
        return response(2, error='unsupported_protocol')
    root = Path(args.data_root).resolve()
    ledger = root / '.local/tasks.json'
    if not ledger.is_file():
        return response(2, error='显式数据根缺 tasks.json，拒绝创建新台账')
    old = {key: os.environ.get(key) for key in ('TOWER_TASKS_FILE', 'TOWER_PIN_LOCK', 'TOWER_SESSION_META_FILE')}
    os.environ.update(TOWER_TASKS_FILE=str(ledger),
                      TOWER_PIN_LOCK=old['TOWER_PIN_LOCK'] or str(root / '.local/pin-refresh.lock'),
                      TOWER_SESSION_META_FILE=old['TOWER_SESSION_META_FILE'] or str(root / '.local/session-meta.json'))
    try:
        # _with_lock 自持唯一旧锁；锁内只写 closed 与 receipt，TG/pin/pane 在释放后由 finish 做。
        result = api._with_lock(lambda data: locked(api, args, root, data))
        post = result.pop('_post', None)
        out = post() if post else result
        if out.get('complete') or out.get('exit_code') == 0:
            from tower_app.features.web.core import session_meta
            session_meta.clear(pane_id=args.expected_pane)
        return out
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def locked(api, args, root, ledger):
    from tower_plugins.hub.ledger.task_close_flow import CloseFlow
    check = checker()
    manifest = check.load_json(args.manifest)
    expected = dict(id=str(args.id), pane=args.expected_pane, created=args.expected_created)
    from tower_plugins.hub.closeout import close_line_identity as identity
    pool = [t for t in ledger['tasks'] if str(t.get('id')) == str(args.id)]
    hits = identity.matches(pool, expected)
    try:
        # 先按原始身份筛，再严格校验选中的目标；同号残缺历史项不参与。
        ok = (len(hits) == 1 and identity.bound(manifest.get('identity', {})) == expected and
              identity.bound(hits[0]) == expected)
    except ValueError:
        ok = False
    if not ok:
        return response(3, error='identity_mismatch/ambiguous_identity')
    task = hits[0]
    if task.get('state') == 'closed' and any(t is not task and t.get('state') != 'closed' for t in pool):
        return response(3, error='编号已被新线复用，拒绝旧请求')
    if any(t is not task and t.get('pane') == task['pane'] for t in ledger['tasks']):
        return response(3, error='pane 身份已复用，拒绝关闭')
    fingerprint = hashlib.sha256(json.dumps(manifest, sort_keys=True,
                                           ensure_ascii=False).encode()).hexdigest()
    progress = task.get('close_line')
    if progress and (progress.get('protocol') != PROTOCOL or progress.get('identity') != expected or
                     progress.get('manifest_digest') != fingerprint):
        return response(3, error='关线进度身份或 manifest 已变化，需人工核实')
    if (progress and (progress.get('closed_receipt') or 'tasks' in progress.get('done', []))
            and task.get('state') != 'closed'):
        return response(3, error='原 closed 状态已被更改，拒绝把旧进度当完成')
    results = check.check(root, args.id, manifest, actor=args.actor, apply=True,
                          ledger=ledger, installed=capabilities())
    errors = [f'{name}：{detail}' for name, ok, detail in results if not ok]
    if errors:
        return response(2, error='；'.join(errors))
    _, display = identity.resolve(ledger['tasks'], check.markdown(root), args.id, expected)
    if not progress:
        progress = dict(protocol=PROTOCOL, identity=expected, manifest_digest=fingerprint, done=[])
        task['close_line'] = progress
    flow = CloseFlow(api, root, ledger, task, manifest, display)
    result = flow.run_locked(progress)
    return result if result is not None else dict(_post=lambda: flow.finish(progress))
