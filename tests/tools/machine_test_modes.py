"""Local acceptance: python3 tests/tools/machine_test_modes.py /project/.venv"""
import argparse
import http.client
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / 'skills/central-hub/scripts'
PACKAGE = ROOT / 'tower_app/features/coordination/machine_tests'

# One record per real worker and per test-body boundary (not scheduler probes).
CONF = '''
import os, time
from pathlib import Path
root = Path(__file__).parent
def pytest_configure(config):
    role = os.environ.get("PYTEST_XDIST_WORKER", "controller")
    (root / f"{os.environ['PROBE_RUN']}.boot.{role}").write_text(str(os.getpid()))
def pytest_sessionstart(session):
    if hasattr(session.config, 'workerinput'):
        (root / f"{os.environ['PROBE_RUN']}.{os.getpid()}.collect").write_text(str(time.monotonic_ns()))
def pytest_sessionfinish(session):
    if hasattr(session.config, 'workerinput'):
        (root / f"{os.environ['PROBE_RUN']}.{os.getpid()}.finished").write_text(str(time.monotonic_ns()))
'''
CASE = '''
import os, time, pytest
from pathlib import Path
root = Path(__file__).parent
@pytest.mark.parametrize("i", range(20))
def test_meter(i):
    name = f"{os.environ['PROBE_RUN']}.{i}"
    (root / f"{name}.start").write_text(str(time.monotonic_ns()))
    deadline = time.monotonic() + 30
    while not (root / "release-all").exists() and not (root / f"{name}.go").exists():
        assert time.monotonic() < deadline
        time.sleep(.02)
    (root / f"{name}.end").write_text(str(time.monotonic_ns()))
'''


def until(predicate, message):
    deadline = time.monotonic() + 12
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError(message)
        time.sleep(.03)


