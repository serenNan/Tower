"""真实内部CLI退出语义→Mac query/attachment；只替换SSH为本地CLI调用。"""
import io
import subprocess
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tower_app.remote_test import attachments, client, policy, protocol
from tower_app.remote_test.__main__ import _main
from tower_app.remote_test.orchestrator import Manager
from tower_app.remote_test.service import WindowsService


class QueryTests(unittest.TestCase):
    def test_no_record_non_green_terminal_and_attachment_are_query_success(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            service = WindowsService(root)
            rid = protocol.new_request_id()
            codes = []
            def loopback(args, **kwargs):
                stream = io.StringIO()
                with patch.object(policy, 'TOOL_ROOT', root), redirect_stdout(stream):
                    code = _main(args)
                codes.append(code)
                return subprocess.CompletedProcess(args, code, stdout=stream.getvalue(), stderr='')
            with patch.object(client, 'remote', side_effect=loopback):
                self.assertEqual(client.query(rid)['code'], 'no_record')
                descriptor = attachments.write(service.store.state / 'results' / rid, 'report', {'actual': True})
                with service.store.lock():
                    value = service.store.load()
                    value['records'][rid] = protocol.envelope(rid, 'test_failed', ran=True,
                        attachments={'report': descriptor}, created=__import__('time').time(),
                        identity_digest='a'*64, content_digest='b'*64, archive_digest='c'*64)
                    service.store.save(value)
                self.assertEqual(client.query(rid)['code'], 'test_failed')
                page = client.attachment(rid, 'report', 0)
                self.assertEqual(attachments.assemble([page], descriptor), {'actual': True})
            self.assertEqual(codes, [0, 0, 0])

    def test_old_controller_status_is_rejected(self):
        with patch.object(client, 'remote', return_value=subprocess.CompletedProcess(
                [], 0, stdout='{"enabled":true}', stderr='')):
            with self.assertRaises(protocol.ProtocolError) as error:
                client.status()
        self.assertEqual(error.exception.code, 'unsupported_environment')


class OwnershipTests(unittest.TestCase):
    def test_two_managers_same_id_only_one_owner_starts(self):
        with tempfile.TemporaryDirectory() as temp:
            first, second = Manager(Path(temp)), Manager(Path(temp))
            rid = protocol.new_request_id()
            release, started = threading.Event(), threading.Event()
            calls = []
            def perform(record):
                calls.append(record['request_id'])
                started.set()
                release.wait(2)
            with patch.object(first, '_perform', side_effect=perform), \
                 patch.object(second, '_perform', side_effect=perform):
                one = first.submit('/repo', 'tests/a.py', ['a.py'], request_id=rid)
                self.assertTrue(started.wait(.5))
                two = second.submit('/repo', 'tests/a.py', ['a.py'], request_id=rid)
                self.assertEqual(one['request_id'], two['request_id'])
                self.assertEqual(calls, [rid])
                self.assertIsNone(second.worker)
                release.set()
                first.close()

    def test_failed_owner_claim_never_creates_record(self):
        with tempfile.TemporaryDirectory() as temp:
            manager = Manager(Path(temp))
            with patch.object(manager.ledger, 'owner_lock', return_value=None), \
                 patch.object(manager.ledger, 'create') as create:
                result = manager.submit('/repo', 'tests/a.py', ['a.py'])
                self.assertEqual(result['code'], 'busy')
                create.assert_not_called()

class ControllerIdentityTests(unittest.TestCase):
    def test_status_requires_matching_sealed_controller_path(self):
        import json
        value = {'schema_version': 2, 'protocol': 2, 'tool_version': 'v2-abc',
                 'controller_file': 'D:/Tools/AI-Tools/remote_test/versions/v2-abc/remote_test/service.py'}
        with patch.object(client, 'remote', return_value=subprocess.CompletedProcess(
                [], 0, stdout=json.dumps(value), stderr='')):
            self.assertTrue(client.status()['controller_verified'])
        value['controller_file'] = 'D:/Projects/Tower/remote_test/service.py'
        with patch.object(client, 'remote', return_value=subprocess.CompletedProcess(
                [], 0, stdout=json.dumps(value), stderr='')):
            with self.assertRaises(protocol.ProtocolError):
                client.status()

class BoundedRecoveryTests(unittest.TestCase):
    def test_two_orphans_only_one_query_and_no_queued_owner_handles(self):
        import time
        with tempfile.TemporaryDirectory() as temp:
            manager = Manager(Path(temp))
            ids = [protocol.new_request_id(), protocol.new_request_id()]
            for rid in ids:
                record = manager.ledger.create(rid, {})
                record['reserve_sent'] = True
                manager.ledger.write(record)
            entered, release = threading.Event(), threading.Event()
            def query(rid):
                entered.set()
                release.wait(2)
                return protocol.envelope(rid, 'client_lost', ran=False)
            with patch.object(client, 'query', side_effect=query) as remote:
                manager.result(ids[0])
                self.assertTrue(entered.wait(.5))
                started = time.monotonic()
                second = manager.result(ids[1])
                self.assertLess(time.monotonic() - started, .2)
                self.assertEqual(second['code'], 'transport_unknown')
                self.assertEqual(remote.call_count, 1)
                owner = manager.ledger.owner_lock(ids[1])
                self.assertIsNotNone(owner)
                owner.close()
                first_thread = manager.recovery
                release.set()
                first_thread.join(1)
                self.assertIsNone(manager.recovery)
                manager.result(ids[1])
                second_thread = manager.recovery
                if second_thread:
                    second_thread.join(1)
                self.assertEqual(remote.call_count, 2)
            manager.close()
