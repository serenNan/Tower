"""Queue state shared by the wrapper and standalone pytest plugin."""
import fcntl
import json
import logging
import os
import re
import time
from pathlib import Path

from . import turns
from .budget import try_lock

MAX_YIELD = 600
NOTICE = '正在让工作测试先跑'
URGENT_NOTICE = '正在让标了「急」的会话先跑'
HUBS = ('work', 'personal')


def _line():
    """本会话在台账里那条在跑的线；没有窗格、没登记或读不到返回 {}。"""
    pane = os.getenv('HERDR_PANE_ID')
    if not pane:
        return {}
    try:
        ledger = Path(os.getenv('TOWER_TASKS_FILE') or Path.home() / 'Projects/Tower/.local/tasks.json')
        tasks = json.loads(ledger.read_text(encoding='utf-8'))['tasks']
        if not isinstance(tasks, list):
            raise ValueError('invalid tasks')
        for task in tasks:
            if (isinstance(task, dict) and task.get('pane') == pane
                    and task.get('state') == 'running' and task.get('hub') in HUBS):
                return task
    except (OSError, ValueError, KeyError, TypeError, RecursionError, RuntimeError) as exc:
        logging.warning('测试归属台账不可用，按目录判断: %s', type(exc).__name__)
    return {}


def is_urgent():
    """用户给这条线标了「急」：排队先拿位子。"""
    explicit = os.getenv('TOWER_TEST_URGENT')
    return explicit == '1' if explicit in ('0', '1') else _line().get('quadrant') == 'q1'


def resolve_hub():
    explicit = os.getenv('TOWER_TEST_HUB')
    if explicit in HUBS:
        return explicit
    try:
        root = Path.home() / 'Projects/Tower'
        if hub := _line().get('hub'):
            return hub
        if Path.cwd().is_relative_to(root.resolve()):
            return 'personal'
    except (OSError, RuntimeError):
        logging.warning('测试目录不可用，按工作处理')
    return 'work'


def _waiting(directory, kind, who='work'):
    with (directory / f'{who}-waiting-{kind}.lock').open('a') as marker:
        try:
            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


