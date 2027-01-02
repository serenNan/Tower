"""上级解析：会话级绑定 -> pane 级锚点绑定 -> 台账 hub 映射；解析不到就拒，不按名字猜、不代发。"""
import json
import os
import sqlite3
import sys
from pathlib import Path
from tower_app.features.web.core import fail_log

HUB_FALLBACK = {'fix': 'work', 'general': 'work', 'company': 'work'}
# 分类 -> 总管会话名（精确名字，不做模糊匹配）；提示语用现行名，匹配认 HUB_ALIASES 里的全部旧名
HUB_NAMES = {'work': '工作总管', 'personal': '个人总管'}
HUB_ALIASES = {'work': ('工作总管',), 'personal': ('个人总管', '想法总管')}
ANCHOR_KEYS = ('terminal_id', 'workspace_id', 'tab_id')


def _db_path():
    override = os.environ.get('TOWER_AGENT_MESSAGES_DB')
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[2] / '.local' / 'agent-messages.sqlite3'


def _rows(sql, params=()):
    """读消息库 -> 行列表；库不存在或读不了返回 None（不拿空当「没有上级」）。"""
    path = _db_path()
    if not path.exists():
        return None
    try:
        con = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, params)]
        finally:
            con.close()
    except sqlite3.Error:
        fail_log.note()
        return None


def _peer_by_pane(peers, pane):
    return next((p for p in peers or [] if p.get('pane') == pane), None)


def _same_anchor(a, b):
    """锚点是否指向同一个窗口/工作区/tab。"""
    return all(str(a.get(k) or '') == str(b.get(k) or '') for k in ANCHOR_KEYS)


def _from_session(child):
    rows = _rows('SELECT * FROM agent_parents WHERE child_session=?', (child,))
    if rows is None:
        return {'verdict': 'refuse', 'reason': '上级登记数据库读不到，不能判定无上级'}
    if not rows:
        return None
    return {'parent_session': rows[0]['parent_session'], 'via': 'agent_parents'}


def _from_pane(child, peers):
    """父 SID 过期很常见：登记的是「哪个窗口」，所以锚点一致就算同一个上级；锚点变了就拒。"""
    rows = _rows('SELECT * FROM agent_pane_parents WHERE child_pane=?', (child,))
    if rows is None:
        return {'verdict': 'refuse', 'reason': '上级登记数据库读不到，不能判定无上级'}
    if not rows:
        return None
    row = rows[0]
    if str(row.get('invalid_reason') or '').strip():
        return {'verdict': 'refuse', 'reason': f'pane 归属已失效：{row["invalid_reason"]}'}
    try:
        parent_anchor = json.loads(row.get('parent_anchor') or '{}')
    except ValueError:
        return {'verdict': 'refuse', 'reason': 'pane 归属里的父锚点坏了，解析不到上级'}
    # 候选里先排掉自己：自己的终端/工作区/tab 跟登记的父锚点常常一样
    candidates = [p for p in peers or [] if p.get('pane') != child and p.get('session_id')]
    if not candidates:
        return {'verdict': 'refuse', 'reason': '当前发现结果里没有候选上级，解析不到上级'}
    by_pane = _peer_by_pane(candidates, parent_anchor.get('pane'))
    if by_pane is not None:
        if not _same_anchor(by_pane, parent_anchor):
            return {'verdict': 'refuse', 'reason': '登记里的父窗口锚点已经变了，不是同一个上级'}
        return {'parent_session': by_pane['session_id'], 'parent_pane': by_pane.get('pane'),
                'via': 'agent_pane_parents'}
    same = [p for p in candidates if _same_anchor(p, parent_anchor)]
    if len(same) == 1:
        return {'parent_session': same[0]['session_id'], 'parent_pane': same[0].get('pane'),
                'via': 'agent_pane_parents'}
    if same:
        return {'verdict': 'refuse', 'reason': '登记的父窗口锚点命中多个候选，判不了是哪个上级'}
    return {'verdict': 'refuse', 'reason': '登记里的父窗口锚点已经变了或窗口没了，解析不到上级'}


def _configured_hubs():
    """手工覆盖：TOWER_HUB_SESSIONS 的 {work: sid}；没配或配坏就当没配。"""
    raw = os.environ.get('TOWER_HUB_SESSIONS')
    if not raw:
        return {}
    try:
        got = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(got, dict):
        return {}
    return {str(k): str(v) for k, v in got.items() if v}


def _from_hub_name(key, peers):
    """按精确名字在在线会话里找该分类的总管；重名或不在线都给原因交用户确认。

    peers 为 None 说明这轮没有发现结果（不是「总管不在线」），不拿未知当缺席。
    """
    names = HUB_ALIASES.get(key, ())
    name = HUB_NAMES.get(key)
    if not name or peers is None:
        return None
    hits = [p for p in peers if str(p.get('name') or '').strip() in names and p.get('session_id')]
    if len(hits) == 1:
        return {'parent_session': hits[0]['session_id'], 'parent_pane': str(hits[0].get('pane') or ''),
                'via': 'hub_name'}
    note = f'{name}有多个同名会话，改由你确认' if hits else f'{name}不在线，改由你确认'
    return {'verdict': 'refuse', 'reason': note, 'approval_note': note}


