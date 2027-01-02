"""接管回执：新会话「真读过交接书」的凭据，只认新会话自己写的那一整行。

形状与停车场的 PARK-ACK 同构（`HANDOVER-ACK <代次>:<正文SHA前12>:<nonce>`），因为核的方式也一样：
到**新会话自己的记录**里找「非 sidechain 的助手正文、精确整行」。用户消息、tool_result、
旧会话的记录、只是引用示例（同一行里还夹了别的字）都不算 —— 会话活着不等于读过交接书。
Agy 的记录形状不同（没有 message.content），这里单独取出助手文本块再按同一口径核。
"""
import time

import tower_plugins.handover.handover_evidence as evidence
import tower_app.features.sessions.session_evidence as session_evidence

PREFIX = 'HANDOVER-ACK'
POLL = 1.0
TIMEOUT = 300.0


def make(generation, sha, nonce=''):
    gen = str(generation or '').strip()
    if not gen:
        raise ValueError('没有接管代次就不能生成接管 marker')
    return f'{PREFIX} {gen}:{str(sha or "")[:12]}:{str(nonce or "")}'


def marker_of(job):
    """作业文件 -> 期望的回执行；缺代次或正文哈希返回空串（那时还不该有 marker）。"""
    job = job or {}
    gen = str(job.get('generation') or '')
    sha = str((job.get('doc') or {}).get('body_sha256') or '')
    if not gen or not sha:
        return ''
    return make(gen, sha, str(job.get('nonce') or ''))


def prompt_line(marker):
    """给新会话的唯一回复要求：独立一行、原样回、别夹别的字。"""
    return (f'读完请把下面这一行**独立一行、原样**回给我（前后不加别的字、不要放进引用或代码块）：\n'
            f'{marker}')


def found(path, marker, runtime=''):
    """新会话记录里是否有单独一行与 marker 完全相同。"""
    marker = str(marker or '').strip()
    if not marker or not path:
        return False
    if str(runtime or '') == 'agy':
        texts = evidence.agy_texts(path)
    else:
        out = []
        out += session_evidence.assistant_texts(path)
        texts = out
    return any(line.strip() == marker for text in texts for line in str(text).splitlines())


def wait(path, marker, runtime='', timeout=None, interval=None, heartbeat=None, resolve=None):
    """有界轮询 -> True/False；超时给 False（作业保留可重试，绝不无界阻塞）。

    两个回调都是可选的：
    - heartbeat：每轮刷新执行者心跳，别让「还在等回执的执行者」被当成死掉的；
    - resolve：新会话的记录文件是写下第一条消息才生成的，首轮可能还取不到；
      每轮重新问一次路径，没有就沿用上一次的（绝不拿空串当成「肯定没有回执」）。
    """
    try:
        limit = float(TIMEOUT if timeout is None else timeout)
    except (TypeError, ValueError):
        limit = TIMEOUT
    step = float(POLL if interval is None else interval)
    deadline = time.monotonic() + max(0.0, limit)
    while True:
        if resolve is not None:  # 每轮重取一次路径：新的记录文件可能刚刚才落盘
            try:
                path = str(resolve() or path)
            except (OSError, ValueError):
                pass
        if found(path, marker, runtime):
            return True
        if heartbeat is not None:
            try:
                heartbeat()
            except (OSError, ValueError):
                pass  # 心跳写不了不能把正在等的回执判死
        if time.monotonic() >= deadline:
            return False
        time.sleep(min(step, max(0.0, deadline - time.monotonic())))
