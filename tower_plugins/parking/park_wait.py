"""有限等待：持久化绝对截止时间，运行时另以单调时钟限制最长等待。"""
import time
import tower_plugins.parking.park_store as ps
import tower_plugins.parking.park_lock as park_lock


def restart_idle(park_id):
    """只在显式 continue 的锁内清旧期限；本次首次核闲时再起计时。"""
    job = ps.read_job(park_id)
    job.pop('idle_deadline', None)
    ps.write_job(park_id, job)


def live_idle(live):
    status = live.get('status')
    return not status or status in ('idle', 'done')


def idle(park_id, check):
    job = ps.read_job(park_id)
    deadline = job.setdefault('idle_deadline', time.time() + 120)
    ps.write_job(park_id, job)
    monotonic_end = time.monotonic() + 120
    while True:
        if check():
            return
        if time.time() >= deadline or time.monotonic() >= monotonic_end:
            raise ValueError('等待来源会话 idle 超时（120 秒），未关闭/未释放')
        time.sleep(2)


def expire(park_id):
    with park_lock.operation(park_id):
        job = ps.read_job(park_id)
        if job.get('status') != 'awaiting_manager':
            return
        child = job.get('waiting_for') == 'child'
        key = 'submit_deadline' if child else 'confirmation_deadline'
        deadline = job.get(key)
        if deadline and time.time() >= deadline and not job.get('confirmation'):
            job.update(status='failed', failed_at='doc' if child else 'verify',
                       reason='等待会话提交超时（10 分钟）' if child else '等待上级/用户确认超时（30 分钟）')
            ps.write_job(park_id, job)


def final_turn(path, runtime):
    import tower_app.features.sessions.session_evidence as evidence
    rows, _ = evidence._rows(path)
    if rows is None:
        raise ValueError('会话记录不可读，不能核 idle')
    if runtime == 'codex':
        events = [r.get('payload', {}).get('type') for r in rows if r.get('type') == 'event_msg']
        return bool(events and events[-1] in ('task_complete', 'turn_aborted'))
    for row in reversed(rows):
        message = row.get('message') or {}
        role = message.get('role') or row.get('type')
        if role not in ('assistant', 'user', 'toolResult') or row.get('isSidechain'):
            continue
        stop = message.get('stop_reason') or message.get('stopReason')
        if stop in ('tool_use', 'toolUse'):
            return False
        blocks = message.get('content') or []
        return role == 'assistant' and (isinstance(blocks, str) or any(
            b.get('type') == 'text' for b in blocks if isinstance(b, dict)))
    return False
