"""停放请求体与归属补写：POST /s/<pane>/park 的那点校验和「缺 hub 先写回台账」都在这里。

为什么单独一份：mirror_park_api 已经塞了文档渲染、恢复受理、状态路由；归属这件事还要过
subprocess 改台账，混进去会让那个文件过 300 行，也不好在别处复用。
"""
import tower_plugins.parking.park_ledger as park_ledger

HUB_CHOICES = park_ledger.HUB_CHOICES


def park_body(body):
    """-> (ok, hub, reason)。只接受 {confirm:true} 和可选的 {hub:'work'|'personal'}、{seen:true}。

    seen＝用户在确认层里看过「认不出后台命令」那句提示。

    hub 只在台账缺归属时才用得上；传了别的值一律 400（不静默忽略，也不拿它改其它字段）。
    """
    if not isinstance(body, dict) or body.get('confirm') is not True:
        return False, '', '只接受 {"confirm": true}'
    if set(body) - {'confirm', 'hub', 'seen'} or body.get('seen', True) is not True:
        return False, '', '只接受 {"confirm": true}'
    hub = body.get('hub')
    if hub is not None and hub not in HUB_CHOICES:
        return False, '', '归属只能是 work 或 personal'
    return True, str(hub or ''), ''


class Refused(Exception):
    """归属写不进去；code 直接当 HTTP 状态码用（不靠中文文案分辨）。"""

    def __init__(self, reason, code=400):
        super().__init__(reason)
        self.reason = reason
        self.code = code


def resolve(task, hub):
    """台账缺归属就把它写回去并返回 (task, Refused|None)；已有归属忽略请求里的选择。

    不按 space 猜：猜错了看板左栏分错页、公司进度也归错。台账是唯一真源，所以先写回再建作业。
    没编号的线（numberless）写不回台账：这次选的值只用于找总管，不写盘。
    """
    import tower_plugins.parking.mirror_park_state as state
    task = dict(task)
    if not state.missing_hub({'task': task}):
        return task, None
    if not hub:
        return task, Refused('请选择工作或个人', 409)
    if task.get('id') is None:
        task['hub'] = hub
        return task, None
    try:
        park_ledger.set_hub(task.get('id'), hub)
    except (OSError, ValueError, TypeError) as e:
        return task, Refused(f'归属没写进台账：{e}', 503)
    task['hub'] = hub
    return task, None


def route_again(record, task):
    """没编号的线：用户这次选的归属只用来找总管，按它把上级重解析一次（不写台账）。

    有编号的线不走这里：它们的上级已经按台账里的 hub 定过了，选的只是补写台账。
    """
    task = task or {}
    if task.get('id') is not None or str(task.get('hub') or '') not in HUB_CHOICES:
        return record
    import tower_plugins.parking.mirror_park_state as state
    import tower_plugins.parking.park_route as park_route
    record = dict(record or {})
    parent = park_route.resolve(pane=str(record.get('pane') or ''),
                                session=str(record.get('session') or ''),
                                peers=state._peers(), hub=str(task['hub'])) or {}
    return dict(record, parent_pane=parent.get('parent_pane', ''),
                parent_session=parent.get('parent_session', ''),
                parent_runtime=parent.get('parent_runtime', ''),
                parent_reason=str(parent.get('reason') or ''),
                approval_kind=parent.get('approval_kind') or 'manager',
                approval_note=str(parent.get('approval_note') or ''), task=dict(task))
