"""作业独立 flock；同线程可重入，跨线程/进程不排队。锁文件不能随删除移走。"""
import errno
import os
import fcntl
import threading
from contextlib import contextmanager

import tower_plugins.parking.park_store as ps

_LOCAL = threading.local()


class BusyError(ValueError):
    """作业锁已被其他执行者持有，不代表文档损坏。"""


def acquire(park_id, blocking=False, reentrant=False):
    ps.job_path(park_id)  # 先校验 uuid，不能让锁文件路径越界
    if getattr(_LOCAL, 'pid', None) != os.getpid():
        _LOCAL.pid, _LOCAL.held = os.getpid(), {}
    held = getattr(_LOCAL, 'held', None)
    if held is None:
        held = _LOCAL.held = {}
    if park_id in held:
        if not reentrant and not held[park_id][2]:
            return None
        held[park_id][1] += 1
        return park_id, held[park_id][0]
    path = ps.jobs_root() / f'{park_id}.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError('作业锁是符号链接')
    fh = open(path, 'a+', encoding='utf-8')
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
    except OSError as exc:
        fh.close()
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            return None
        raise
    held[park_id] = [fh, 1, 0]
    return park_id, fh


def release_lock(token):
    if token is None:
        return
    park_id, fh = token
    held = _LOCAL.held
    held[park_id][1] -= 1
    if held[park_id][1]:
        return
    del held[park_id]
    fcntl.flock(fh, fcntl.LOCK_UN)
    fh.close()


@contextmanager
def operation(park_id):
    token = acquire(park_id, reentrant=True)
    if token is None:
        raise BusyError('这条停放正在被处理')
    _LOCAL.held[park_id][2] += 1
    try:
        if ps.read_job(park_id).get('deleting'):
            raise ValueError('这条停放正在删除')
        yield
    finally:
        _LOCAL.held[park_id][2] -= 1
        release_lock(token)
