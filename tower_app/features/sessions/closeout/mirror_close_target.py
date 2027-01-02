"""会话页「关闭会话」的目标解析与执行：普通会话只关当前 pane，任务线只发固定收尾指令。

为什么必须自己判一遍身份：同一个菜单项要服务两种会话。普通会话（台账里没有未关闭的同 pane 记录）
可以直接关窗；任务线必须走既有 close-line 协议（本会话自查 → 上级复核执行），前端直关会漏掉归档、
公司状态与台账关闭。判不出来的时候宁可拒绝，也不能降级成普通关闭。

三条纪律：
1. 台账读不到就是「不知道」，不是「没有」——`OSError/ValueError/...` 一律折成拒绝，与 task_close_protocol 的 fail-closed 一致。
2. 身份在 GET 与 POST 之间绑定，执行前用**当下**的会话快照（force，绕开 2 秒发现缓存）与当下台账重算一次逐字段比对。
3. 台账里登记的 session / anchor.session / anchor.terminal 只要有一处与实际会话矛盾，就拒绝——那是「这条线换了窗口」的信号。

执行层面刻意只做两件事：herdr 三段关窗，或向目标会话发一条固定用户指令。不删聊天记录、不改台账、不批量关。
"""
import json
import os
import re
import subprocess
import threading
import time

from tower_app.features.web.core import fail_log
from tower_app.features.web.core.mirror_session_id import PANE_RE

# 固定用户指令：与用户在聊天框里打这句话等价，由目标会话按 skills/close-line 自查后向上级请求关线。
CLOSE_TEXT = '收尾关掉本会话'
BODY_KEYS = ('kind', 'pane', 'sid', 'task_id', 'created')
BODY_MAX = 4096  # 五个字符串字段，留足余量但别让人拿超大 body 撑
DONE_TTL, INFLIGHT_TTL = 600.0, 120.0  # 成功/未确认的记忆时长；在途超时兜底（线程异常死掉时不永久卡住）
_STATE, _LOCK = {}, threading.Lock()
DONE, INFLIGHT, UNCONFIRMED = 'done', 'inflight', 'unconfirmed'
NOTES = {
    'ordinary': '结束这个会话：窗口会关掉，聊天记录和工作目录都保留。',
    'task': '任务线：这里只是发起收尾请求，由上级复核后关线，不会直接关窗口。',
}
_MISSING = object()


def _herdr():
    return os.environ.get('HERDR_BIN_PATH') or os.path.expanduser('~/.local/bin/herdr')


def _agent_label(agent):
    return {'claude': 'Claude Code', 'codex': 'Codex', 'opencode': 'OpenCode', 'pi': 'pi', 'agy': 'agy'}.get(
        str(agent or ''), str(agent or '会话'))


def _snapshot():
    """当下会话快照：force 绕开 2 秒发现缓存，确认前复核身份必须看实时的。"""
    import tower_app.features.web.chat.mirror_sessions as sess
    try:
        groups = sess.sessions(force=True)
    except TypeError:  # 既有桩把 sessions 换成无参 lambda
        groups = sess.sessions()
    return groups or []


def _pane_now(pane_id):
    for _, panes in _snapshot():
        for pane in panes:
            if pane.get('id') == pane_id:
                return pane
    return None


def ledger_rows():
    """未关闭的台账记录；读不到必须抛，不许吞成空列表（吞成空 = 把任务线降级成普通线直接关掉）。"""
    import tower_app.features.web.home.mirror_docs_index as dix
    raw = json.loads(dix.tasks_path().read_text(encoding='utf-8'))
    rows = raw.get('tasks') if isinstance(raw, dict) else None
    if not isinstance(rows, list) or any(not isinstance(t, dict) for t in rows):
        raise ValueError('台账 tasks 不是对象列表')
    return [t for t in rows if t.get('state') != 'closed']


def _pane_of(task):
    return str(task.get('pane') or (task.get('anchor') or {}).get('pane') or '')


def _anchor(task):
    got = task.get('anchor')
    return got if isinstance(got, dict) else {}


def _identity_conflict(task, pane):
    """台账登记的会话身份（task.session / anchor.session / anchor.terminal）任一处与实际矛盾 -> 原因。
    任一处矛盾都说明「这条线换了窗口」或「pane 被复用」，不能照旧号关窗。"""
    anchor = _anchor(task)
    for label, expected, actual in (
            ('会话 ID', [task.get('session'), anchor.get('session')], pane.get('sid')),
            ('终端', [anchor.get('terminal')], pane.get('terminal_id'))):
        actual = str(actual or '').strip()
        for value in expected:
            value = str(value or '').strip()
            if value and actual and value != actual:
                return f'台账登记的{label}与实际会话不一致'
    return ''


def _resident(pane):
    """-> True 常驻、False 普通、None 判不出（分类表读不到）。三种都不能靠猜。"""
    try:
        import tower_app.features.web.home.mirror_category as category
        import tower_app.features.web.home.mirror_hub as hub
    except ImportError:
        return None
    names = {str(pane.get(k) or '').strip() for k in ('name', 'raw_name', 'label')}
    return any(hub.matches(n) or n in category.RESIDENT_HUBS for n in names if n)


