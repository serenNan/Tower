import tempfile
import unittest
from pathlib import Path
from tower_app.remote_test import admission, policy

class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.clock = [100.0]
        self.store = admission.Admission(self.root, boot='boot', tick=lambda: self.clock[0])
        policy.heartbeat(self.root, 'gui', boot='boot', tick=100)
        policy.update(self.root, enabled=True)
        self.request = {'request_id': '100000-12345678-1234-1234-1234-123456789abc',
                        'identity_digest': 'a'*64, 'project_id': 'test', 'test': 'tests/a.py',
                        'timeout': 300, 'reserve_send_at_utc': 100, 'reserve_not_after_utc': 160}
    def reserve(self):
        return self.store.reserve(self.request, now=100)
    def test_reservation_visible_busy_idempotent_and_conflict(self):
        first = self.reserve()
        self.assertEqual(first['phase'], 'reserved')
        self.assertEqual(first['token'], self.reserve()['token'])
        self.assertEqual(self.store.reserve({**self.request, 'test':'tests/b.py'}, now=100)['code'], 'request_conflict')
        other = {**self.request, 'request_id':self.request['request_id'].replace('12345678','22345678')}
        self.assertEqual(self.store.reserve(other, now=100)['code'], 'busy')
    def test_expired_never_reexecutes_and_boot_recovers(self):
        self.reserve(); self.clock[0] = 161
        self.assertEqual(self.store.result(self.request['request_id'], now=100)['code'], 'reservation_expired')
        self.assertEqual(self.reserve()['code'], 'reservation_expired')
    def test_stale_gui_and_late_reserve_rejected(self):
        self.clock[0] = 106
        self.assertEqual(self.reserve()['code'], 'gui_lost')
        self.clock[0] = 100
        self.assertEqual(self.store.reserve(self.request, now=461)['code'], 'reservation_expired')
    def test_old_boot_terminal_before_cleanup(self):
        self.reserve()
        newer = admission.Admission(self.root, boot='other', tick=lambda: 1)
        self.assertEqual(newer.result(self.request['request_id'], now=100)['code'], 'reservation_expired')
    def test_heartbeat_token_sequence_and_disconnect(self):
        r = self.reserve()
        self.assertFalse(self.store.heartbeat(r['request_id'], 'bad', 1))
        self.assertTrue(self.store.heartbeat(r['request_id'], r['token'], 1))
        self.assertFalse(self.store.heartbeat(r['request_id'], r['token'], 1))
        self.store.channel_lost(r['request_id'], r['token'])
        self.assertEqual(self.store.result(r['request_id'], now=100)['code'], 'client_lost')
    def test_compact_protocol_request_id_accepted(self):
        self.request['request_id']='100000-12345678123412341234123456789abc'
        self.assertEqual(self.reserve()['code'],'accepted')
    def test_retention_floor_rejects_unknown_earlier_id(self):
        with self.store.lock():
            value=self.store.load();value['retention_floor']=101;self.store.save(value)
        self.assertEqual(self.reserve()['code'],'result_expired')
    def test_cancel_before_claim_never_enters_receiving(self):
        record=self.reserve();policy.update(self.root,stop=True)
        result=self.store.claim(record['request_id'],record['token'])
        self.assertEqual(result['code'],'cancelled');self.assertFalse(result['ran'])
    def test_free_worker_reclaims_active_as_orphan(self):
        record=self.reserve();self.store.phase(record['request_id'],'running',ran=True)
        result=self.store.result(record['request_id'],now=100)
        self.assertEqual(result['code'],'runner_error');self.assertTrue(result['ran'])
        self.assertEqual(result['reason'],'orphan_reclaimed')
    def test_late_heartbeat_never_revives_expired_lease(self):
        record=self.reserve();self.clock[0]=111
        self.assertFalse(self.store.heartbeat(record['request_id'],record['token'],1))
    def test_reserved_gui_loss_becomes_terminal(self):
        record=self.reserve();self.clock[0]=106
        self.store.heartbeat(record['request_id'],record['token'],1)
        self.assertEqual(self.store.result(record['request_id'],now=100)['code'],'gui_lost')
    def test_upload_heartbeat_renews_reservation_bounded_by_total_timeout(self):
        record=self.reserve()
        for seq in range(1,15):
            self.clock[0]=100+seq*5
            policy.heartbeat(self.root,'gui',boot='boot',tick=self.clock[0])
            self.assertTrue(self.store.heartbeat(record['request_id'],record['token'],seq))
        result=self.store.claim(record['request_id'],record['token'])
        self.assertEqual(result['phase'],'receiving')
        self.assertLessEqual(result['reserved_until'],400)
    def test_complete_descendant_evidence_can_clear_block(self):
        record=self.reserve()
        proof={'complete':True,'after_terminate':True,'members':[{'pid':123,'created':'old'}]}
        self.store.complete(record['request_id'],'runner_error',ran=True,descendants_confirmed=False,descendant_proof=proof)
        from unittest.mock import patch
        with patch('tower_app.remote_test.lifetime.identity_gone',return_value=True):
            with self.store.lock():
                value=self.store.load();self.store.recover(value);self.store.save(value)
            self.assertNotEqual(self.store.load().get('unconfirmed_descendants_boot'),'boot')
    def test_incomplete_evidence_keeps_block_even_when_root_gone(self):
        record=self.reserve()
        self.store.complete(record['request_id'],'runner_error',ran=True,descendants_confirmed=False,
                            descendant_proof={'complete':False,'after_terminate':True,'members':[]})
        from unittest.mock import patch
        with patch('tower_app.remote_test.lifetime.identity_gone',return_value=True):
            with self.store.lock():
                value=self.store.load();self.store.recover(value);self.store.save(value)
            self.assertEqual(self.store.load()['unconfirmed_descendants_boot'],'boot')
