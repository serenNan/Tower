from unittest.mock import patch
from tests.park_self_fixture import SelfFixture, ps, PARK_ID


class WaitTest(SelfFixture):
    def test_idle_waits_and_deadline_is_not_extended(self):
        import tower_plugins.parking.park_wait as park_wait
        times = iter((100., 100., 102., 104., 106.))
        with patch('tower_plugins.parking.park_wait.time.time', side_effect=lambda: next(times)), patch('tower_plugins.parking.park_wait.time.sleep'):
            calls = []
            def check():
                calls.append(1)
                return len(calls) >= 2
            park_wait.idle(PARK_ID, check)
        self.assertEqual(len(calls), 2)
        deadline = ps.read_job(PARK_ID)['idle_deadline']
        with patch('tower_plugins.parking.park_wait.time.time', return_value=deadline + 1):
            with self.assertRaisesRegex(ValueError, '超时'):
                park_wait.idle(PARK_ID, lambda: False)
        self.assertEqual(ps.read_job(PARK_ID)['idle_deadline'], deadline)

    def test_real_pane_row_done_passes_idle_check_without_ready_field(self):
        import json
        import tower_plugins.parking.park_chain as park_chain
        import tower_app.features.sessions.session_live as park_live
        from tests.test_park_chain_steps import rec_rows
        transcript = self.tmp / 'real-shape.jsonl'
        transcript.write_text('\n'.join(json.dumps(r) for r in rec_rows()) + '\n')
        row = {'pane_id': 'w3J:p1', 'agent': 'claude', 'agent_status': 'done',
               'cwd': '/repo/wt', 'terminal_id': 't1',
               'agent_session': {'value': 'sess-1'}}
        self.live.stop()
        origin = dict(self.meta['origin'], transcript=str(transcript))
        with patch('tower_app.features.sessions.session_live._run', return_value={'panes': [row]}):
            self.assertEqual(park_live.pane_agent('w3J:p1')['status'], 'done')
            self.assertTrue(park_chain._idle_check(origin)())
            unfinished_turn = rec_rows() + [{'type': 'user', 'sessionId': 'sess-1',
                                             'message': {'role': 'user', 'content': '继续'}}]
            for rows in (rec_rows(busy=True), rec_rows(background=True), unfinished_turn):
                with self.subTest(rows=rows):
                    transcript.write_text('\n'.join(json.dumps(r) for r in rows) + '\n')
                    self.assertFalse(park_chain._idle_check(origin)())

    def test_continue_retry_starts_new_shared_idle_window(self):
        import tower_plugins.parking.park_chain as park_chain
        import tower_plugins.parking.park_wait as park_wait
        ps.write_job(PARK_ID, {'stage': 'close_verified', 'status': 'awaiting_close',
                               'idle_deadline': 1})
        deadlines = []
        def run(pid, _steps):
            for _ in range(2):
                park_wait.idle(pid, lambda: True)
                deadlines.append(ps.read_job(pid)['idle_deadline'])
            return {'status': 'awaiting_close'}
        with patch('tower_plugins.parking.park_chain.park_service.run', side_effect=run), \
                patch('tower_plugins.parking.park_wait.time.time', return_value=100):
            park_chain.continue_park(PARK_ID)
        with patch('tower_plugins.parking.park_chain.park_service.run', side_effect=run), \
                patch('tower_plugins.parking.park_wait.time.time', return_value=300):
            park_chain.continue_park(PARK_ID)
        self.assertEqual(deadlines, [220, 220, 420, 420])

    def test_waiting_expiry_preserves_doc_and_records_stage(self):
        import tower_plugins.parking.park_wait as park_wait
        ps.write_job(PARK_ID, {'stage': 'doc', 'status': 'awaiting_manager',
                               'waiting_for': 'child', 'submit_deadline': 10})
        with patch('time.time', return_value=11):
            park_wait.expire(PARK_ID)
        job = ps.read_job(PARK_ID)
        self.assertEqual(job['status'], 'failed')
        self.assertEqual(job['failed_at'], 'doc')
        self.assertTrue(ps.load(PARK_ID)[2].exists())

    def test_identity_error_is_immediate_and_not_waited(self):
        import tower_plugins.parking.park_wait as park_wait
        def check():
            raise ValueError('身份变了')
        with patch('tower_plugins.parking.park_wait.time.sleep') as sleep:
            with self.assertRaisesRegex(ValueError, '身份'):
                park_wait.idle(PARK_ID, check)
            sleep.assert_not_called()
