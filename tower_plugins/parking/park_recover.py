"""重启收口：把跑到一半的停放作业送到有出口的终态（不重跑）。

为什么单独一个模块：park_service 只做阶段机 + 并发锁，收口要判「窗口关没关 / 保号撤不撤」，
跟阶段机是两件事；park_service 仍 re-export recover，调用方不用改。

规则：
- 窗口已经关的（closed）只标 interrupted，留给显式 continue 去释放编号（不可逆，不能自动做）。
- 等上级/用户点按钮的持久等待态（awaiting_close）一律不动，它不靠后台线程，重启后自己能续。
- 窗口没关的（draft/running/closing/interrupted）先撤销保号再标 failed：页面能删、能重新停放。
  draft 也要收：create 写完作业、run 还没起就重启，会留一条谁也删不掉的孤儿记录。
  不撤保号就标终态会让号被静默占着，而作业又删不掉（park_delete / tasks_release 都会拒），
  重启一次就永久卡死。
撤销本身由台账核代次/身份/锚点（tasks.py park-unprepare），这里只负责发这一次、并如实写原因。
"""
import json
from datetime import datetime

import tower_plugins.parking.park_store as ps

BUSY = ('draft', 'running', 'closing', 'interrupted')
PENDING = {'confirming': 'failed', 'resuming': 'resume_failed', 'awaiting_ack': 'resume_failed'}


def _now():
    return datetime.now().isoformat(timespec='seconds')


def recover(stage=''):
    """进程启动时调一次：返回改动条数。stage 参数保留兼容旧调用，不参与判断。"""
    changed = 0
    for row in ps.list_all():
        if row.get('error'):
            continue
        try:
            job = ps.read_job(row['id'])
        except ValueError:
            job = corrupt(row['id'])  # 坏档读不出状态，按台账判保号，下面统一收口
            ps.write_job(row['id'], job)
            changed += 1
            continue
        status = job.get('status')
        if status in PENDING:
            job.update(status=PENDING[status], reason='进程重启，请显式确认/恢复重试；不会自动重跑')
            ps.write_job(row['id'], job)
            changed += 1
            continue
        if str(status or '') not in BUSY:
            continue
        if job.get('closed') and status != 'draft':
            if status == 'interrupted':
                continue  # 已经交给 continue 续放编号了，别再动它
            job.update(status='interrupted', reason='进程重启，作业中断；需要人确认后重新发起，不自动重跑')
        else:
            job = abandon(row['id'], job)
        ps.write_job(row['id'], job)
        changed += 1
    return changed


def corrupt(park_id):
    """作业文件读不出 -> 收口；保号与否只能看台账，判不了就如实说需要人工处理。"""
    job = abandon(park_id, {})
    job['reason'] = '作业文件损坏读不出（不是「跑到一半」），' + job['reason'][len('进程重启，作业中断，'):]
    return job


def held_in_ledger(park_id):
    """台账里这条停放标识还在保号？-> True/False/None（读不到或坏档都算判不了）。"""
    try:
        import tower_app.features.web.home.mirror_docs_index as mirror_docs_index
        with open(mirror_docs_index.tasks_path(), encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    tasks = data.get('tasks')
    if not isinstance(tasks, list):
        return None
    hits = [t for t in tasks if isinstance(t, dict) and isinstance(t.get('parked'), dict)
            and str(t['parked'].get('park_id') or '') == str(park_id)]
    if len(hits) > 1:
        return None  # 重复登记是坏档，不敢按其中一条撤
    return bool(hits)


def abandon(park_id, job):
    """窗口没关的在途作业 -> failed（+ 能撤销的保号）；返回改好的作业，不写盘。

    保号状态以台账为准：作业文件可以说谎（丢了/写坏了），台账说还保着就必须撤，
    否则删不掉；判不了就明说需要人工处理，不能骗用户「可删除」。
    """
    job = dict(job)
    prepared = job.get('prepared')
    if prepared is None:
        prepared = held_in_ledger(park_id)
    note = ''
    if prepared:
        try:
            import tower_plugins.parking.park_chain as park_chain  # 延迟导入：park_chain 自己 import park_service
            meta = ps.load(park_id)[0]
            park_chain._tasks('park-unprepare', '--park-id', str(park_id),
                              '--generation', str(meta.get('generation') or ''),
                              '--expect-pane', str((meta.get('origin') or {}).get('pane') or ''))
        except Exception as exc:  # noqa: BLE001 台账拒了/读盘坏了都不能拖垮整轮重启
            note = f'；保号没撤掉（{str(exc).strip()[:200]}），先处理保号再删'
        else:
            job['prepared'] = False
            note = '；保号已撤销'
    elif prepared is None:
        note = '；保号状态未知（台账读不到），需要人工处理，先别删'
    removable = '保号没撤掉' not in note and '未知' not in note
    job.update(status='failed', at=_now(),
               failed_at=str(job.get('failed_at') or job.get('stage') or 'check'),
               abandoned=True,
               reason='进程重启，作业中断，可确认重试' + ('或删除' if removable else '') + note)
    return job
