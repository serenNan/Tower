"""桌面会话通知：按 pane 替换，按事件 ID 移除；看过就移除，不留已读。"""
import fcntl, json, os, time, uuid
from pathlib import Path

from tower_app.features.web.core import safe_save
from tower_app.features.sessions.todo.draft_redact import redact
from tower_app.features.web.core import mirror_docs as docs


def _path():
    return Path(os.environ.get('TOWER_NOTIFY_INBOX') or docs.main_repo() / '.local/notify-inbox.json')


def _valid(item):
    return (isinstance(item, dict) and set(item) - {'quiet'} == {'id', 'pane', 'name', 'kind', 'body', 'ts'}
            and all(isinstance(item[key], str) for key in ('id', 'pane', 'name', 'kind', 'body'))
            and isinstance(item['ts'], (int, float)) and 0 <= item['ts'] < 1e12)


def _load(path):
    try:
        rows = json.loads(path.read_bytes())
    except (FileNotFoundError, ValueError, RecursionError):
        return []
    if not isinstance(rows, list):
        return []
    # 旧格式带已读标记：已读的不再要，未读的去掉标记照常留
    rows = [row for row in rows if isinstance(row, dict) and not row.pop('read', False)]
    return [row for row in rows if _valid(row)][:50]


def _result(items):
    return json.dumps(dict(items=items, unread=len(items)))


def items():
    return _load(_path())


def get():
    return _result(items())


def _update(op, target):
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        items = _load(path)
        if op == 'add':
            items = [target] + [item for item in items if item['pane'] != target['pane']][:49]
        elif op == 'clear':
            items.clear()
        else:
            items = [item for item in items if item['id'] != target]
        safe_save.write(path, json.dumps(items).encode())
        return _result(items)


def add(pane, name, kind, body, quiet=False):
    """quiet：以前弹过、只是放回列表的；桌面壳看到它就不再弹。"""
    try:
        _update('add', dict(id=uuid.uuid4().hex, pane=pane, name=redact(name), kind=kind,
                            body=redact(body), ts=time.time(), **({'quiet': True} if quiet else {})))
    except OSError as error:
        print(f'[mirror] 通知入列失败，保留原推送：{type(error).__name__}', flush=True)


def dismiss(item_id):
    try:
        _update('dismiss', item_id)
    except OSError as error:
        print(f'[mirror] 过期通知没撤掉：{type(error).__name__}', flush=True)


def post(data):
    op = data.get('op') if isinstance(data, dict) else None
    if op == 'dismiss':
        valid = set(data) == {'op', 'id'} and isinstance(data['id'], str) and data['id'].strip()
    else:
        valid = op == 'clear' and set(data) == {'op'}
    if not valid:
        return 400, 'bad request'
    try:
        return 200, _update(op, data.get('id'))
    except OSError:
        return 503, '{"error":"通知保存失败"}'
