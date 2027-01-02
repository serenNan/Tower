"""Isolated pytest processes for the machine priority tests."""
import importlib.util
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / 'tower_app/features/coordination/machine_tests'
WRAPPER = 'from tower_app.features.coordination.heavy_gate import main; raise SystemExit(main())'


def interpreter(distributed=False):
    python = os.getenv('TOWER_TEST_PYTEST_PYTHON')
    if not python:
        if not importlib.util.find_spec('pytest') or (distributed and not importlib.util.find_spec('xdist')):
            raise unittest.SkipTest('设置 TOWER_TEST_PYTEST_PYTHON 指向已有 pytest/xdist 解释器')
        python = sys.executable
    return python


def launch(test, hub, source, *, nested=False, solo=False, distributed=False):
    python = interpreter(distributed)
    name = f'test_{hub}.py'
    (test.root / name).write_text(source)
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, (ROOT, PACKAGE))),
               PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTEST_ADDOPTS='', PYTEST_PLUGINS='',
               PYTHONDONTWRITEBYTECODE='1', TOWER_TEST_HUB=hub, TOWER_TEST_MAX_WAIT='12')
    args = [python, '-m', 'pytest', '-q', '-s']
    if distributed:
        args += ['-p', 'tower_machine_tests.plugin', '-p', 'xdist.plugin', '-n1']
    args.append(name)
    if nested:
        args = [python, '-c', WRAPPER, '--', python, '-c',
                'import subprocess,sys; sys.exit(subprocess.call(sys.argv[1:]))', *args]
    elif solo:
        args = [python, '-c', WRAPPER, '--solo', '--', *args]
    output = test.root / f'{hub}.out'
    with output.open('w') as stream:
        proc = subprocess.Popen(args, cwd=test.root, env=env, stdout=stream, stderr=subprocess.STDOUT)
    def cleanup():
        (test.root / 'release').touch()
        if proc.poll() is None:
            proc.terminate()
            proc.wait(18)
    test.addCleanup(cleanup)
    return proc, output


def until(process, condition):
    proc, output = process
    end = time.monotonic() + 10
    while not condition():
        if proc.poll() is not None or time.monotonic() >= end:
            raise AssertionError(f'未到预期排队阶段: {output.read_text()}')
        time.sleep(.02)


PERSONAL = '''
import time
from pathlib import Path
import pytest

@pytest.mark.parametrize('index', range(3))
def test_shared(index):
    with open('order', 'a') as stream:
        print(f'personal{index}', file=stream)
    end = time.monotonic() + 15
    while not Path('release').exists():
        assert time.monotonic() < end
        time.sleep(.02)
'''

WORK = '''
import pytest
from tower_machine_tests import budget

@pytest.mark.tower_solo
def test_marked():
    assert budget.status()['used'] == 1
    with open('order', 'a') as stream:
        print('work', file=stream)
'''

DIRECT = '''
import os
import threading
from tower_machine_tests import budget

marker = budget.try_lock(budget.lock_dir() / 'work-waiting-case.lock', shared=True)
threading.Timer(.6, os.close, args=(marker,)).start()

def test_direct():
    assert 'TOWER_TEST_RUN_ID' not in os.environ
'''

TIMEOUT = '''
import pytest
from tower_app.features.coordination.machine_tests.tower_machine_tests import budget, plugin, priority

wait = priority.Wait('work', cases=True)
def attempt():
    fd = budget.try_nested_office(wait)
    assert fd is None and priority._waiting(budget.lock_dir(), 'case')
    return fd

with pytest.raises(pytest.exit.Exception) as failure:
    plugin._wait(attempt, 0, wait)
assert failure.value.returncode == 75
assert not priority._waiting(budget.lock_dir(), 'case')
'''

CLOCK = '''
import os, time
from types import SimpleNamespace
from unittest.mock import patch
from tower_app.features.coordination import heavy_gate as gate
from tower_app.features.coordination.machine_tests.tower_machine_tests import budget, plugin, priority

clock = [100.0]
starts = []
marker = budget.lock_dir() / 'work-waiting-start.lock'
held = [budget.try_lock(marker, shared=True)]
priority.MAX_YIELD = 2.25
original = priority.Wait.__init__

def record(self, *args, **kwargs):
    original(self, *args, **kwargs)
    if not self.cases:
        starts.append(self.start)

def advance(seconds):
    clock[0] += seconds
    if len(starts) == 1:
        os.close(held.pop())

def run(command, env, fds, child):
    held.append(budget.try_lock(marker, shared=True))
    config = SimpleNamespace(stash={}, option=SimpleNamespace(), add_cleanup=lambda fn: None,
                             addinivalue_line=lambda *args: None)
    with patch.dict(os.environ, env):
        plugin.pytest_configure(config)
        plugin.pytest_sessionstart(SimpleNamespace(config=config))
    assert float(env['TOWER_TEST_QUEUE_START']) == starts[0] == starts[1] == 100.0, starts
    assert clock[0] - starts[0] == priority.MAX_YIELD, clock
    return 0

with patch.object(time, 'monotonic', lambda: clock[0]), patch.object(time, 'sleep', advance), \\
     patch.object(priority.Wait, '__init__', record), patch.object(gate, '_run', run), \\
     patch.object(gate, 'LOAD_LIMIT', float('inf')):
    assert gate.main(['pytest']) == 0
'''
