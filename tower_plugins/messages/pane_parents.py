"""MCP pane 登记服务：caller 仍取真实绑定 SID，未就绪子项无需自报。"""
from tower_plugins.messages import pane_parent_store as relations

PUBLIC_FIELDS = ('session_id', 'name', 'runtime', 'pane', 'status', 'terminal_id', 'workspace_id', 'tab_id')


def unique_panes(service):
    """pane 重复时只拒绝 pane 关系类操作；收发消息不受影响。须在 service._snapshot() 之后调用。"""
    if service._pane_duplicated:
        raise ValueError('同一 pane 对应多个发现记录，拒绝歧义登记')
    return service._pane_snapshot


def snapshot(service):
    live = service._snapshot()
    service._caller(live, require_live=True)
    return unique_panes(service)


def list_panes(service):
    return [{k: p.get(k) for k in PUBLIC_FIELDS} for p in snapshot(service)]


def set_parent(service, child, parent=None):
    peers = snapshot(service)
    if not isinstance(child, str) or not child:
        raise ValueError('子 pane 不能为空')
    parent = service.session_id if parent is None else parent
    if not isinstance(parent, str) or not parent:
        raise ValueError('父 SID 不能为空')
    return relations.set_edge(service.store, service.session_id, child, parent, peers)


def get_parent(service, child):
    peers = snapshot(service)
    return relations.read(service.store, child, service.session_id, {p['pane']: p for p in peers})


def clear_parent(service, child):
    return relations.clear(service.store, service.session_id, child, snapshot(service))
