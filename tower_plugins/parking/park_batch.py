"""总管用的批量停放：按台账编号或「多久没动」挑线，逐条走与网页按钮同一条流程。

为什么单独一份：`park_start.py` 只是薄入口，真正的挑选、资格重算、归属处理、发起都在这里，
复用 park_initiate（与 POST /s/<pane>/park 同一个实现），不另写一套停放。
默认只预览：只算不发，一条线不合格不影响别的线；`apply=True` 才真发起。
"""
import json
import os
import time

import tower_plugins.parking.mirror_park_state as state
import tower_plugins.parking.park_initiate as park_initiate
import tower_app.features.sessions.session_live as park_live
import tower_plugins.parking.park_route as park_route

QUIET = ('idle', 'done')
HUBS = park_route.HUB_NAMES
# 总管会话名 -> 归属：带 --as 的总管只停自己分类的线（含改名前后的别名）
HUB_OF_MANAGER = {name: hub for hub, names in park_route.HUB_ALIASES.items() for name in names}


def ledger_tasks():
    """台账里的任务列表；读不到返回 None（跟「没有任务」区分）。"""
    import tower_app.features.web.home.mirror_docs_index as dix
    try:
        return json.loads(dix.tasks_path().read_text(encoding='utf-8')).get('tasks', [])
    except (OSError, ValueError, AttributeError):
        return None


def _key(task_id):
    return str(task_id if task_id is not None else '').strip().lstrip('#').upper()


def find_task(tasks, wanted):
    """按编号找活动任务；编号按字面比（整数、字母、2B 这种都认），已关/已停放的不算。"""
    want = _key(wanted)
    for task in tasks or []:
        if isinstance(task, dict) and task.get('state') not in ('closed', 'parked') \
                and _key(task.get('id')) == want:
            return task
    return None


def litera(task):
    """台账里写着的归属（字符串）；没写或不认就是空串。"""
    got = str((task or {}).get('hub') or '')
    return got if got in HUBS else ''


def _effective(task):
    import tower_app.features.coordination.ledger.task_id as task_id
    try:
        return litera(task) or task_id.hub_of(task or {})
    except (ValueError, TypeError):
        return ''


def manager_of(value, peers=None):
    """--as 的会话名/会话 id -> ({'session','name','hub'}, 原因)。hub 为空表示不是已知总管。"""
    value = str(value or '').strip()
    if not value:
        return None, ''
    peers = state._peers() if peers is None else peers
    if peers is None:
        return None, '会话发现暂不可用，认不出 --as 是哪个会话'
    hits = [p for p in peers if value in (str(p.get('session_id') or ''), str(p.get('name') or ''))]
    if len(hits) != 1:
        why = '有多个同名会话，认不出 --as 是哪一个' if hits else f'找不到会话 {value}'
        return None, why
    peer = hits[0]
    name = str(peer.get('name') or '')
    return {'session': str(peer.get('session_id') or ''), 'name': name,
            'hub': HUB_OF_MANAGER.get(name.strip(), '')}, ''


def panes_all():
    """所有工作区的 pane 快照（herdr 只列当前工作区，所以先按工作区问一圈）。"""
    got = []
    for ws in park_live._run('workspace', 'list').get('workspaces') or []:
        if isinstance(ws, dict) and ws.get('workspace_id'):
            got += [p for p in park_live.panes(ws['workspace_id']) if p.get('pane_id')]
    return got


def _last_active(pane):
    """会话记录文件的修改时间；取不到返回 None。"""
    from tower_app.features.web.core.mirror_transcript import transcript_path
    session = pane.get('agent_session') or {}
    value = session.get('value')
    path = value if session.get('kind') == 'path' else (
        transcript_path({'sid': value, 'agent': pane.get('agent')}) if value else None)
    try:
        return os.stat(path).st_mtime if path else None
    except OSError:
        return None


def idle_pairs(tasks, panes, own_pane, hours):
    """超过 hours 小时没动且不在跑的线 -> [(task, pane_id)]；不动本窗口、常驻台、在跑/等审批的。"""
    by_pane = {t.get('pane'): t for t in tasks or [] if isinstance(t, dict)
               and t.get('state') not in ('closed', 'parked') and t.get('pane')}
    now, out = time.time(), []
    for pane in panes:
        task = by_pane.get(pane.get('pane_id'))
        if (not task or pane['pane_id'] == own_pane or pane.get('focused')
                or pane.get('agent_status') not in QUIET
                or not str(pane.get('label') or '').startswith('#')):
            continue
        active = _last_active(pane)
        if active is not None and now - active >= hours * 3600:
            out.append((task, pane['pane_id']))
    return out