def target(pane_id, pane=_MISSING, rows=_MISSING):
    """pane -> 目标详情；`ok=False` 时 `reason` 说明为什么不能关。

    pane / rows 只在测试里注入；生产一律现取快照与台账。
    """
    pane = _pane_now(pane_id) if pane is _MISSING else pane
    base = {'ok': False, 'pane': pane_id, 'kind': '', 'sid': '', 'terminal_id': '',
            'task_id': '', 'created': '', 'title': '', 'tool': '', 'note': ''}
    if not isinstance(pane, dict) or not pane:
        return dict(base, reason='这个会话已经不在了，可能已经关闭')
    base.update(sid=str(pane.get('sid') or ''), terminal_id=str(pane.get('terminal_id') or ''),
                title=str(pane.get('name') or ''), tool=_agent_label(pane.get('agent')))
    if not re.fullmatch(PANE_RE, str(pane_id or '')):
        return dict(base, reason='会话标识不合法')
    if pane.get('source') == 'desktop' or pane.get('readonly'):
        return dict(base, reason='Codex 桌面会话只读，请在 Codex 中关闭')
    resident = _resident(pane)
    if resident is None:
        return dict(base, reason='无法确认这个会话的归属，暂不关闭')
    if resident:
        return dict(base, reason='总管/常驻台会话不从这个入口关闭')
    if not base['sid']:
        return dict(base, reason='会话 ID 未就绪，暂时不能关闭')
    if rows is _MISSING:
        try:
            rows = ledger_rows()
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            return dict(base, reason=f'台账读不到（{exc}），不能判断这条会话能不能直接关')
    hits = [t for t in rows if t.get('state') != 'closed' and _pane_of(t) == pane_id]
    if len(hits) > 1:
        return dict(base, reason='台账里同一窗口有多条未关闭记录，身份不唯一')
    if not hits:
        return dict(base, ok=True, kind='ordinary', note=NOTES['ordinary'])
    task = hits[0]
    if task.get('id') in (None, '') or not str(task.get('created') or '').strip():
        return dict(base, reason='台账这条记录缺编号或创建时刻，身份不可复核')
    why = _identity_conflict(task, pane)
    if why:
        return dict(base, reason=why)
    title = str(task.get('title') or '').strip()
    return dict(base, ok=True, kind='task', task_id=str(task.get('id')),
                created=str(task.get('created')), title=title or base['title'],
                note=f'任务线 #{task.get("id")} {title}。'.strip() + NOTES['task'])


def _key(cur):
    return (cur['pane'], cur['sid'], cur['kind'], cur['task_id'], cur['created'])


def _claim(key):
    """原子占位：查重与标在途必须同一把锁，否则两个线程能同时通过检查各发一次收尾。-> 已占则返回旧态。"""
    now = time.monotonic()
    with _LOCK:
        for k, (state, at) in list(_STATE.items()):
            ttl = INFLIGHT_TTL if state == INFLIGHT else DONE_TTL
            if now - at >= ttl:
                _STATE.pop(k, None)
        seen = _STATE.get(key, (None, 0.0))[0]
        if seen is None:
            _STATE[key] = (INFLIGHT, now)
        return seen


def _mark(key, state):
    with _LOCK:
        _STATE[key] = (state, time.monotonic())


def _clear(key):
    """结果明确失败：清掉在途，允许用户重试（只对「确定没做成」的情况）。"""
    with _LOCK:
        _STATE.pop(key, None)


def reset():
    """测试用：清空去重记忆。"""
    with _LOCK:
        _STATE.clear()


BUSY = {INFLIGHT: '正在处理上一条关闭请求，请稍候',
        DONE: '这个会话已经关闭或已发起收尾，不要再点',
        UNCONFIRMED: '上次关闭结果未确认（可能已投递），请到 Mac 上确认，不要重复点'}


def _pane_session(p):
    """herdr pane 的会话身份：走发现层的归一逻辑，不自己解析 agent_session。

    pi 报的是会话文件路径（uuid 在文件名后半段），agy 根本不报、会话号由它自己生成后落到映射表/台账。
    自己按 `agent_session.value` 原样比会把这些运行时的会话全部误判成「身份已变」。
    """
    from tower_app.features.web.home import mirror_session_discovery as discovery
    try:
        got = discovery.session_id(p)
    except Exception:  # 归一读不到（未知运行时/映射表异常）：往下走老格式，不在这里猜
        fail_log.note()
        got = ''
    if isinstance(got, str) and got:
        return got
    raw = p.get('agent_session')  # 老格式：字符串，或直接给了 session/session_id
    if isinstance(raw, str) and raw:
        return raw
    return str(p.get('session') or p.get('session_id') or '')


