"""审核回归：启动前失败可恢复，已确认事实不降级，未知仍不重发。"""
import json, subprocess, unittest
from unittest import mock

from tests.opencode_launch_fixture import LaunchFixture, launch, new


class RecoveryTest(LaunchFixture, unittest.TestCase):
    def test_environment_failure_does_not_reserve_and_can_retry_after_recovery(self):
        with mock.patch.object(launch, 'environment', side_effect=OSError('read-only state')):
            code, body = self.response()
        self.assertEqual(code,502)
        self.assertEqual(self.count('tab','create'),0)
        self.assertEqual(list((self.state/'attempts').glob('*.json')),[])
        self.assertEqual(self.response()[0],201)
        self.assertEqual(self.count('tab','create'),1)

    def test_unknown_retry_does_not_prepare_environment_again(self):
        self.write_message=False
        self.assertEqual(self.response()[0],502)
        with mock.patch.object(launch,'environment',side_effect=AssertionError('must not prepare again')):
            self.assertEqual(self.response()[0],502)
        self.assertEqual(self.count('tab','create'),1)

    def test_accepted_receipt_survives_temporary_database_unavailability(self):
        expected=self.response()
        self.assertEqual(expected[0],201)
        self.db.write_bytes(b'corrupt while unavailable')
        self.assertEqual(self.response(),expected)
        record=json.loads(next((self.state/'attempts').glob('*.json')).read_text())
        self.assertEqual(record['state'],'accepted')
        self.assertEqual(self.count('tab','create'),1)

    def test_unknown_result_has_exact_record_path_for_manual_check(self):
        self.failure='tab'
        code,body=self.response()
        self.assertEqual(code,502)
        path=next((self.state/'attempts').glob('*.json')).resolve()
        self.assertEqual(body['attempt'],str(path))
        self.assertIn(str(path),body['error'])

    def test_lock_busy_returns_409_without_any_mutation(self):
        with mock.patch.object(launch.attempts,'locked',side_effect=BlockingIOError):
            code,body=self.response()
        self.assertEqual(code,409)
        self.assertEqual(self.count('tab','create'),0)
        self.assertEqual(self.count('agent','start'),0)

    def test_opencode_cannot_fall_through_legacy_codex_starter(self):
        with self.assertRaises(RuntimeError):
            new._start_agent(self.data(),'w1:p2')
        self.assertEqual(self.count('agent','start'),0)

    def _rejected_tab(self, code):
        original=self.cli
        rejected=[]
        def reject_once(args, **kwargs):
            if args[1:3]==['tab','create'] and not rejected:
                rejected.append(1)
                self.calls.append(args)
                return subprocess.CompletedProcess(args,1,'',json.dumps({'error':{'code':code}}))
            return original(args,**kwargs)
        self.cli_mock.side_effect=reject_once
        self.assertEqual(self.response()[0],502)

    def test_workspace_not_found_before_creation_can_retry(self):
        self._rejected_tab('workspace_not_found')
        self.assertEqual(self.response()[0],201)
        self.assertEqual(self.count('tab','create'),2)
        self.assertEqual(self.count('agent','start'),1)

    def test_invalid_env_before_creation_can_retry(self):
        self._rejected_tab('invalid_env')
        self.assertEqual(self.response()[0],201)
        self.assertEqual(self.count('tab','create'),2)
        self.assertEqual(self.count('agent','start'),1)

    def test_tab_create_failed_remains_unknown_and_is_never_retried(self):
        self._rejected_tab('tab_create_failed')
        self.assertEqual(self.response()[0],502)
        self.assertEqual(self.count('tab','create'),1)
        self.assertEqual(self.count('agent','start'),0)

    def test_broken_accepted_record_is_not_success_and_does_not_rebuild(self):
        self.assertEqual(self.response()[0],201)
        path=next((self.state/'attempts').glob('*.json'))
        record=json.loads(path.read_text())
        for field,value in (('session',None),('pane',None),('accepted_at',float('nan'))):
            path.write_text(json.dumps(dict(record,**{field:value})))
            self.assertEqual(self.response()[0],502)
            self.assertEqual(self.count('tab','create'),1)
            self.assertEqual(self.count('agent','start'),1)

    def test_failed_record_requires_evidence_of_safe_precreation_rejection(self):
        self.write_message=False
        self.assertEqual(self.response()[0],502)
        path=next((self.state/'attempts').glob('*.json'))
        record=json.loads(path.read_text())
        record.update(state='failed',failure_code='tab_create_failed',pane=None,tab=None)
        path.write_text(json.dumps(record))
        self.assertEqual(self.response()[0],502)
        self.assertEqual(self.count('tab','create'),1)
