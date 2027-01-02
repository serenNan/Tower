"""Controller-owned pytest hooks; load explicitly with -p, never via autoload."""
import json
import os
from pathlib import Path

import pytest


def _matches(node, target):
    return node == target or node.startswith(target + '::') or node.startswith(target + '[')


class Recorder:
    def __init__(self, path, request_id, target):
        self.path = Path(path)
        self.target = target.removeprefix('./')
        self.expected, self.raw, self.selected, self.deselected = set(), set(), [], []
        self.items, self.started, self.errors, self.skips = {}, [], [], []
        self.request_id, self.duplicate = request_id, False

    def pytest_collectreport(self, report):
        if report.failed:
            self.errors.append(report.nodeid)
        if report.skipped:
            self.skips.append(report.nodeid)
        for item in getattr(report, 'result', ()):
            if isinstance(item, pytest.Item) and _matches(item.nodeid, self.target):
                self.expected.add(item.nodeid)

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, session, config, items):
        self.raw = {item.nodeid for item in items}
        self.expected.update(self.raw)
        yield
        self.selected = [item.nodeid for item in items]

    def pytest_deselected(self, items):
        self.deselected.extend(item.nodeid for item in items)

    def pytest_runtest_logstart(self, nodeid, location):
        self.started.append(nodeid)

    def pytest_runtest_logreport(self, report):
        stages = self.items.setdefault(report.nodeid, {})
        if report.when in stages:
            self.duplicate = True
        stages[report.when] = {'outcome': report.outcome,
                              'wasxfail': hasattr(report, 'wasxfail')}

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):
        data = {'schema_version': 2, 'request_id': self.request_id,
                'target': self.target, 'target_missing': not bool(self.target),
                'session_finished': True, 'exit_code': int(exitstatus),
                'expected': sorted(self.expected), 'selected': self.selected,
                'deselected': self.deselected, 'started': self.started,
                'items': self.items, 'collection_errors': self.errors,
                'collection_skips': self.skips,
                'duplicate_reports': self.duplicate,
                'versions': {'pytest': pytest.__version__}}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        staging = self.path.with_suffix('.part')
        try:
            with staging.open('w', encoding='utf-8') as stream:
                json.dump(data, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(staging, self.path)
        finally:
            staging.unlink(missing_ok=True)


def pytest_configure(config):
    path = os.environ.get('TOWER_REMOTE_TEST_REPORT')
    if path:
        config.pluginmanager.register(Recorder(path,
                                               os.environ.get('TOWER_REMOTE_TEST_REQUEST_ID', ''),
                                               os.environ.get('TOWER_REMOTE_TEST_TARGET', '')),
                                      'tower-remote-test-recorder')
