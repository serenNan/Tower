"""固定关闭动作；由 tasks 协议锁内调用，不接受外部回调。"""
import json
import os
import re
import subprocess

import tower_app.features.coordination.ledger.task_id as ids
from tower_plugins.hub.closeout.close_line_identity import bound, hub
from tower_app.features.web.core.mirror_session_id import PANE_RE

ORDER = ('公司', 'Markdown', 'tasks', 'herdr')


def peer_key(task):
    """身份键：完整绑定优先；停放线无 pane，退化为 (id, hub)。"""
    try:
        return bound(task)
    except ValueError:
        return {'id': str(ids.normalize(task.get('id'))), 'hub': hub(task)}


def live_peers(task, tasks):
    """同公司其他未关闭业务线（含停放线）；个人线不属于业务公司。"""
    me = peer_key(task)
    return [t for t in tasks if t.get('company') == task.get('company') and hub(t) != 'personal' and
            t.get('state') != 'closed' and peer_key(t) != me]


def company_plan(task, tasks, records, decision):
    if hub(task) == 'personal':
        return []
    company = task.get('company', '')
    if not company:
        raise ValueError('工作线缺公司分类，须核实')
    if re.search(r'[/\\\n\r|]|^[._]', company):
        raise ValueError('公司名不合法')
    action = decision.get('action')
    peers = live_peers(task, tasks)
    entries = [line for line in records.splitlines() if '|' in line and
               not line.lstrip().startswith('#') and line.split('|')[0].strip() == company]
    if len(entries) > 1:
        raise ValueError('公司状态多行，不能覆盖')
    if action == 'done':
        if peers:
            raise ValueError('同公司其他未关闭线仍在，不能盲目 done')
        return ['done', company] if entries else []
    if action != 'wait' or decision.get('lamp') not in ('红', '黄', '绿'):
        raise ValueError('公司必须显式选择 wait/done；无记录的 done 按无须更新处理')
    text = decision.get('text', '')
    if not text.strip() or any(c in text for c in '|\n\r'):
        raise ValueError('公司等待事项为空或格式不合法')
    return ['wait', company, decision['lamp'], text]


def command(argv):
    result = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError(f'{argv[0]} 退出 {result.returncode}：{result.stderr.strip()}')
    return result.stdout.strip()


def close_pane(task):
    own = os.environ.get('HERDR_PANE_ID')
    if not own or task['pane'] == own:
        raise ValueError('不能关闭当前 pane，或当前 pane 未核实')
    if not isinstance(task['pane'], str) or not re.fullmatch(PANE_RE, task['pane']):
        raise ValueError('目标 pane 标识不合法')
    herdr = os.environ.get('HERDR_BIN_PATH', os.path.expanduser('~/.local/bin/herdr'))

    def listed():
        data = json.loads(command([herdr, 'pane', 'list']))
        panes = data['result']['panes']
        if not isinstance(panes, list) or any(
                not isinstance(p, dict) or not isinstance(p.get('pane_id'), str) or
                not re.fullmatch(PANE_RE, p['pane_id']) for p in panes):
            raise ValueError('herdr pane 列表格式不明')
        if len({p['pane_id'] for p in panes}) != len(panes):
            raise ValueError('herdr pane 列表重复身份')
        return [p for p in panes if p['pane_id'] == task['pane']]

    hits = listed()
    if len(hits) > 1:
        raise ValueError('pane 多匹配')
    if hits:
        command([herdr, 'pane', 'close', task['pane']])
    if listed():
        raise ValueError('pane close 后仍存在，尚未完成')

