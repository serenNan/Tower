from unittest.mock import patch
from tests.park_self_fixture import SelfFixture, ps, PARK_ID


class ReleaseRecoveryTest(SelfFixture):
    def test_explicit_continue_after_restart_can_retry_release_only(self):
        import tower_plugins.parking.park_service as park_service
        import tower_plugins.parking.park_chain as park_chain
        import tower_plugins.parking.park_confirmation as park_confirmation
        self.submit()
        with patch('tower_plugins.parking.park_auth.manager', return_value='sess-0'):
            digest = ps.read_job(PARK_ID)['doc']['body_sha256']
            self.assertEqual(park_confirmation.confirm(PARK_ID, self.meta['generation'], digest)['verdict'], 'ok')
        job = ps.read_job(PARK_ID)
        job.update(status='closing', stage='release', closed=True, prepared=True)
        ps.write_job(PARK_ID, job)
        ps.set_stage(PARK_ID, 'release')
        park_service.recover()
        self.assertEqual(ps.read_job(PARK_ID)['status'], 'interrupted')
        calls = []
        with patch.object(park_chain, '_panes', return_value=set()), patch.object(park_chain, '_recheck', return_value={'ok': True}), patch.object(park_chain, '_tasks', side_effect=lambda *a, **kw: calls.append(a)):
            self.assertEqual(park_chain.continue_park(PARK_ID)['status'], 'parked')
        self.assertEqual([a[0] for a in calls], ['park-release'])

    def test_recheck_refuses_live_unknown_and_waits_busy_status(self):
        import tower_plugins.parking.park_chain as park_chain
        transcript = self.tmp / 'rec.jsonl'
        import json
        transcript.write_text(json.dumps({'type': 'assistant', 'sessionId': 'sess-1', 'cwd': '/repo/wt',
            'message': {'role': 'assistant', 'content': [{'type': 'text', 'text': '已完成'}]}}) + '\n')
        self.meta['origin']['transcript'] = str(transcript)
        ps.write(self.meta, '正文')
        with patch('tower_app.features.sessions.session_live.pane_agent', return_value={}), patch.object(park_chain, '_panes', return_value={'w3J:p1'}):
            with self.assertRaises(park_chain.Refused):
                park_chain._recheck(PARK_ID)
        def wait(_pid, check):
            self.assertFalse(check())
            raise ValueError('等待超时')
        with patch('tower_app.features.sessions.session_live.pane_agent', return_value={'session': 'sess-1', 'runtime': 'claude', 'cwd': '/repo/wt', 'status': 'running'}), patch('tower_plugins.parking.park_wait.idle', side_effect=wait):
            with self.assertRaises(park_chain.Refused):
                park_chain._recheck(PARK_ID)

    def test_restart_pending_confirmation_and_resume_are_explicitly_retryable(self):
        import tower_plugins.parking.park_service as park_service
        for status, expected in (('confirming', 'failed'), ('resuming', 'resume_failed'), ('awaiting_ack', 'resume_failed')):
            ps.write_job(PARK_ID, {'stage': 'doc' if status == 'confirming' else 'parked', 'status': status})
            park_service.recover()
            self.assertEqual(ps.read_job(PARK_ID)['status'], expected)
