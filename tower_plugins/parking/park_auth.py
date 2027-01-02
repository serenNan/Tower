"""回执身份只取调用者真实 pane 的 herdr 实况，不信命令行自报 SID。"""
import os
import tower_app.features.sessions.session_live as park_live


def current():
    pane = os.environ.get('HERDR_PANE_ID', '')
    live = park_live.pane_agent(pane) if pane else {}
    return dict(live, pane=pane)


def source(meta):
    origin, caller = meta['origin'], current()
    for key in ('pane', 'session', 'runtime', 'cwd'):
        if not origin.get(key) or str(caller.get(key) or '') != str(origin[key]):
            raise ValueError(f'提交来源身份不符：{key}')
    return caller['session']


def manager(meta, claimed=''):
    origin, caller = meta['origin'], current()
    parent = str(origin.get('parent_session') or '')
    if not parent or caller.get('session') != parent or caller.get('pane') == origin.get('pane'):
        raise ValueError('确认者不是这条线的真实上级')
    if claimed and claimed != parent:
        raise ValueError('回执身份不是这条线的真实上级')
    return parent
