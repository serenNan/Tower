import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from tower_app.remote_test import admission, execution, policy
from tower_app.remote_test.service import WindowsService
from tower_app.remote_test.locking import FileLock

class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.store=admission.Admission(self.root,boot='test',tick=lambda:100)
        policy.heartbeat(self.root,'gui',boot='test',tick=100)
        policy.update(self.root,enabled=True)
        self.service=WindowsService.__new__(WindowsService)
        self.service.root=self.root;self.service.registry=self.root;self.service.store=self.store
        self.request={'request_id':'100000-12345678-1234-1234-1234-123456789abc',
            'identity_digest':'a'*64,'content_digest':'b'*64,'archive_digest':'c'*64,
            'project_id':'test','profile_id':'test','profile_revision':1,'test':'tests/x.py',
            'timeout':300,'reserve_send_at_utc':100,'reserve_not_after_utc':160,'manifest':{'project_id':'test','profile_id':'test','profile_revision':1,'test':'tests/x.py'}}
        self.profile={'profile_id':'test','revision':1,'python':'approved'}
    def monitor(self,*args):
        with FileLock(self.root/"worker.lock"):
            return execution.monitor(self.store,*args)
    def reserved(self):
        from tower_app.remote_test.manifest import digest
        self.request['identity_digest']=digest(self.request['manifest'])
        return self.store.reserve(self.request,now=100)
    def test_gui_stale_save_cannot_undo_stop(self):
        before=policy.read(self.root)
        policy.update(self.root,stop=True)
        policy.update(self.root,enabled=True,cpu_percent=50,
                      expected_generation=before['stop_generation'])
        value=policy.read(self.root)
        self.assertFalse(value['enabled']);self.assertEqual(value['stop_generation'],1)
        self.assertEqual(value['cpu_percent'],50)
    def test_concurrent_policy_updates_preserve_all_generations(self):
        threads=[threading.Thread(target=policy.update,args=(self.root,),kwargs={'stop':True}) for _ in range(12)]
        for t in threads:t.start()
        for t in threads:t.join()
        value=policy.read(self.root)
        self.assertEqual(value['stop_generation'],12)
        self.assertEqual(value['revision'],14)
    def test_execute_wrong_path_does_not_touch_other_file(self):
        record=self.reserved();other=self.root/'unrelated.zip';other.write_bytes(b'keep')
        result=self.service.execute(record['request_id'],record['token'],other)
        self.assertEqual(result['code'],'identity_mismatch')
        self.assertFalse(result['ran']);self.assertTrue(other.exists())
    def test_duplicate_execute_is_not_rerun_and_run_is_cleaned(self):
        record=self.reserved();owned=Path(record['upload_path']);owned.write_bytes(b'archive')
        cache=self.store.state/'snapshots'/'test';cache.mkdir(parents=True);(cache/'x.py').write_text('pass')
        with patch('tower_app.remote_test.registry.profile',return_value=self.profile), \
             patch('tower_app.remote_test.environment.verify',return_value={}), \
             patch('tower_app.remote_test.storage.receive',return_value=cache), \
             patch.object(execution,'execute',return_value={'code':'test_failed','ran':True,'pytest_exit_code':1}) as run:
            first=self.service.execute(record['request_id'],record['token'],owned)
            second=self.service.execute(record['request_id'],record['token'],owned)
        self.assertEqual(first['code'],'test_failed');self.assertEqual(second['code'],'test_failed')
        run.assert_called_once();self.assertFalse(owned.exists())
        self.assertFalse((self.store.state/'runs'/record['request_id']).exists())
    def test_stop_reserved_then_execute_never_unpacks(self):
        record=self.reserved()
        with patch.object(self.service,'status',return_value={'active':None}):
            result=self.service.stop(wait=0)
        self.assertTrue(result['stopped'])
        with patch('tower_app.remote_test.storage.receive') as receive:
            result=self.service.execute(record['request_id'],record['token'],record['upload_path'])
        self.assertEqual(result['code'],'cancelled');receive.assert_not_called()
    def test_status_reserved_does_not_probe_worker(self):
        self.reserved()
        with patch('tower_app.remote_test.admission.FileLock') as lock:
            lock.return_value.__enter__=Mock();lock.return_value.__exit__=Mock()
            result=self.service.status()
            self.assertEqual(result['active']['phase'],'reserved')
            self.assertEqual([call.args[0].name for call in lock.call_args_list],['admission.lock'])
    def test_limit_update_failure_stops_instead_of_running_unlimited(self):
        record=self.reserved();self.store.phase(record['request_id'],'running',ran=True)
        job=Mock();job.poll.return_value=None
        initial=policy.read(self.root);policy.update(self.root,cpu_percent=50)
        job.set_cpu.side_effect=OSError('apply failed')
        result=self.monitor(record['request_id'],job,initial,self.root/'log',lambda b:None)
        self.assertEqual(result['code'],'limit_apply_failed');job.stop.assert_called_once()
    def test_disconnect_and_timeout_are_control_results(self):
        for expected in ('client_lost','timeout'):
            with self.subTest(expected=expected):
                record=self.reserved();self.store.phase(record['request_id'],'running',ran=True)
                if expected=='client_lost':
                    self.store.channel_lost(record['request_id'],record['token'])
                else:
                    self.store.tick=lambda:401
                    policy.heartbeat(self.root,'gui',boot='test',tick=401)
                    with self.store.lock():
                        value=self.store.load();value['records'][record['request_id']]['lease_until']=410
                        self.store.save(value)
                job=Mock();job.poll.return_value=None
                result=self.monitor(record['request_id'],job,policy.read(self.root),self.root/'log',lambda b:None)
                self.assertEqual(result['code'],expected);job.stop.assert_called_once()
                self.store.complete(record['request_id'],expected,ran=True)
                self.store.tick=lambda:100
                self.request={**self.request,'request_id':self.request['request_id'].replace('12345678','22345678')}
                policy.heartbeat(self.root,'gui',boot='test',tick=100)
    def test_memory_limit_needs_job_evidence(self):
        record=self.reserved();self.store.phase(record['request_id'],'running',ran=True)
        job=Mock();job.memory_exceeded.return_value=True
        result=self.monitor(record['request_id'],job,policy.read(self.root),self.root/'log',lambda b:None)
        self.assertEqual(result['code'],'resource_limit');job.stop.assert_called_once()
    def test_stop_not_confirmed_when_descendants_not_confirmed(self):
        record=self.reserved()
        self.store.complete(record['request_id'],'runner_error',ran=True,descendants_confirmed=False)
        self.assertFalse(self.service.stop(wait=0)['stopped'])
    def test_interrupted_receiving_is_not_reexecuted(self):
        record=self.reserved()
        with FileLock(self.root/'worker.lock'):
            claimed=self.store.claim(record['request_id'],record['token'])
            self.assertTrue(claimed['_claimed'])
        with patch('tower_app.remote_test.storage.receive') as receive:
            result=self.service.execute(record['request_id'],record['token'],record['upload_path'])
        self.assertEqual(result['phase'],'receiving');receive.assert_not_called()
    def test_persistence_error_after_worker_acquired_is_not_busy(self):
        record=self.reserved()
        with patch.object(self.service,'_execute',side_effect=OSError('disk full')):
            result=self.service.execute(record['request_id'],record['token'],record['upload_path'])
        self.assertEqual(result['code'],'runner_error');self.assertIsNone(result['ran'])
    def test_legacy_policy_normalizes_disabled_and_update_persists_new_schema(self):
        import json
        legacy={'enabled':True,'cpu_percent':50,'memory_mb':2048,'stop_generation':7}
        (self.root/'policy.json').write_text(json.dumps(legacy))
        value=policy.read(self.root)
        self.assertFalse(value['enabled']);self.assertEqual(value['stop_generation'],7)
        policy.update(self.root,cpu_percent=80)
        saved=json.loads((self.root/'policy.json').read_text())
        self.assertEqual(set(saved),set(policy.DEFAULT));self.assertFalse(saved['enabled'])
    def test_transient_policy_read_permission_does_not_kill_job(self):
        record=self.reserved();self.store.phase(record['request_id'],'running',ran=True)
        job=Mock();job.poll.return_value=0;job.memory_exceeded.return_value=False
        original=self.store.guard
        with patch.object(self.store,'guard',side_effect=[PermissionError('sharing'),original(self.store.load()['records'][record['request_id']])]),patch.object(execution.time,'sleep'):
            result=self.monitor(record['request_id'],job,policy.read(self.root),self.root/'log',lambda b:None)
        self.assertEqual(result['code'],'completed');job.stop.assert_not_called()
    def test_runner_clears_inherited_pytest_injection(self):
        from tower_app.remote_test import runner
        with patch.dict('os.environ',{'PYTEST_ADDOPTS':'-k skip','PYTEST_PLUGINS':'evil'}):
            env=runner.environment(self.root/'home')
        self.assertFalse('PYTEST_ADDOPTS' in env);self.assertFalse('PYTEST_PLUGINS' in env)
    def test_policy_replace_sharing_conflict_retries_without_losing_update(self):
        original=policy.os.replace;calls=[]
        def replace(source,dest):
            calls.append(1)
            if len(calls)<3:raise PermissionError('sharing conflict')
            return original(source,dest)
        with patch.object(policy.os,'replace',side_effect=replace),patch.object(policy.time,'sleep'):
            policy.update(self.root,cpu_percent=80)
        self.assertEqual(policy.read(self.root)['cpu_percent'],80);self.assertEqual(len(calls),3)
    def test_continuous_policy_sharing_conflict_stops_after_bounded_grace(self):
        record=self.reserved();self.store.phase(record['request_id'],'running',ran=True)
        job=Mock()
        with patch.object(self.store,'guard',side_effect=PermissionError('sharing')),patch.object(execution.time,'sleep') as sleep:
            result=self.monitor(record['request_id'],job,policy.read(self.root),self.root/'log',lambda b:None)
        self.assertEqual(result['code'],'runner_error');self.assertEqual(sleep.call_count,2)
        job.stop.assert_called_once()
    def test_execution_overrides_inherited_non_utf8_stdio(self):
        from tower_app.remote_test import runner
        with patch.dict('os.environ',{'PYTHONIOENCODING':'cp936'}):
            env=runner.environment(self.root/'utf8-home')
        self.assertEqual(env['PYTHONIOENCODING'],'utf-8')
