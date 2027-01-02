import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from tower_app.remote_test import admission,execution,policy
from tower_app.remote_test.service import WindowsService

class RecoveryIOTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.store=admission.Admission(self.root,boot='boot',tick=lambda:100)
        policy.heartbeat(self.root,'gui',boot='boot',tick=100);policy.update(self.root,enabled=True)
        self.request={'request_id':'100000-'+'a'*32,'identity_digest':'a'*64,'project_id':'p',
                      'test':'tests/a.py','timeout':300,'reserve_send_at_utc':100,'reserve_not_after_utc':160}
        self.record=self.store.reserve(self.request,now=100)
        self.service=WindowsService.__new__(WindowsService);self.service.root=self.root
        self.service.registry=self.root;self.service.store=self.store
    def test_result_and_status_without_transition_do_not_save(self):
        with patch.object(self.store,'save',wraps=self.store.save) as save:
            self.store.result(self.record['request_id'],now=100);self.service.status()
        save.assert_not_called()
    def test_cleaned_records_are_not_reprocessed_or_rewritten(self):
        self.store.complete(self.record['request_id'],'cancelled',ran=False)
        self.service.retry_cleanup()
        with patch.object(self.store,'save',wraps=self.store.save) as save,patch('tower_app.remote_test.storage.cleanup') as cleanup:
            for _ in range(3):self.service.retry_cleanup()
        save.assert_not_called();cleanup.assert_not_called()
    def test_monitor_snapshot_sharing_failure_is_inside_grace(self):
        original=self.store.snapshot;job=Mock();job.poll.return_value=0;job.memory_exceeded.return_value=False
        with patch.object(self.store,'snapshot',side_effect=[PermissionError('sharing'),original(self.record['request_id'])]),patch.object(execution.time,'sleep'):
            result=execution.monitor(self.store,self.record['request_id'],job,policy.read(self.root),self.root/'log',lambda data:None)
        self.assertEqual(result['code'],'completed');job.stop.assert_not_called()
    def test_cross_boot_unconfirmed_record_becomes_cleanable(self):
        self.store.complete(self.record['request_id'],'runner_error',ran=True,descendants_confirmed=False)
        newer=admission.Admission(self.root,boot='new-boot',tick=lambda:1)
        with newer.lock():
            value=newer.load();newer.recover(value)
        self.assertTrue(newer.load()['records'][self.record['request_id']]['descendants_confirmed'])
        self.assertIsNone(newer.load().get('unconfirmed_descendants_boot'))
    def test_named_orphan_is_recovered_and_access_denied_keeps_busy(self):
        self.store.phase(self.record['request_id'],'running',ran=True,job_name='Global\\tower-rt-'+self.record['request_id'])
        with patch('tower_app.remote_test.admission_recovery.recover_named',return_value={'confirmed':False,'proof':{}}):
            self.store.result(self.record['request_id'],now=100)
        self.assertEqual(self.store.load()['unconfirmed_descendants_boot'],'boot')
        with patch('tower_app.remote_test.admission_recovery.recover_named',return_value={'confirmed':True,'proof':{}}):
            with self.store.lock():
                value=self.store.load();self.store.recover(value)
        self.assertIsNone(self.store.load().get('unconfirmed_descendants_boot'))
    def test_named_job_absent_zero_active_and_denied_are_distinct(self):
        from tower_app.remote_test import winjob_evidence
        record={**self.record,'job_name':winjob_evidence.job_name(self.record['request_id'])}
        api=Mock();api.open_job.return_value=None
        self.assertTrue(winjob_evidence.recover_named(record,api=api)['confirmed'])
        api.stop.assert_not_called()
        api.open_job.return_value=11;api.active_count.return_value=0
        self.assertTrue(winjob_evidence.recover_named(record,api=api)['confirmed'])
        api.stop.assert_called_once_with(11);api.close.assert_called_once_with(11)
        api.open_job.side_effect=PermissionError('DACL denied')
        self.assertFalse(winjob_evidence.recover_named(record,api=api)['confirmed'])
    def test_many_already_clean_records_do_not_trigger_cleanup_or_save(self):
        self.store.complete(self.record['request_id'],'cancelled',ran=False)
        self.service.retry_cleanup()
        with self.store.lock():
            value=self.store.load();template=dict(value['records'][self.record['request_id']])
            for n in range(1000):value['records'][f'clean-{n}']={**template,'request_id':f'clean-{n}'}
            self.store.save(value)
        with patch.object(self.store,'save') as save,patch('tower_app.remote_test.storage.cleanup') as cleanup:
            self.service.retry_cleanup()
        save.assert_not_called();cleanup.assert_not_called()
    def test_lost_same_boot_proof_is_not_assumed_clear(self):
        with self.store.lock():
            value=self.store.load();value['unconfirmed_descendants_boot']='boot'
            self.store.save(value);self.store.recover(value)
        self.assertEqual(self.store.load()['unconfirmed_descendants_boot'],'boot')