def pick(numbers=(), hours=24, own_pane=''):
    """-> ([(task, pane|None)], 错误原因)。编号找不到也给一行（pane=None），不静默丢。"""
    tasks = ledger_tasks()
    if tasks is None:
        return [], '台账读不到'
    if numbers:
        got = []
        for number in numbers:
            task = find_task(tasks, number)
            got.append((task or {'id': _key(number), 'title': '', '_missing': True},
                        str((task or {}).get('pane') or '') if task else None))
        return got, ''
    try:
        return idle_pairs(tasks, panes_all(), own_pane, hours), ''
    except Exception as exc:  # herdr 读不到就不猜「没有空闲的线」
        return [], f'读不到窗口列表：{exc}'


def verdict(task, pane, hub='', boss=None):
    """一行 -> {'id','title','pane','ok','reason'}；不合格写清原因，不合并成一句。"""
    task = task or {}
    row = {'id': str(task.get('id') if task.get('id') is not None else _key(task.get('id'))),
           'title': str(task.get('title') or ''), 'pane': str(pane or ''), 'ok': False, 'reason': ''}
    if task.get('_missing') or task.get('id') is None:
        row['reason'] = '台账里没有这条线'
        return row
    mine = _effective(task)
    if boss and boss.get('hub') and mine and mine != boss['hub']:
        row['reason'] = f'不归你管（这条线归 {HUBS.get(mine, mine)}）'
        return row
    if not row['pane']:
        row['reason'] = '台账里没有窗口号，找不到这条线的会话'
        return row
    chosen = litera(task) or str(hub or '')
    if chosen not in HUBS:
        row['reason'] = '缺归属，加 --hub'
        return row
    code, info = park_initiate.check(row['pane'])
    row['ok'] = code == 202
    row['reason'] = '' if row['ok'] else str(info.get('reason') or '不能停')
    row['notice'] = str(info.get('notice') or '') if row['ok'] else ''
    return row


def rows(numbers=(), hours=24, hub='', as_=None, own_pane=''):
    """-> (rows, 错误原因, 发起人)。只算不发。"""
    boss, why = manager_of(as_)
    if why:
        return [], why, None
    picked, why = pick(numbers, hours, own_pane)
    if why:
        return [], why, boss
    return [verdict(task, pane, hub, boss) for task, pane in picked], '', boss


def apply(rows_, hub='', boss=None, unknown_ok=False):
    """真发起：逐条走 park_initiate.start（与网页按钮同一条），总管发起的顺带自动确认。

    有 notice（认不出后台命令）的先不发起，用户看过、带上 unknown_ok 才停。"""
    who = ({'kind': 'manager', 'session': boss['session'], 'name': boss['name']}
           if boss else dict(park_initiate.USER))
    out = []
    for row in rows_:
        if not row['ok']:
            out.append(dict(row, done=False))
            continue
        if row.get('notice') and not unknown_ok:
            out.append(dict(row, ok=False, done=False, reason=f'{row["notice"]}用户同意后加 --unknown-ok'))
            continue
        task = find_task(ledger_tasks() or [], row['id']) or {}
        code, got = park_initiate.start(row['pane'], litera(task) or str(hub or ''), initiated_by=who, seen=unknown_ok)
        row = dict(row, done=code == 202, park_id=str(got.get('park_id') or ''),
                   reason='' if code == 202 else str(got.get('notice') or got.get('reason') or '不能停'))
        if got.get('waiting_continue'):
            row['auto_note'] = '会话交完交接书就自动关窗放号'
        elif got.get('continue_note'):
            row['auto_note'] = str(got['continue_note'])
        out.append(row)
    return out


def line(row):
    """一行给用户看：编号 标题 → 会停 / 不能停：原因。"""
    head = f'#{row["id"]}' + (f' {row["title"]}' if row['title'] else '')
    if not row['ok']:
        return f'{head} → 不能停：{row["reason"]}'
    tail = f'已发起 {row["park_id"]}' if row.get('done') else row.get('reason') or ''
    if row.get('notice') and not row.get('done'):
        tail = '要先问用户：' + row['notice']
    if row.get('auto_note'):
        tail = f'{tail} · {row["auto_note"]}' if tail else str(row['auto_note'])
    return f'{head} → 会停' + (f'（{tail}）' if tail else '')
