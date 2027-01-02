"""新建 OpenCode：原生首条消息 + 只读应用回执 + 未知投递持久去重。"""
import json, os, time, uuid
from pathlib import Path
from urllib.parse import quote

import tower_plugins.ai_opencode.attempt as attempts
from tower_plugins.ai_opencode.receipt import accepted

WAIT_SECONDS, POLL_SECONDS = 120, 0.5
REPEAT_SECONDS = 30


def _unknown(record, message='首条消息接收未确认', path=None):
    location = '；投递记录：' + str(path) if path else ''
    return 502, dict(error=message + '；原创建结果已保留，请核对原会话；重试只查询，不重新投递' + location,
                     pane=record.get('pane'), tab=record.get('tab'), attempt=str(path) if path else None)


def _success(record):
    return 201, dict(pane=record['pane'], session=record['session'], message='首条消息已接收',
                     url='/s/' + quote(record['pane'], safe=''))


def _timed(run, deadline):
    def call(*args, timeout=10):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('投递验收等待已超时')
        return run(*args, timeout=min(timeout, remaining))
    return call


def _start(data, panes, record, path, run, new_pane, environment):
    args = ['tab', 'create', '--workspace', data['workspace'], '--cwd', record['cwd'],
            '--label', data['name'].strip() or 'OpenCode · 新会话', '--no-focus', *environment]
    created = run(*args, timeout=15)
    tab = created.get('tab')
    record['tab'] = tab.get('tab_id') if isinstance(tab, dict) else None
    attempts.save(path, record)
    record['pane'] = new_pane(created, data, panes, run=run)
    attempts.save(path, record)
    run('agent', 'start', record['name'], '--kind', 'opencode', '--pane', record['pane'],
        '--', '--model', 'deepseek/deepseek-flash', '--prompt=' + data['prompt'], timeout=45)


def _wait(record, prompt, run, deadline):
    if not record.get('pane'):
        return None
    while True:
        sid = accepted(record, prompt, run)
        if sid:
            return sid
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(POLL_SECONDS, remaining))


def _reserve(data, environment, path, deadline):
    prepared = environment()
    if time.monotonic() >= deadline:
        raise RuntimeError('OpenCode 状态准备超时')
    record = dict(fingerprint=attempts.fingerprint(data), state='unknown', workspace=data['workspace'],
                  cwd=os.path.realpath(data['cwd']), started_ms=int(time.time() * 1000),
                  name='tower-oc-' + uuid.uuid4().hex[:23], pane=None, tab=None)
    attempts.save(path, record)
    return record, prepared


def _safe_rejection(record, error):
    return (not record.get('pane') and not record.get('tab') and
            getattr(error, 'command', None) == ('tab', 'create') and
            getattr(error, 'code', None) in {'workspace_not_found', 'invalid_env'})


def _create(data, panes, run, new_pane, environment, path, record, deadline):
    if record and record['state'] == 'accepted':
        if time.time() - record['accepted_at'] < REPEAT_SECONDS:
            return _success(record)
        record = None
    if record and record['state'] == 'failed':
        record = None
    if record is None:
        record, prepared = _reserve(data, environment, path, deadline)
        try:
            _start(data, panes, record, path, run, new_pane, prepared)
        except (OSError, RuntimeError, ValueError, TypeError) as error:
            if _safe_rejection(record, error):
                record.update(state='failed', failure_code=error.code)
                attempts.save(path, record)
                return 502, dict(error='创建前校验未通过（' + error.code + '）；尚未创建会话，可修复后重试',
                                 pane=None, tab=None, attempt=str(path))
            # 其它错误可能已有副作用，仍核同一 pane 的应用回执。
    sid = _wait(record, data['prompt'], run, deadline)
    if sid:
        record.update(state='accepted', session=sid, accepted_at=time.time())
        attempts.save(path, record)
        return _success(record)
    attempts.save(path, record)
    return _unknown(record, path=path)


def environment():
    root = Path(os.environ.get('TOWER_OPENCODE_LAUNCH_STATE') or
                Path(__file__).resolve().parents[2] / '.local/opencode-state')
    state = root / 'default'
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    (state / 'opencode').mkdir(exist_ok=True, mode=0o700)
    path = state / 'opencode/model.json'
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    variants = data.get('variant') if isinstance(data.get('variant'), dict) else {}
    data['variant'] = {**variants, 'deepseek/deepseek-flash': 'high'}
    path.write_text(json.dumps(data))
    return ['--env', 'XDG_STATE_HOME=' + str(state.resolve())]


def launch(data, panes, run, new_pane):
    return create(data, panes, run, new_pane, environment)


def create(data, panes, run, new_pane, environment):
    """调用者仅传经过校验的数据；未知重复请求不执行任何创建或输入命令。"""
    deadline, path = time.monotonic() + WAIT_SECONDS, None
    try:
        path = attempts.record_path(data)
        with attempts.locked(data) as (path, record):
            return _create(data, panes, _timed(run, deadline), new_pane, environment, path, record, deadline)
    except BlockingIOError:
        return 409, dict(error='同一首条消息正在验收，请稍候')
    except (OSError, RuntimeError, ValueError, TypeError):
        if path is not None and not path.exists():
            return 502, dict(error='OpenCode 状态准备失败；尚未创建会话，可修复后重试', pane=None, tab=None)
        return _unknown({}, '原投递记录无法确认，未重新创建', path)
