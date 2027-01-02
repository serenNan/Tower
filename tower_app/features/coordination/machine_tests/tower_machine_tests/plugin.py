"""Charge the complete pytest protocol (including fixture setup and teardown)."""
import json
import os
import sys
import time
import uuid
from contextlib import ExitStack
from pathlib import Path

import pytest

from . import budget, priority

_CASES = pytest.StashKey[priority.Wait]()


def pytest_configure(config):
    run_id = getattr(config, 'workerinput', {}).get('tower_run_id') or os.getenv('TOWER_TEST_RUN_ID')
    config.stash[_CASES] = priority.Wait(cases=True, run_id=run_id or uuid.uuid4().hex[:8])
    config.addinivalue_line('markers', 'tower_solo: serialize Office and real browser cases')


@pytest.hookimpl(tryfirst=True)
def pytest_sessionstart(session):
    config = session.config
    if hasattr(config, 'workerinput'):
        ticket = config.workerinput.get('tower_startup')
        if ticket:
            _retain(config, budget.join_ticket(ticket))
        return
    if config.stash.get(_PARENT, None):
        return
    options = config.option
    distributed = (getattr(options, 'dist', 'no') != 'no'
                   and bool(getattr(options, 'tx', None)) and not options.collectonly)
    if distributed:
        from xdist.workermanage import parse_tx_spec_config
        workers = parse_tx_spec_config(config)
    else:
        workers = []
    # xdist has resolved -n auto/logical, CLI, environment and ini. Its
    # DSession starts gateways at sessionstart (trylast), after admission.
    solo = os.environ.get('TOWER_TEST_WRAPPED_SOLO') == '1'
    cases = config.stash[_CASES]
    wait = priority.Wait(cases.hub, run_id=cases.run_id)
    ticket, fds, count = _wait(lambda: budget.reserve_workers(len(workers) or 1, solo, wait),
                               _deadline(), wait)
    _retain(config, fds)
    if wait.lease is not None:
        _retain(config, [wait.lease])
    os.environ['TOWER_TEST_NESTED'] = '1'  # 用例里再起的测试别等自己，也别排在别人后面
    os.environ.pop('TOWER_TEST_TICKET', None)
    if distributed:
        options.tx = workers[:count]
        options.numprocesses = count
        config.pluginmanager.register(_StartupTicket(ticket, wait.run_id))


def _retain(config, fds):
    for fd in fds:
        config.add_cleanup(lambda fd=fd: os.close(fd))


class _StartupTicket:
    def __init__(self, ticket, run_id):
        self.ticket = ticket
        self.run_id = run_id

    def pytest_configure_node(self, node):
        node.workerinput['tower_startup'] = self.ticket
        node.workerinput['tower_run_id'] = self.run_id


_PARENT = pytest.StashKey[dict]()


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_cmdline_main(config):
    raw = os.environ.get('TOWER_TEST_PARENT_TICKET')
    if raw:
        ticket = json.loads(raw)
        given = os.environ.pop('TOWER_TEST_TICKET', None)
        if given:  # 沿用外层的位子，不用再排
            Path(given).unlink(missing_ok=True)
        _retain(config, budget.join_ticket(ticket))
        config.stash[_PARENT] = ticket
        # Several pytest children of a shell share its one lane, even for collection.
        lane = budget.lock_dir() / ticket['files'][0]
        _retain(config, [_wait(lambda: budget.try_lock(lane.with_suffix('.nested.lock')), _deadline())])
        if hasattr(config.option, 'numprocesses'):
            config.option.numprocesses = 0
    yield


def _deadline():
    return time.monotonic() + float(os.environ.get('TOWER_TEST_MAX_WAIT', 1800))


def _log_yield(wait, started, previous):
    if wait.yielded == previous:
        return
    path = Path(os.getenv('TOWER_TEST_LOG', Path.home() / 'Library/Logs/tower-test.log'))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as stream:
            stream.write(time.strftime('%Y-%m-%d %H:%M:%S ') +
                         f'[{wait.run_id}] pytest phase={"case" if wait.cases else "start"} '
                         f'waited={time.monotonic()-started:.3f}s hub={wait.hub} '
                         f'yielded={wait.yielded-previous:.3f}s\n')
    except OSError as exc:
        print(f'tower-test 写日志失败: {exc}', file=sys.stderr)


def _wait(acquire, deadline, wait=None):
    started = time.monotonic()
    previous = wait.yielded if wait else 0
    shown = set()
    try:
        while True:
            fd = acquire()
            if fd is not None:
                return fd
            text = wait and (wait.notice if wait.since is not None else wait.reason)
            if text and text not in shown:
                print(text, file=sys.stderr, flush=True)
                shown.add(text)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                pytest.exit('本机测试额度排队超时', returncode=75)
            delay = min(.15, remaining)
            time.sleep(wait.poll_delay(delay) if wait else delay)
    finally:
        if wait:
            wait.close()
            _log_yield(wait, started, previous)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_protocol(item, nextitem):
    parent = item.config.stash.get(_PARENT, {})
    marked = item.get_closest_marker('tower_solo') is not None
    wait = item.config.stash[_CASES]
    with ExitStack() as stack:
        if not parent:
            solo_suite = os.environ.get('TOWER_TEST_WRAPPED_SOLO') == '1'
            for fd in _wait(lambda: budget.try_case(marked, solo_suite, wait), _deadline(), wait).values():
                stack.callback(os.close, fd)
        elif marked and 'office.lock' not in parent['files']:
            stack.callback(os.close, _wait(lambda: budget.try_nested_office(wait), _deadline(), wait))
        yield