class Probe:
    def __init__(self, tmp, venv, stack):
        self.tmp = tmp
        self.venv = venv.absolute()
        self.stack = stack
        self.jobs = []
        self.overlay = tmp / 'plugin'
        subprocess.run(['uv', 'build', '--offline', '--wheel', PACKAGE, '-o', tmp], check=True)
        subprocess.run([venv / 'bin/python', '-m', 'pip', '--isolated', 'install',
                        '--no-index', '--no-deps', '--target', self.overlay,
                        next(tmp.glob('*.whl'))], check=True)
        key = tmp / 'key'
        key.write_text('local-fixture')
        stack.enter_context(patch.dict(os.environ, {
            'TOWER_TEST_LOCK_DIR': str(tmp / 'locks'), 'TOWER_TEST_MODE_FILE': str(tmp / 'mode'),
            'TOWER_PERF_ACTIONS_LOG': str(tmp / 'actions.log'), 'TOWER_TEST_LOG': str(tmp / 'gate.log'),
            'TOWER_MIRROR_KEY_FILE': str(key), 'TOWER_MIRROR_TIMING': str(tmp / 'http.log'),
            'TOWER_FEATURES_FILE': str(tmp / 'features'), 'PYTHONDONTWRITEBYTECODE': '1',
        }))
        sys.path[:0] = [str(ROOT), str(SCRIPTS)]
        import mirror_server as srv
        stack.enter_context(patch.object(srv.perf_offload, 'view', return_value={'state': 'off'}))  # 不真连 Windows
        self.server = srv.ThreadingHTTPServer(('127.0.0.1', 0), srv.Handler)
        self.host = f'127.0.0.1:{self.server.server_port}'
        self.server.hosts = {self.host}
        self.token = srv.csrf(key.read_text())
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        stack.callback(self.server.server_close)
        stack.callback(self.server.shutdown)

    def http(self, limit=None):
        conn = http.client.HTTPConnection(self.host, timeout=3)
        try:
            if limit is None:
                conn.request('GET', '/perf.json?budget=1')
            else:
                conn.request('POST', '/perf/action', json.dumps(dict(action='test_mode', limit=limit)),
                             {'Origin': 'http://' + self.host, 'Content-Type': 'application/json',
                              'X-Board-Token': self.token})
            res = conn.getresponse()
            data = res.read()
            assert res.status == 200, (res.status, data)
            return json.loads(data)
        finally:
            conn.close()

    def fixture(self, scenario, marked=False):
        self.work = self.tmp / scenario
        self.work.mkdir()
        self.jobs.clear()
        (self.work / 'pytest.ini').write_text('[pytest]\naddopts = -n 8\n')
        (self.work / 'conftest.py').write_text(CONF)
        body = CASE.replace('@pytest.mark.parametrize', '@pytest.mark.tower_solo\n@pytest.mark.parametrize') if marked else CASE
        (self.work / 'test_probe.py').write_text(body)

    def launch(self, name, module=False, wrapped=False, options=(), installed=True, solo=False, nested=False, via_env=False, barrier=False, opaque=False):
        entry = [self.venv / 'bin/python', '-m', 'pytest'] if module else [self.venv / 'bin/pytest']
        cmd = [*entry, '-q', '-p', 'no:cacheprovider', *options, self.work / 'test_probe.py']
        if via_env:
            cmd = ['env', 'pytest', *cmd[1:]]
        if opaque:
            shim = self.work / 'passthrough'
            shim.write_text('#!/bin/sh\nunset PYTHONPATH PYTEST_PLUGINS PYTEST_ADDOPTS\nexec "$@"\n')
            shim.chmod(0o700)
            cmd = [shim, *cmd]
        if nested:
            wait = ("from pathlib import Path; import time\nwhile not Path(sys.argv[1]).exists(): time.sleep(.02)\n"
                    "sys.argv.pop(1)\n") if barrier else ""
            cmd = [sys.executable, '-c',
                   'import subprocess,sys\n' + wait + 'sys.exit(subprocess.call(sys.argv[1:], close_fds=True))',
                   *([self.work / 'enter'] if barrier else []), *cmd]
        if wrapped:
            cmd = [sys.executable, SCRIPTS / 'tower_test.py', *(['--solo'] if solo else []), '--', *cmd]
        log = self.work / f'{name}.log'
        env = dict(os.environ, PYTHONPATH=str(self.overlay) if installed else '',
                   PROBE_RUN=name, PYTEST_XDIST_AUTO_NUM_WORKERS='8',
                   PATH=str(self.venv / 'bin') + os.pathsep + os.environ['PATH'])
        env.pop('HERDR_PANE_ID', None)  # 同时起多份，不受「一个会话一份」限制
        with log.open('wb') as output:
            p = subprocess.Popen(cmd, cwd=self.venv.parent, env=env, stdout=output,
                                 stderr=subprocess.STDOUT, start_new_session=True)
        def cleanup():
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait()
        self.stack.callback(cleanup)
        self.jobs.append((p, log))

    def started(self):
        return sorted(self.work.glob('*.start'))

    def state(self, cases, workers, starts=None):
        def matches():
            for p, log in self.jobs:
                if p.poll() not in (None, 0):
                    raise AssertionError(log.read_text())
            current = len(self.started()) - len(list(self.work.glob('*.end')))
            return current == cases and len(list(self.work.glob('*.boot.gw*'))) == workers
        until(matches, f'{self.work.name}: expected cases={cases}, workers={workers}')
        time.sleep(.25)
        assert matches()
        budget = self.http()['test_budget']
        assert budget['used'] == cases, budget
        if starts is not None:
            assert len(self.started()) == starts
        print(f'{self.work.name}: cases={cases} worker boots={workers} panel={budget}', flush=True)

    def finish(self, peak, worker_peak=None):
        (self.work / 'release-all').touch()
        for p, log in self.jobs:
            assert p.wait(15) == 0 and '20 passed' in log.read_text(), log.read_text()
        assert self.peak('*.start', '*.end') == peak
        if worker_peak is not None:
            assert self.peak('*.collect', '*.finished') == worker_peak
        final = self.http()['test_budget']
        assert final['reserved'] == final['used'] == 0, final

    def peak(self, enter, leave):
        events = sorted((int(p.read_text()), delta) for pattern, delta in [(enter, 1), (leave, -1)]
                        for p in self.work.glob(pattern))
        current = high = 0
        for _, delta in events:
            current += delta
            high = max(high, current)
        assert current == 0
        return high

    def race(self):
        self.fixture('simultaneous')
        self.launch('A', module=True, options=('-n8',))
        self.launch('B', options=('-n8',))
        until(lambda: len(list(self.work.glob('*.boot.controller'))) == 2, 'two controllers')
        self.state(2, 2, 2)
        self.finish(2, worker_peak=2)
        assert len(list(self.work.glob('*.boot.gw*'))) == 4

    def wrapper_regressions(self):
        self.fixture('env-pytest')
        self.launch('env', via_env=True, wrapped=True, installed=False, options=('-n8',))
        self.state(2, 2, 2)
        self.finish(2, worker_peak=2)
        self.fixture('opaque')
        for name in ('a', 'b'):
            self.launch(name, wrapped=True, opaque=True, installed=False, options=('-n8',))
        self.state(2, 2, 2)
        self.launch('plain', module=True, options=('-n8',))
        until(lambda: (self.work / 'plain.boot.controller').exists(), 'pending plain pytest')
        time.sleep(.4)
        self.state(2, 2, 2)
        self.finish(2, worker_peak=2)
        print('opaque + direct: 3 exit codes [0,0,0], 60 cases, actual worker peak=2', flush=True)

        # Both generic commands hold their slots before the separate --solo
        # run arrives. Neither child pytest is allowed to run until then.
        for outer_pytest in (False, True):
            self.fixture('mixed-' + ('pytest' if outer_pytest else 'command'), marked=True)
            for name in ('nested-a', 'nested-b'):
                self.launch(name, wrapped=True, nested=True, installed=False, barrier=True)
            until(lambda: self.http()['test_budget']['used'] == 2, 'both parent slots held')
            self.launch('outer', wrapped=True, solo=True, nested=not outer_pytest, options=('-n2',))
            if outer_pytest:
                until(lambda: (self.work / 'outer.boot.controller').exists(), 'outer controller queues')
            else:
                until(lambda: '排队：' in (self.work / 'outer.log').read_text(), 'outer waits')
            (self.work / 'enter').touch()
            until(lambda: len(self.started()) == 1, 'nested marked case must enter while outer waits')
            self.finish(1)
            print(f'{self.work.name}: three independent commands exited 0, 60 cases, Office peak=1',
                  flush=True)

    def crash(self):
        # Kill just the controller, leaving worker cleanup to execnet/the OS.
        self.http(2)
        self.fixture('crash')
        self.launch('before', module=True)
        self.state(2, 2)
        controller, _ = self.jobs.pop()
        controller.kill()
        controller.wait(4)
        # If an orphan still owns an active case, its startup lane stays charged.
        until_reaped = time.monotonic() + 12
        while True:
            sample = self.http()['test_budget']
            assert sample['reserved'] >= sample['used'], sample
            if sample['reserved'] == 0:
                break
            assert time.monotonic() < until_reaped, sample
            time.sleep(.05)
        self.fixture('recovered')
        self.launch('after', options=('-n', 'auto'))
        self.state(2, 2)
        self.finish(2)

    def run(self):
        assert self.http()['test_budget'] == dict(limit=2, used=0, reserved=0)
        self.wrapper_regressions()
        self.race()
        self.fixture('direct')
        self.launch('module', module=True)
        self.state(2, 2)
        self.launch('console', options=('-n', 'auto'))
        until(lambda: (self.work / 'console.boot.controller').exists(), 'second controller')
        self.state(2, 2, 2)
        self.http(8)
        self.state(8, 8, 8)
        self.http(4)
        for p in self.started()[:4]:
            p.with_suffix('.go').touch()
        self.state(4, 8, 8)
        self.http(2)
        remaining = [p for p in self.started() if not p.with_suffix('.go').exists()]
        for p in remaining[:2]:
            p.with_suffix('.go').touch()
        self.state(2, 8, 8)
        self.finish(8)

        for limit in (4, 8):
            self.http(limit)
            self.fixture(f'wrapped-{limit}')
            self.launch('wrapped', module=True, wrapped=True, solo=True, installed=(limit == 4))
            self.state(limit, limit, limit)
            self.finish(limit)

        self.fixture('office', marked=True)
        self.launch('suite', wrapped=True, solo=True, options=('-n2',))
        self.state(1, 2, 1)
        self.launch('direct', module=True, options=('-n2',))
        self.state(1, 4, 1)
        self.launch('queued-suite', wrapped=True, solo=True, options=('-n2',))
        until(lambda: (self.work / 'queued-suite.boot.controller').exists(), 'queued solo controller')
        self.state(1, 4, 1)
        self.finish(1)
        self.fixture('serial')
        self.launch('module', module=True, options=('-n0',))
        self.state(1, 0, 1)
        self.finish(1)
        self.fixture('nested', marked=True)
        self.launch('shell', wrapped=True, solo=True, nested=True)
        self.state(1, 0, 1)
        self.finish(1)
        self.crash()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('venv', type=Path)
    with ExitStack() as stack:
        folder = stack.enter_context(tempfile.TemporaryDirectory())
        Probe(Path(folder), parser.parse_args().venv, stack).run()
