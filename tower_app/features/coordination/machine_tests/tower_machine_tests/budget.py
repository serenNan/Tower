"""One flock per occupied execution lane. Admission and mode changes serialize."""
import fcntl
import os
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

LIMITS = (2, 4, 8)


def lock_dir():
    return Path(os.environ.get('TOWER_TEST_LOCK_DIR', Path.home() / 'Library/Caches/tower-test'))


def _mode_file():
    return Path(os.environ.get('TOWER_TEST_MODE_FILE',
                               Path.home() / 'Library/Application Support/Tower/test-mode'))


@contextmanager
def _gate(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / 'admission.lock').open('a') as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        yield


def _limit():
    try:
        limit = int(_mode_file().read_text())
    except (FileNotFoundError, ValueError):
        return LIMITS[0]
    return limit if limit in LIMITS else LIMITS[0]


def set_limit(limit):
    if type(limit) is not int or limit not in LIMITS:
        raise ValueError('测试档位须为 2、4 或 8')
    with _gate(lock_dir()):
        path = _mode_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as f:
            try:
                f.write(str(limit))
                f.flush()
                os.replace(f.name, path)
            finally:
                Path(f.name).unlink(missing_ok=True)


def try_lock(path, shared=False):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(fd)
        return None
    except BaseException:
        os.close(fd)
        raise
    return fd


def try_solo(directory):
    with _gate(directory):
        return try_lock(directory / 'solo.lock')


@contextmanager
def _available(directory, prefix):
    # Probe all eight: high-numbered leases still count after a downgrade.
    available = []
    try:
        for i in range(max(LIMITS)):
            fd = try_lock(directory / f'{prefix}-{i}.lock')
            if fd is not None:
                available.append((i, fd))
        yield available
    finally:
        for _, fd in available:
            os.close(fd)


def _take(available, requested, startup_wait=None):
    used = max(LIMITS) - len(available)
    remaining = _limit() - used
    if remaining == 0 and startup_wait and startup_wait.extra:
        remaining = 1
    count = min(requested, max(0, remaining))
    granted = available[:count]
    del available[:count]
    return granted


def status():
    directory = lock_dir()
    with _gate(directory), _available(directory, 'slot') as cases, _available(directory, 'worker') as workers:
        return {'limit': _limit(), 'used': max(LIMITS) - len(cases),
                'reserved': max(LIMITS) - len(workers)}


def check_load(directory, wait, overloaded):
    with _gate(directory):
        if wait.defer(directory):
            return False
        if overloaded:
            wait.blocked(directory, 'start', 'load')
            return False
        wait._unmark()
        wait._queue(directory, wait.lane_or_session(directory))  # 号牌留给马上启动的 pytest，中间几秒不丢位置
        return True


def _try_bundle(directory, locks, startup=False, wait=None):
    # Every additional lock is nonblocking. An unsuccessful attempt leaves
    # neither a case slot nor a solo mutex behind while it waits to retry.
    with _gate(directory), _available(directory, 'slot') as available:
        if wait and wait.defer(directory, bool(locks)):
            return None
        if startup and wait and not wait.turn(directory, bool(locks)):
            return None
        held = {}
        reason, why = ('start' if startup else 'case'), 'lane'
        try:
            if startup:
                with _available(directory, 'worker') as workers:
                    launch = _take(workers, 1, wait)
                    if not launch:
                        return None
                    index, fd = launch[0]
                    held[f'worker-{index}.lock'] = fd
            for name, shared in locks:
                fd = try_lock(directory / name, shared)
                if fd is None:
                    why = 'mutex'
                    return None
                held[name] = fd
            reason = 'case'
            lane = _take(available, 1)
            if not lane:
                return None
            index, fd = lane[0]
            fds, held = {f'slot-{index}.lock': fd, **held}, {}
            reason = None
            if wait:
                wait.close()
            return fds
        finally:
            for fd in held.values():
                os.close(fd)
            if reason and wait:
                wait.blocked(directory, reason, why)


def try_command(directory, solo, wait=None):
    locks = [('solo.lock', False), ('office.lock', False)] if solo else []
    return _try_bundle(directory, locks, startup=True, wait=wait)


def try_case(marked, solo_suite, wait=None):
    # Shared access keeps ordinary cases within an exclusive suite parallel.
    locks = [('office.lock', not marked)] if marked or solo_suite else []
    return _try_bundle(lock_dir(), locks, wait=wait)


def try_nested_office(wait):
    """The parent already holds an execution slot; only compete for Office."""
    directory = lock_dir()
    with _gate(directory):
        fd = try_lock(directory / 'office.lock')
        if fd is None:
            wait.blocked(directory, 'case', 'mutex')
        else:
            wait.close()
        return fd


def try_acquire(directory=None):
    fds = _try_bundle(lock_dir() if directory is None else Path(directory), [])
    return next(iter(fds.values())) if fds else None


def reserve_workers(requested, solo=False, wait=None):
    """Reserve before spawn. Workers join the shared locks before collection."""
    directory = lock_dir()
    held = []
    with _gate(directory), _available(directory, 'worker') as available:
        if wait and (wait.defer(directory, solo) or not wait.turn(directory, solo)):
            return None
        try:
            if solo:
                fd = try_lock(directory / 'solo.lock')
                if fd is None:
                    if wait:
                        wait.blocked(directory, 'start', 'mutex')
                    return None
                held.append(('solo.lock', fd))
            lanes = _take(available, requested, wait)
            if not lanes:
                if wait:
                    wait.blocked(directory, 'start')
                return None
            held.extend((f'worker-{i}.lock', fd) for i, fd in lanes)
            ticket = _share(held)
            if wait:
                wait.close()
            fds = [fd for _, fd in held]
            held.clear()
            return ticket, fds, len(lanes)
        finally:
            for _, fd in held:
                os.close(fd)


def _share(held):
    token = uuid.uuid4().hex
    for _, fd in held:
        os.ftruncate(fd, 0)
        os.write(fd, token.encode())
        fcntl.flock(fd, fcntl.LOCK_SH)
    return {'token': token, 'files': [name for name, _ in held]}


def lend_command(fds):
    """Nested pytest may run behind a shell or subprocess that closes inherited fds."""
    with _gate(lock_dir()):
        return _share(fds.items())


def join_ticket(ticket):
    # A dying controller cannot release live workers' reservations. A worker
    # arriving after cancellation must not resurrect an expired reservation.
    directory = lock_dir()
    names = ticket['files']
    allowed = {f'{prefix}-{i}.lock' for prefix in ('slot', 'worker') for i in range(max(LIMITS))}
    if not names or any(name not in allowed and name not in ('solo.lock', 'office.lock') for name in names):
        raise ValueError('测试占位文件无效')
    held = []
    with _gate(directory):
        try:
            for name in names:
                path = directory / name
                unowned = try_lock(path)
                if unowned is not None:
                    os.close(unowned)
                    raise RuntimeError('测试启动占位已释放')
                fd = os.open(path, os.O_RDONLY)
                held.append(fd)
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                if os.read(fd, 64).decode() != ticket['token']:
                    raise RuntimeError('测试启动占位已更换')
            fds, held = held, []
            return fds
        finally:
            for fd in held:
                os.close(fd)