def _herdr_list(pane_id):
    out = subprocess.run([_herdr(), 'pane', 'list'], capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise RuntimeError(f'herdr pane list 退出 {out.returncode}：{(out.stderr or "").strip()[:200]}')
    data = json.loads(out.stdout or '{}')
    panes = ((data.get('result') or {}).get('panes'))
    if not isinstance(panes, list) or any(
            not isinstance(p, dict) or not isinstance(p.get('pane_id'), str) or
            not re.fullmatch(PANE_RE, p['pane_id']) for p in panes):
        raise ValueError('herdr pane 列表格式不明')
    if len({p['pane_id'] for p in panes}) != len(panes):
        raise ValueError('herdr pane 列表重复身份')
    return [p for p in panes if p['pane_id'] == pane_id]


def _identity_now(hits, expect_sid, expect_terminal):
    """关前复核：列表里的会话身份必须还是 GET 时那一条（pane 号会被复用）。

    只比「两边都报了」的字段：运行时本来就不报会话号（agy 这类）时，拿终端号当独立凭据；
    两个字段都比不了就是「复核不了」，一律拒绝——不能因为 SID 缺就盲放。
    """
    if len(hits) > 1:
        raise ValueError('pane 多匹配')
    if not hits:
        return
    pane = hits[0]
    checked = 0
    for label, expected, actual in (('会话 ID', expect_sid, _pane_session(pane)),
                                    ('终端', expect_terminal, str(pane.get('terminal_id') or ''))):
        expected, actual = str(expected or ''), str(actual or '')
        if not (expected and actual):
            continue
        if expected != actual:
            raise ValueError(f'{label}已变（pane 可能被复用），不关这个窗口')
        checked += 1
    if not checked:
        raise ValueError('复核不了这个会话的身份（未报会话号也未报终端），不关这个窗口')


def close_pane(pane_id, expect_sid='', expect_terminal=''):
    """只关这一个 pane：关前要求唯一命中且身份不变，关后复核已消失；不碰聊天记录与工作目录。"""
    if os.environ.get('HERDR_PANE_ID') == pane_id:
        raise ValueError('不能关闭承载当前页面的会话')
    _identity_now(_herdr_list(pane_id), expect_sid, expect_terminal)
    out = subprocess.run([_herdr(), 'pane', 'close', pane_id], capture_output=True, text=True, timeout=30)
    if out.returncode:
        raise RuntimeError(f'herdr pane close 退出 {out.returncode}：{(out.stderr or "").strip()[:200]}')
    after = _herdr_list(pane_id)
    if after:  # 列表里已没有它才算关掉；还在就先报身份变了，再报没关掉
        _identity_now(after, expect_sid, expect_terminal)
        raise ValueError('关窗后这个会话仍在，尚未完成')


def _send_close(pane_id):
    """向任务线发固定指令；返回 (是否受理, 原因)。"""
    import tower_app.features.web.chat.mirror_sessions as sess
    try:
        code, body = sess.send(pane_id, CLOSE_TEXT)
    except Exception as exc:  # 投递过程抛异常 = 结果未知，不能当没发过
        return None, f'投递结果未确认：{str(exc)[:120]}'
    if code in (200, 202):
        return True, ''
    reason = body.get('reason') if isinstance(body, dict) else None
    text = str(reason or (body if isinstance(body, str) else '') or f'发送失败（{code}）')[:160]
    if code >= 500:
        return None, f'投递结果未确认（{code}）：{text}'
    return False, text


def execute(pane_id, body):
    """POST 确认：先重核身份，再关窗或发指令；重复请求不触发第二次动作。-> (code, payload)"""
    if not isinstance(body, dict) or any(k not in body for k in BODY_KEYS):
        return 400, {'ok': False, 'reason': '缺少身份字段'}
    cur = target(pane_id)
    if not cur['ok']:
        return 409, {'ok': False, 'reason': cur['reason']}
    for key in BODY_KEYS:
        sent = body.get(key)
        if not isinstance(sent, str) or sent != str(cur.get(key) or ''):
            return 409, {'ok': False, 'reason': '会话或台账身份已变化，请重新点一次入口'}
    key = _key(cur)
    seen = _claim(key)
    if seen:
        return 409, {'ok': False, 'reason': BUSY.get(seen, '请勿重复操作')}
    if cur['kind'] == 'ordinary':
        try:
            close_pane(cur['pane'], cur['sid'], cur['terminal_id'])
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            if isinstance(exc, (OSError, subprocess.SubprocessError)):  # 调外部命令失败：结果未知
                _mark(key, UNCONFIRMED)
            else:  # 身份/格式/自查拒绝：确定没做成
                _clear(key)
            return 502, {'ok': False, 'kind': 'ordinary',
                         'reason': f'进不去：{str(exc)[:200]}，请到 Mac 上确认窗口是否还在'}
        _mark(key, DONE)
        return 200, {'ok': True, 'kind': 'ordinary', 'closed': True,
                     'note': '会话已关闭，聊天记录和工作目录都保留'}
    ok, why = _send_close(cur['pane'])
    if ok:
        _mark(key, DONE)
        return 202, {'ok': True, 'kind': 'task', 'sent': True, 'task_id': cur['task_id'],
                     'note': '已发起收尾：这条会话会按关线协议自查并请上级复核，关线不由页面代做'}
    if ok is None:
        _mark(key, UNCONFIRMED)
    else:
        _clear(key)
    return 502, {'ok': False, 'kind': 'task', 'reason': why or '发送失败，请稍后再试'}
