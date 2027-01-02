"""持久创建意图：锁文件、原子记录和保守恢复。"""
import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.ai_opencode.attempt as attempts


class AttemptTest(unittest.TestCase):
    def setUp(self):
        self.tmp=self.enterContext(tempfile.TemporaryDirectory())
        self.root=Path(self.tmp)/'records'
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_OPENCODE_DELIVERY_STATE':str(self.root)}))
        self.data={'workspace':'w1','cwd':self.tmp,'prompt':'private original'}

    def record(self):
        return dict(fingerprint=attempts.fingerprint(self.data),state='unknown',name='tower-test',
                    workspace='w1',cwd=os.path.realpath(self.tmp),started_ms=1000,pane='w1:p2',tab='w1:t2')

    def test_same_attempt_has_an_independent_nonblocking_lock(self):
        with attempts.locked(self.data):
            with self.assertRaises(BlockingIOError):
                with attempts.locked(self.data):
                    self.fail('second lock must not enter')
        self.assertEqual([p.suffix for p in self.root.iterdir()], ['.lock'])

    def test_roundtrip_is_private_atomic_and_contains_no_prompt(self):
        with attempts.locked(self.data) as (path,old):
            self.assertIsNone(old)
            attempts.save(path,self.record())
        with attempts.locked(self.data) as (path,old):
            self.assertEqual(old,self.record())
            self.assertEqual(path.stat().st_mode&0o777,0o600)
            self.assertNotIn(self.data['prompt'],path.read_text())
        self.assertEqual(sorted(p.suffix for p in self.root.iterdir()),['.json','.lock'])

    def test_fingerprint_includes_workspace_real_directory_and_exact_prompt(self):
        first=attempts.fingerprint(self.data)
        for key,value in (('workspace','w2'),('cwd','/'),('prompt','private original\n')):
            self.assertNotEqual(first,attempts.fingerprint(dict(self.data,**{key:value})))
        self.assertEqual(first,attempts.fingerprint(dict(self.data,cwd=self.tmp+'/./')))

    def test_invalid_record_is_not_treated_as_new_attempt(self):
        with attempts.locked(self.data) as (path,_):
            attempts.save(path,self.record())
        for raw in ('broken','{}','[]',json.dumps(dict(self.record(),fingerprint='wrong'))):
            path.write_text(raw)
            with self.assertRaises(RuntimeError):
                with attempts.locked(self.data):
                    self.fail('invalid record cannot become a fresh attempt')
