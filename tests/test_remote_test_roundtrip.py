"""真实来源/服务/报告往返；仅替换 SSH transport、环境探针及 Windows Job。"""
import json
import os
import queue
import shutil
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tests import test_remote_test_manifest as fixtures
from tower_app.remote_test import admission, attachments, policy, service
from tower_app.remote_test.orchestrator import Manager


class FakeJob:
    calls = []

    def __init__(self, *_, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def spawn(self, args, cwd, env, output):
        self.calls.append(Path(cwd))
        target = args[args.index('-q') + 1]
        node = target
        if '::' not in node:
            node += '::test_a'
        report = {'schema_version': 2, 'request_id': env['TOWER_REMOTE_TEST_REQUEST_ID'],
                  'session_finished': True, 'exit_code': 0, 'target': target, 'expected': [node],
                  'selected': [node], 'deselected': [], 'started': [node],
                  'collection_errors': [], 'items': {node: {
                      phase: {'outcome': 'passed'} for phase in ('setup', 'call', 'teardown')}}}
        Path(env['TOWER_REMOTE_TEST_REPORT']).write_text(json.dumps(report))

    def poll(self):
        return 0

    def memory_exceeded(self):
        return False

    def stop(self):
        pass


class RoundtripTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ManifestTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        config = json.loads(self.fixture.config.read_text())
        config['projects'][0]['profile']['python'] = '/approved/fake/python'
        self.fixture.config.write_text(json.dumps(config))
        self.service = service.WindowsService(self.root / 'windows', self.fixture.config)
        self.service.store = admission.Admission(self.service.root, boot='boot', tick=lambda: 100)
        policy.heartbeat(self.service.root, 'gui', boot='boot', tick=100)
        policy.update(self.service.root, enabled=True)
        self.manager = Manager(self.root / 'ledger')
        self.addCleanup(self.manager.close)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        windows = self.service

        class Channel:
            def __init__(self):
                self.messages = queue.Queue()

            def send(self, frame):
                if frame['action'] == 'reserve':
                    self.messages.put(windows.reserve(frame['request']))
                elif frame['action'] == 'execute':
                    self.messages.put(windows.execute(frame['request_id'], frame['token'], frame['archive']))

            def receive(self, timeout):
                return self.messages.get(timeout=timeout)

            def lease(self, *_):
                pass

            def close(self):
                pass

        self.stack.enter_context(patch.dict(os.environ, {
            'TOWER_REMOTE_TEST_REGISTRY': str(self.fixture.config)}))
        adapters = {'Channel': Channel, 'status': windows.status, 'room': lambda: '', 'copy': lambda archive, path, timeout=60: shutil.copy2(archive, path),
                    'attachment': windows.attachment}
        for name, adapter in adapters.items():
            self.stack.enter_context(patch('tower_app.remote_test.client.' + name, adapter))
        self.stack.enter_context(patch('tower_app.remote_test.environment.verify', return_value={
            'python': 'synthetic', 'versions': {'pytest': '8'}}))
        self.stack.enter_context(patch('tower_app.remote_test.execution.WinJob', FakeJob))
        FakeJob.calls = []

    def run_request(self, target='tests/test_a.py'):
        accepted = self.manager.submit(str(self.fixture.repo), target, ['src'])
        self.manager.worker.join(5)
        self.assertFalse(self.manager.worker.is_alive())
        result = self.manager.ledger.read(accepted['request_id'])
        self.addCleanup(shutil.rmtree, result['staging'], True)
        return result

    def test_actual_bundle_service_job_result_and_staging_cleanup(self):
        result = self.run_request()
        self.assertEqual(result['code'], 'passed', result)
        self.assertTrue(result.get('verified_complete'))
        remote = self.service.result(result['request_id'])
        for key in ('identity_digest', 'content_digest', 'archive_digest'):
            self.assertEqual(result[key], remote[key])
        self.assertEqual(len(FakeJob.calls), 1)
        self.assertIn('runs', FakeJob.calls[0].parts)
        self.assertNotIn('snapshots', FakeJob.calls[0].parts)
        self.assertFalse(Path(result['staging']).exists(), result)
        self.assertFalse(result.get('cleanup_pending'))

    def test_same_content_separate_identity_and_tampered_attachment(self):
        first = self.run_request()
        second = self.run_request('tests/test_a.py::test_a')
        self.assertEqual(first['code'], 'passed', first)
        self.assertEqual(second['code'], 'passed', second)
        self.assertEqual(first['content_digest'], second['content_digest'])
        self.assertEqual(first['archive_digest'], second['archive_digest'])
        self.assertNotEqual(first['identity_digest'], second['identity_digest'])
        self.assertNotEqual(FakeJob.calls[0], FakeJob.calls[1])
        folder = self.service.store.state / 'results'
        foreign = json.loads((folder / first['request_id'] / 'manifest.attachment').read_text())
        descriptor = attachments.write(folder / second['request_id'], 'manifest', foreign)
        forged = {**second, 'attachments': {**second['attachments'], 'manifest': descriptor}}
        with self.assertRaises(ValueError) as caught:
            self.manager._verify(forged, second)
        self.assertEqual(caught.exception.code, 'identity_mismatch')
