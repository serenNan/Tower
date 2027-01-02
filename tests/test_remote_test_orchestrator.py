"""Mac 后台请求生命周期回归；所有远端接口使用 mock。"""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_app.remote_test import orchestrator, preflight, installation


class BackgroundTests(unittest.TestCase):
    def test_scanning_is_background_and_slot_is_bounded(self):
        release = threading.Event()
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            with patch.object(manager, '_perform', side_effect=lambda *a: release.wait(2)):
                started = time.monotonic()
                first = manager.submit('/repo', 'tests/a.py', ['a.py'])
                self.assertLess(time.monotonic() - started, .5)
                self.assertEqual(first['phase'], 'preparing')
                self.assertEqual(manager.submit('/repo', 'tests/a.py', ['a.py'])['code'], 'busy')
                release.set()
                manager.close()

    def test_unsent_orphan_is_terminal_before_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            record = manager.ledger.create('orphan', {'repo': '/repo'})
            stage = Path(record['staging'])
            stage.mkdir()
            (stage / '.owner').write_text(record['token'])
            manager.recover(record)
            self.assertEqual(manager.ledger.read('orphan')['code'], 'client_lost')
            self.assertFalse(stage.exists())

    def test_possible_send_offline_is_unknown_not_false(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            record = manager.ledger.create('orphan', {})
            record['reserve_sent'] = True
            with patch('tower_app.remote_test.client.query', side_effect=OSError('offline')):
                manager.recover(record)
            self.assertIsNone(manager.ledger.read('orphan')['ran'])
            self.assertEqual(manager.ledger.read('orphan')['code'], 'transport_unknown')

    def test_result_wait_is_capped(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            with self.assertRaises(ValueError):
                manager.result('missing', wait=6)


class SelectionTests(unittest.TestCase):
    def test_static_heavy_never_imports_target(self):
        project = {'project_id': 'x', 'profile_revision': 1,
                   'heavy_rules': [{'pattern': 'tests/bcrypt*', 'classification': 'heavy',
                                    'reason': 'bcrypt'}]}
        with patch('tower_app.remote_test.registry.resolve', return_value=project), \
             patch('tower_app.remote_test.client.status', return_value={'enabled': True}), \
             patch('tower_app.remote_test.client.room', return_value='内存不够'):
            result = preflight.inspect('/repo', 'tests/bcrypt_side_effect.py')
        self.assertEqual(result['classification'], 'heavy')
        self.assertEqual((result['remote']['code'], result['remote']['reason'], result['remote_status']),
                         ('busy', '内存不够', {'enabled': True}))

    def test_install_plan_is_independent_and_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            first = installation.plan(Path(temp), '2.0.0', Path(__import__('sys').executable))
            second = installation.plan(Path(temp), '2.0.0', Path(__import__('sys').executable))
            self.assertEqual(first, second)
            self.assertFalse(list(Path(temp).iterdir()))
            self.assertIn('/versions/2.0.0', str(first))

class RecoveryEvidenceTests(unittest.TestCase):
    def test_generated_id_matches_wire_schema_and_repeat_does_not_spawn(self):
        from tower_app.remote_test.protocol import request_timestamp
        release = threading.Event()
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            with patch.object(manager, '_perform', side_effect=lambda *a: release.wait(1)) as perform:
                first = manager.submit('/repo', 'tests/a.py', ['a.py'])
                request_timestamp(first['request_id'])
                duplicate = manager.submit('/repo', 'tests/a.py', ['a.py'], request_id=first['request_id'])
                self.assertEqual(duplicate['request_id'], first['request_id'])
                self.assertEqual(perform.call_count, 1)
                release.set()
                manager.close()

    def test_no_record_requires_authoritative_coverage_and_expiry(self):
        from tower_app.remote_test.protocol import new_request_id, envelope
        import datetime
        for covered, expected in [(True, 'reservation_expired'), (False, 'transport_unknown')]:
            with self.subTest(covered=covered), tempfile.TemporaryDirectory() as temp:
                manager = orchestrator.Manager(Path(temp))
                record = manager.ledger.create(new_request_id(), {})
                expiry = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=360)
                record.update(reserve_sent=True, reserve_not_after_utc=expiry.isoformat())
                reply = envelope(record['request_id'], 'no_record', boot_id='boot',
                                 retention_complete=covered, retention_floor=0, server_utc=time.time())
                with patch('tower_app.remote_test.client.query', return_value=reply):
                    result = manager.recover(record)
                self.assertEqual(result['code'], expected)

    def test_source_changed_does_not_connect_or_upload(self):
        class Changed(ValueError):
            code = 'source_changed'
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            with patch('tower_app.remote_test.registry.resolve', side_effect=Changed('changed')), \
                 patch('tower_app.remote_test.client.Channel') as channel:
                first = manager.submit('/repo', 'tests/a.py', ['a.py'])
                manager.worker.join(1)
                self.assertEqual(manager.result(first['request_id'])['code'], 'source_changed')
                channel.assert_not_called()

    def test_result_does_not_wait_for_remote_orphan_query(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            record = manager.ledger.create('orphan', {})
            record['reserve_sent'] = True
            manager.ledger.write(record)
            with patch('tower_app.remote_test.client.query', side_effect=lambda _: time.sleep(.8)):
                started = time.monotonic()
                manager.result('orphan')
                self.assertLess(time.monotonic() - started, .2)
                manager.close()

class ResultEvidenceTests(unittest.TestCase):
    def test_passed_without_manifest_attachment_is_not_green(self):
        from tower_app.remote_test import attachments, protocol
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            expected = dict(request_id='id', content_digest='a'*64, identity_digest='b'*64, archive_digest='c'*64)
            result = protocol.envelope('id', 'passed', ran=True, **{k: v for k, v in expected.items() if k != 'request_id'},
                                       pytest_exit_code=0, attachments={})
            self.assertEqual(manager._verify(result, expected)['code'], 'report_invalid')

    def test_oversized_descriptor_does_not_fetch_pages(self):
        from tower_app.remote_test import protocol
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            expected = dict(request_id='id', content_digest='a'*64, identity_digest='b'*64, archive_digest='c'*64)
            bad = dict(name='report', pages=100000000, size=999999999, sha256='x')
            result = protocol.envelope('id', 'passed', ran=True, **{k: v for k, v in expected.items() if k != 'request_id'},
                                       pytest_exit_code=0, attachments={'report': bad, 'manifest': bad})
            with patch('tower_app.remote_test.client.attachment') as fetch:
                self.assertEqual(manager._verify(result, expected)['code'], 'report_invalid')
                fetch.assert_not_called()

class InstallationTests(unittest.TestCase):
    def test_preserves_unrelated_and_existing_identical_codex_is_idempotent(self):
        import json
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / '.claude.json').write_text('{"theme":"dark","mcpServers":{"other":{"command":"x"}}}')
            first = installation.plan(home, '2.0.0')
            self.assertIn('"theme": "dark"', first['files'][0]['diff'])
            codex = next(item for item in first['files'] if item['host'] == 'codex')
            body = ''.join(line[1:] for line in codex['diff'].splitlines(True)
                           if line.startswith('+') and not line.startswith('+++'))
            (home / '.codex').mkdir()
            (home / '.codex/config.toml').write_text(body)
            second = installation.plan(home, '2.0.0')
            self.assertEqual(next(item for item in second['files'] if item['host'] == 'codex')['diff'], '')

class DispatchPipelineTests(unittest.TestCase):
    def test_upload_is_background_reserve_intent_is_durable_and_no_double_execute(self):
        from tower_app.remote_test import protocol
        release, uploading = threading.Event(), threading.Event()
        events = []
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            project = {'project_id': 'p', 'profile_id': 'p-test', 'profile_revision': 1}
            bundle = {'manifest': {**project, 'test': 'tests/a.py'}, 'content_digest': 'a',
                      'identity_digest': 'b', 'archive_digest': 'c', 'archive_path': '/unused.zip'}
            class Channel:
                def send(self, frame):
                    events.append(frame['action'])
                    if frame['action'] == 'reserve':
                        request = frame['request']
                        self.request_id = request['request_id']
                        assert manager.ledger.read(self.request_id)['reserve_sent'] is True
                        assert 'manifest' in request
                def receive(self, timeout):
                    if len(events) == 1:
                        return {'code': 'accepted', 'token': 'tok', 'upload_path': 'D:/owned.zip'}
                    return protocol.envelope(self.request_id, 'cancelled', ran=False)
                def lease(self, *args):
                    events.append('lease')
                def close(self):
                    pass
            def upload(*args, **kwargs):
                events.append('upload')
                uploading.set()
                release.wait(2)
            with patch('tower_app.remote_test.registry.resolve', return_value=project), \
                 patch('tower_app.remote_test.manifest.build', return_value=bundle), \
                 patch('tower_app.remote_test.manifest.verify_source'), \
                 patch('tower_app.remote_test.client.status', return_value={'enabled': True}), \
                 patch('tower_app.remote_test.client.room', return_value=''), \
                 patch('tower_app.remote_test.client.Channel', Channel), \
                 patch('tower_app.remote_test.client.copy', side_effect=upload):
                started = time.monotonic()
                result = manager.submit('/repo', 'tests/a.py', ['a.py'])
                self.assertLess(time.monotonic() - started, .5)
                self.assertTrue(uploading.wait(.5))
                self.assertEqual(manager.result(result['request_id'])['phase'], 'uploading')
                release.set()
                manager.worker.join(1)
                self.assertEqual(events, ['reserve', 'lease', 'upload', 'execute'])
                self.assertEqual(manager.result(result['request_id'])['code'], 'cancelled')
                self.assertFalse(Path(result['staging']).exists())

class StaticRulesTests(unittest.TestCase):
    def test_marker_dependency_platform_unknown_and_history(self):
        base = {'project_id': 'p', 'profile_revision': 2}
        rules = [({'nodeids': ['tests/a.py*'], 'dependencies': ['bcrypt']}, 'heavy'),
                 ({'pattern': 'tests/a.py*', 'markers': ['browser']}, 'heavy'),
                 ({'pattern': 'tests/a.py*', 'platform': 'darwin'}, 'unsupported'),
                 ({'pattern': 'tests/a.py*', 'classification': 'light'}, 'light')]
        for rule, expected in rules:
            self.assertEqual(preflight.choose({**base, 'heavy_rules': [rule]}, 'tests/a.py')['classification'], expected)
        sample = {**base, 'test': 'tests/a.py', 'code': 'passed', 'verified_complete': True, 'elapsed_s': 121}
        self.assertEqual(preflight.choose(base, 'tests/a.py', [sample])['classification'], 'heavy')
        for change in [{'code': 'timeout'}, {'profile_revision': 1}, {'verified_complete': False}]:
            self.assertEqual(preflight.choose(base, 'tests/a.py', [{**sample, **change}])['classification'], 'unknown')

    def test_installer_rejects_unrecognized_toml_conflict_without_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            (home / '.codex').mkdir()
            target = home / '.codex/config.toml'
            original = '[mcp_servers."tower-remote-test-v2"]\ncommand="old"\n'
            target.write_text(original)
            with self.assertRaises(ValueError):
                installation.plan(home)
            self.assertEqual(target.read_text(), original)

class GateProtectionTests(unittest.TestCase):
    def test_disabled_busy_offline_never_upload_or_open_channel(self):
        states = [{'enabled': False}, {'enabled': True, 'reservation': {'request_id': 'other'}},
                  OSError('ssh unavailable')]
        for state in states:
            with self.subTest(state=str(state)), tempfile.TemporaryDirectory() as temp:
                manager = orchestrator.Manager(Path(temp))
                effects = {'side_effect': state} if isinstance(state, Exception) else {'return_value': state}
                with patch('tower_app.remote_test.registry.resolve', return_value={}), \
                     patch('tower_app.remote_test.client.status', **effects), \
                     patch('tower_app.remote_test.client.copy') as copy, \
                     patch('tower_app.remote_test.client.Channel') as channel:
                    first = manager.submit('/repo', 'tests/a.py', ['a.py'])
                    manager.worker.join(1)
                    expected = 'offline' if isinstance(state, Exception) else ('busy' if state['enabled'] else 'disabled')
                    self.assertEqual(manager.result(first['request_id'])['code'], expected)
                    channel.assert_not_called()
                    copy.assert_not_called()

    def test_short_of_memory_is_busy_and_never_uploads(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            with patch('tower_app.remote_test.registry.resolve', return_value={}), \
                 patch('tower_app.remote_test.client.status', return_value={'enabled': True}), \
                 patch('tower_app.remote_test.client.room', return_value='Windows 只剩 1.0G 内存'), \
                 patch('tower_app.remote_test.manifest.build') as build, \
                 patch('tower_app.remote_test.client.Channel') as channel:
                rid = manager.submit('/repo', 'tests/a.py', ['a.py'])['request_id']
                manager.worker.join(1)
                result = manager.result(rid)
            self.assertEqual((result['code'], result['reason'], result['ran'], result['terminal']),
                             ('busy', 'Windows 只剩 1.0G 内存', False, True))
            build.assert_not_called()
            channel.assert_not_called()

    def test_shell_metacharacters_reject_before_connection(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = orchestrator.Manager(Path(temp))
            with patch('tower_app.remote_test.client.status') as status:
                response = manager.submit('/repo', 'tests/a.py;rm', ['a.py'])
                self.assertEqual(response['code'], 'invalid_request')
                status.assert_not_called()