def _from_hub(hub, peers=None):
    key = HUB_FALLBACK.get(str(hub or ''), hub)
    configured = _configured_hubs()
    if configured.get(key):
        return {'parent_session': configured[key], 'via': 'hub_config'}
    found = _from_hub_name(key, peers)
    if found:
        return found
    return {'verdict': 'refuse', 'reason': '解析不到真实上级（会话和窗口都没登记父子，也找不到在线总管）：'
                                           '请上级手工接手，不按名字猜'}


def _manager(route, peers):
    parent = next((p for p in peers or [] if p.get('session_id') == route['parent_session']), {})
    return {'verdict': 'ok', 'approval_kind': 'manager', **route,
            'parent_pane': str(route.get('parent_pane') or parent.get('pane') or ''),
            'parent_runtime': str(parent.get('runtime') or '')}


def resolve(pane='', session='', peers=None, hub='', numberless=False):
    """-> {verdict:'ok'|'refuse', parent_session, parent_pane?, via?, reason?}。"""
    if not str(session or '').strip():
        return {'verdict': 'refuse', 'reason': '拿不到调用方的真实会话身份，不能解析上级'}
    got = _from_session(str(session))
    if got and got.get('verdict') != 'refuse':
        candidate = next((p for p in peers or [] if p.get('session_id') == got['parent_session']), None)
        if peers is not None:
            pane_parent = _from_pane(str(pane), peers)
            if pane_parent and (pane_parent.get('verdict') == 'refuse' or pane_parent.get('parent_session') != got['parent_session']):
                return {'verdict': 'refuse', 'reason': '会话与 pane 父子登记冲突或失效'}
            if candidate is None:
                return {'verdict': 'refuse', 'reason': '已登记上级离线，不能转用户确认'}
        return _manager({**got, 'parent_pane': (candidate or {}).get('pane', '')}, peers)
    if got:
        return got
    got = _from_pane(str(pane), peers)
    if got:
        if got.get('verdict') == 'refuse':
            return got
        return _manager(got, peers)
    if hub:
        got = _from_hub(hub, peers)
        if got.get('verdict') != 'refuse':
            return _manager(got, peers)
        return {'verdict': 'ok', 'parent_session': '', 'approval_kind': 'user', 'via': 'no_registration',
                'approval_note': str(got.get('approval_note') or '没解析到总管，改由你确认')}
    return {'verdict': 'ok', 'parent_session': '', 'approval_kind': 'user', 'via': 'no_registration',
            'approval_note': ''}


def commands(park_id, generation, doc=''):
    """上级要跑的两条命令，路径与参数都填好，可直接粘。"""
    import shlex
    from pathlib import Path

    cli = Path(__file__).resolve().parents[2] / 'skills/central-hub/scripts/park_receipt_cli.py'
    py, doc_arg = sys.executable or 'python3', shlex.quote(str(doc or '<交接文档路径>'))
    ready = ' '.join([shlex.quote(py), shlex.quote(str(cli)), 'ready',
                      '--park-id', shlex.quote(str(park_id)), '--generation',
                      shlex.quote(str(generation)), '--doc', doc_arg])
    again = ' '.join([shlex.quote(py), shlex.quote(str(cli)), 'continue',
                      '--park-id', shlex.quote(str(park_id))])
    return [ready, again]


def request_args(park_id, generation, sender, real=None, parent='', doc=''):
    """给上级发停放请求的内容：可直接粘的两条命令 + 一句「ready 之后你在非源窗口自动 continue」。

    停放不是「推进到文档就算完」：关窗与释放编号必须在别的窗口里做，所以这句话必须随消息送出去。
    """
    real = str(real or sender or '')
    if not real or str(sender or '') != real:
        return {'verdict': 'refuse', 'reason': '发送身份必须是调用方自己的真实会话，不能代发/伪造'}
    if not str(parent or '').strip():
        return {'verdict': 'refuse', 'reason': '没有上级会话可发'}
    key = f'park:{park_id}:request:{generation}:v1'
    ready, again = commands(park_id, generation, doc)
    text = (f'请接手停放 {park_id}（代次 {generation}）。\n'
            f'1. 请审读子会话已提交的交接文档；ready 仅确认，不改作者：\n{ready}\n'
            f'2. ready 之后请**在非源窗口**（不是被停放的会话窗口）自动执行下面这条，'
            f'不要等用户手工跑、也不要只推进到文档就当成停好了：\n{again}\n'
            f'它做完 校验→保号→关窗复核→释放编号 才算停放完成；中途失败会停在原地，可原地重试。')
    return {'verdict': 'ok', 'text': text, 'commands': [ready, again],
            'idempotency_key': key, 'parent_session': str(parent)}
