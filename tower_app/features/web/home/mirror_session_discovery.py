"""会话发现构造；复用既有 pane/workspace 快照，不为父子关系另跑 CLI。"""
import json

import tower_app.features.sessions.ai as ai
from tower_app.features.web.core import fail_log, mirror_plugins

RUNTIMES = {'claude', 'codex', 'opencode', 'pi', 'agy'}
_INTERNAL_LABELS = frozenset({'agy-quota'})  # 后台临时采集窗口，不进左侧会话列表


def session_id(p):
    """herdr pane -> 会话 id。有的工具（如 Pi）报的是会话文件路径，id 是文件名「时间_id.jsonl」的后半段。"""
    if ai.can(p, 'sid'):  # 会话号由工具自己生成、herdr 报不出
        return ai.call(p, 'sid', p.get('pane_id'), (p.get('agent_session') or {}).get('value'))
    sid = (p.get('agent_session') or {}).get('value')
    if isinstance(sid, str) and '/' in sid:
        sid = sid.rsplit('/', 1)[-1].removesuffix('.jsonl').rsplit('_', 1)[-1]
    return sid


def _rows(api, suggested=None):
    """每个窗口是谁：-> (herdr 原始窗口, [(分组, [行])])，发现失败给 (…, None)。不读聊天记录全文、不判父子。"""
    available = True
    try:
        panes = json.loads(api.pb._herdr('pane', 'list'))['result']['panes']
        spaces = json.loads(api.pb._herdr('workspace', 'list'))['result']['workspaces']
    except Exception:
        fail_log.note()
        panes, spaces, available = [], [], False
    order = {w['workspace_id']: (w.get('number',99),w.get('label','')) for w in spaces}
    groups = {}
    from tower_app.features.sessions import session_wake
    sleeping, pending = session_wake.list_sleeping(), session_wake.list_pending()
    for p in panes:
        if (p.get('label') or '').strip() in _INTERNAL_LABELS:
            continue
        pid = p['pane_id']
        snap = sleeping.get(pid)
        sid = session_id(p)
        if pid in pending:  # 刚点过休眠：助手已退出的补成休眠，免得从列表里消失
            try:
                snap = session_wake.settle_pending(pending[pid], agent=p.get('agent'), sid=sid, status=p.get('agent_status')) or snap
            except Exception:  # 一条坏记录、写盘失败都不能让整张列表出不来
                fail_log.note()
        if sid and snap and p.get('agent') in RUNTIMES:
            session_wake.clear_snapshot(pid)
            snap = None
        if not sid and (p.get('agent') not in RUNTIMES or session_wake.waking(snap)):
            if not snap:
                continue
            row = dict(id=pid, name=snap.get('name') or p.get('label') or pid,
                       status=session_wake.SLEEP_STATUS, color='var(--faint)',
                       sid=snap.get('sid'), agent=snap.get('runtime'),
                       cwd=snap.get('cwd') or p.get('cwd'), terminal_id=p.get('terminal_id'),
                       scroll=p.get('scroll'), workspace_id=snap.get('workspace_id') or p.get('workspace_id'),
                       tab_id=snap.get('tab_id') or p.get('tab_id'),
                       identity_pending=False, sleeping=True,
                       model=snap.get('model') or '', effort=snap.get('effort') or '')
            groups.setdefault(row['workspace_id'], []).append(row)
            continue
        color, text = api.DOT.get(p.get('agent_status'), api.IDLE)
        name = p.get('label') or p.get('terminal_title_stripped') or pid
        row = dict(id=pid, name=name, status=text, color=color, sid=sid,
                   agent=p.get('agent'), cwd=p.get('cwd'), terminal_id=p.get('terminal_id'),
                   scroll=p.get('scroll'), workspace_id=p.get('workspace_id'), tab_id=p.get('tab_id'),
                   identity_pending=not bool(sid))
        if sid and p.get('agent')!='opencode' and p.get('agent_status') in ('idle','done') and api.appr.waiting_ask(row):
            row.update(status=api.appr.BLOCKED,color=api.DOT['blocked'][0])
        if suggested and row['status'] in ('空闲', '做完') and suggested(row):
            row['sleep_suggested'] = True
        groups.setdefault(p.get('workspace_id'),[]).append(row)
    groups = [(order.get(w,(99,w or '未分组'))[1],groups[w])
              for w in sorted(groups,key=lambda w:order.get(w,(99,'')))]
    for key in ai.keys():
        if ai.can(key, 'merge_sessions'):
            ai.call(key, 'merge_sessions', panes, groups)
    return panes, groups if available or groups else None


def identities(api):
    """只认窗口身份的快路：行数、会话号、名字、状态与 build 一致，不算归属、后台任务、额度、分类。

    登记父子、发消息每次都新开进程，走 build 要把所有会话的记录从头扫一遍，会话越长越慢。"""
    panes, groups = _rows(api)
    if groups is None:
        return None
    hidden = api.mirror_codex.native_helpers(panes, groups)
    return [(space, keep) for space, ps in groups if (keep := [p for p in ps if p['id'] not in hidden])]


def build(api):
    # 插件给的判断函数：这一行要不要标「建议休眠」
    panes, groups = _rows(api, mirror_plugins.ask('session.sleep_suggested', default=None, safe=True))
    if groups is None:
        return None
    groups = api.mirror_parent.link(api.mirror_codex.attach,panes,groups)
    api.mirror_category.annotate(panes,groups)
    api.mirror_parent.inherit_hubs(groups)
    _builtin_subs(groups)
    import tower_app.features.web.home.mirror_docs_index as mirror_docs_index
    from tower_app.features.web.home import line_status
    line_status.annotate(groups, mirror_docs_index.by_pane())
    from tower_app.features.web.core import mirror_plugins as plugins
    plugins.ask("quota.line_cost_annotate", groups, safe=True)
    plugins.ask("quota.note_live", groups, safe=True)
    return groups


def _builtin_subs(groups):
    """给 Claude 行挂内置 subagent（Agent 工具后台派出、没有 pane）：running() 自带目录缓存，
    这里又跑在 2 秒发现快照里，左栏热路径不会每次请求都扫目录。没有在跑的不写字段。"""
    from tower_app.features.web.core.mirror_transcript import transcript_path
    import tower_app.features.web.chat.mirror_subagents as sa
    for _, ps in groups:
        for p in ps:
            if not p.get('sid') or not ai.fact(p, 'AGENTS'):
                continue
            try:
                subs = sa.running(transcript_path(p))
            except Exception:  # 左栏不能因为一个坏目录挂掉
                fail_log.note()
                subs = []
            if subs:
                p['builtin_subs'] = subs
