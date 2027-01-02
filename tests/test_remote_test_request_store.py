import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from tower_app.remote_test import admission,manifest,policy

class RequestStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.store=admission.Admission(self.root,boot='boot',tick=lambda:100)
        policy.heartbeat(self.root,'gui',boot='boot',tick=100);policy.update(self.root,enabled=True)
        self.manifest={'files':[{'path':f'tests/test_{n:05d}.py','kind':'test','size':1,'sha256':'a'*64} for n in range(10000)]}
    def request(self,n=0):
        return {'request_id':f'100000-{n:032x}','identity_digest':manifest.digest(self.manifest),
                'project_id':'p','test':'tests/a.py','manifest':self.manifest,'timeout':300,
                'reserve_send_at_utc':100,'reserve_not_after_utc':160}
    def test_ten_thousand_files_never_enter_hot_index_and_heartbeat_does_not_read_input(self):
        request=self.request();first=self.store.reserve(request,now=100)
        index=self.store.state/'index.json'
        self.assertLess(index.stat().st_size,8192)
        with patch.object(self.store,'request',side_effect=AssertionError('hot path loaded manifest')):
            self.assertTrue(self.store.heartbeat(first['request_id'],first['token'],1))
            self.assertEqual(self.store.result(first['request_id'],now=100)['code'],'accepted')
        loaded=self.store.request(first)
        self.assertEqual(len(loaded['manifest']['files']),10000)
        self.assertEqual(self.store.reserve(request,now=100)['token'],first['token'])
    def test_many_terminal_ids_stay_compact_and_input_files_are_removed(self):
        for n in range(12):
            request=self.request(n);reserved=self.store.reserve(request,now=100)
            self.store.complete(request['request_id'],'cancelled',ran=False)
            self.assertEqual(self.store.reserve(request,now=100)['code'],'cancelled')
        self.assertLess((self.store.state/'index.json').stat().st_size,32768)
        self.assertEqual(list((self.store.state/'incoming').glob('*.manifest.json')),[])
    def test_busy_and_conflict_never_leave_input_metadata(self):
        self.store.reserve(self.request(),now=100)
        before=set((self.store.state/'incoming').iterdir())
        self.assertEqual(self.store.reserve(self.request(1),now=100)['code'],'busy')
        different={**self.request(),'test':'tests/other.py'}
        self.assertEqual(self.store.reserve(different,now=100)['code'],'request_conflict')
        self.assertEqual(set((self.store.state/'incoming').iterdir()),before)
    def test_small_legacy_inline_manifest_migrates_and_large_index_refuses_before_parse(self):
        request=self.request();request['manifest']={'files':[]};request['identity_digest']=manifest.digest(request['manifest'])
        reserved=self.store.reserve(request,now=100)
        value=self.store.load();value['records'][reserved['request_id']]['request']=request
        policy.write_json(self.store.state/'index.json',value)
        with self.store.lock():loaded=self.store.load()
        self.assertNotIn('manifest',loaded['records'][reserved['request_id']]['request'])
        index=self.store.state/'index.json'
        with index.open('wb') as stream:stream.truncate(9*1024*1024)
        with patch.object(admission.json,'loads',side_effect=AssertionError('must not parse oversized index')):
            with self.assertRaisesRegex(ValueError,'index.*large'):self.store.load()
    def test_tampered_input_rejected_and_failed_publish_cleans_owned_input(self):
        reserved=self.store.reserve(self.request(),now=100)
        metadata=self.store.state/'incoming'/reserved['manifest_ref']
        policy.write_json(metadata,{'files':[]})
        with self.assertRaisesRegex(ValueError,'identity mismatch'):self.store.request(reserved)
        self.store.complete(reserved['request_id'],'cancelled',ran=False)
        with patch.object(self.store,'save',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):self.store.reserve(self.request(1),now=100)
        self.assertEqual(list((self.store.state/'incoming').glob('*.manifest.json')),[])
    def test_write_limit_rejects_new_request_without_poisoning_existing_index(self):
        from tower_app.remote_test import request_store
        first=self.store.reserve(self.request(),now=100)
        self.store.complete(first['request_id'],'cancelled',ran=False)
        path=self.store.state/'index.json';before=path.read_bytes()
        with patch.object(request_store,'INDEX_LIMIT',len(before)+8):
            with self.assertRaisesRegex(ValueError,'index too large'):
                self.store.reserve(self.request(1),now=100)
            loaded=self.store.load()
            self.assertIsNone(loaded['slot']);self.assertEqual(set(loaded['records']),{first['request_id']})
            self.assertEqual(path.read_bytes(),before)
        self.assertEqual(list((self.store.state/'incoming').glob('*.manifest.json')),[])