class Wait:
    def __init__(self, hub=None, *, cases=False, start=None, run_id=None):
        self.hub = hub or resolve_hub()
        self.urgent = is_urgent()
        self.ahead = self.urgent or self.hub == 'work'  # 别人让它；启动位占满时还能多取一路
        self.notice = NOTICE
        self.run_id = run_id
        self.cases = cases
        self.start = time.monotonic() if start is None else start
        self.gated = bool(os.getenv('TOWER_TEST_RUN_ID'))  # 经包装入口来的，受负载限制
        self.nested = not cases and bool(os.getenv('TOWER_TEST_NESTED'))  # 外层那份占着位子等它，排在所有人前面
        self.boosted = bool(os.getenv('TOWER_TEST_BOOSTED'))  # 夜间提速用自己的额度，不和普通份排
        self.session = None if cases or self.nested else os.getenv('HERDR_PANE_ID')
        self.ticket = self.lease = self.reason = None
        self.extra = self.ahead  # 启动位占满时能不能多取一路
        if not cases and start is None:
            path = os.getenv('TOWER_TEST_TICKET')
            self.ticket = turns.Ticket(path=Path(path)) if path else None
            try:
                inherited = float(os.getenv('TOWER_TEST_QUEUE_START', ''))
                if 0 <= inherited <= self.start:
                    self.start = inherited
            except ValueError:
                pass
        self.yielded = 0.0
        self.since = None
        self.markers = {}

    def close(self):
        """不再等：撤标记和号牌。"""
        self._unmark()
        if self.ticket is not None:
            self.ticket.drop()
            self.ticket = None

    def free(self):
        """这一份跑完了，本会话可以跑下一份。"""
        if self.lease is not None:
            os.close(self.lease)
            self.lease = None

    def _unmark(self):
        while self.markers:
            self.markers.popitem()[1].close()
        if self.since is not None:
            self.yielded += time.monotonic() - self.since
            self.since = None

    def _queue(self, directory, why):
        """没拿到启动位：放号牌（或刷新），写明在等什么。"""
        if self.cases:
            return
        self.free()
        self.ticket = self.ticket or turns.Ticket(directory)
        self.ticket.write(hub=self.hub, urgent=self.urgent, start=0 if self.nested else self.start, session=self.session, why=why)

    def _before_me(self, other, now, mutex):
        """这张号牌该不该先于我。"""
        why = other['why']
        if why == 'session' or (why == 'mutex' and not mutex) or (why == 'load' and not self.gated):
            return False  # 它等的不是启动位，别让位子空着
        # 先看「急」再看工作；包括入口已放行、pytest 还没起来的。旧插件的号牌没有 urgent
        for mine, theirs in ((self.urgent, other.get('urgent', False)), (self.hub == 'work', other['hub'] == 'work')):
            if mine != theirs:
                if now - (self.start if theirs else other['start']) < MAX_YIELD:
                    return theirs
                break  # 让满了，按先后
        return other['start'] < self.start

    def _session_busy(self, directory, others):
        """本会话有一份在跑，或有更早的在排；都没有就占住本会话。"""
        if not self.session or self.lease is not None:
            return False
        if not any(o['session'] == self.session and o['start'] < self.start for o in others):
            self.lease = try_lock(directory / f"session-{re.sub(r'[^0-9A-Za-z]', '_', self.session)}.lock")
        return self.lease is None

    def lane_or_session(self, directory):
        """此刻在等什么，写进号牌：本会话忙就不算在别人前面。"""
        return 'session' if self._session_busy(directory, turns.waiting(directory, self.ticket)) else 'lane'

    def turn(self, directory, mutex=False):
        """轮到我才返回 True，并占住本会话；要在 admission.lock 里调。mutex=我还要互斥锁。"""
        others = turns.waiting(directory, self.ticket)
        if self._session_busy(directory, others):
            self.reason = '本会话已有一份在跑或在排，一次只跑一份'
            self._unmark()  # 等的是自己，不必让个人测试让步
            self._queue(directory, 'session')
            return False
        now = time.monotonic()
        self.extra = self.ahead or self.nested or (  # 里层：外层在干等，不算多跑
            now - self.start >= MAX_YIELD and any(
                (o['hub'] == 'work' or o.get('urgent')) and o['why'] == 'lane' for o in others))
        ahead = [] if self.nested or self.boosted else [o for o in others if self._before_me(o, now, mutex)]
        self.reason = f'前面还有 {len(ahead)} 条' if ahead else None
        if ahead:  # 前面的在等互斥锁，我也就是在等互斥锁，不该挡住不需要锁的
            self.blocked(directory, 'start', 'mutex' if any(o['why'] == 'mutex' for o in ahead) else 'lane')
        return not ahead

    def blocked(self, directory, kind, why='lane'):
        self._queue(directory, why)
        # 急的等位子才要所有人让，两个标记都放，旧插件也会让它；用例等 Office 锁只要同样用锁的让，等负载时让了也白空着
        urgent = self.urgent and why == 'lane'
        names = (('work', kind, urgent or self.hub == 'work'), ('urgent', kind, urgent),
                 ('urgent', 'office', self.urgent and why == 'mutex' and kind == 'case'))
        paths = [directory / f'{who}-waiting-{what}.lock' for who, what, on in names if on]
        if set(self.markers) != set(paths):
            self._unmark()
            for path in paths:
                self.markers[path] = path.open('a')
                fcntl.flock(self.markers[path], fcntl.LOCK_SH)

    def poll_delay(self, interval):
        if self.since is None:
            return interval
        deadline = self.since + (MAX_YIELD - self.yielded) if self.cases else self.start + MAX_YIELD
        return min(interval, max(0, deadline - time.monotonic()))

    def defer(self, directory, mutex=False):
        """该让别人先拿就返回 True。mutex=我也要互斥锁。"""
        if self.urgent or self.nested:
            return False
        self._unmark()
        now = time.monotonic()
        if (self.yielded if self.cases else now - self.start) >= MAX_YIELD:
            return False
        kinds = ('case',) if self.cases else ('case', 'start')
        rivals = [('urgent', URGENT_NOTICE, (*kinds, 'office') if mutex else kinds)]
        if self.hub == 'personal':
            rivals.append(('work', NOTICE, kinds))
        for who, notice, waits in rivals:
            if any(_waiting(directory, kind, who) for kind in waits):
                self.since, self.notice = now, notice
                if not self.cases:
                    self._queue(directory, self.lane_or_session(directory))
                return True
        return False
