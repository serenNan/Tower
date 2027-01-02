from unittest.mock import patch
from tests.park_self_fixture import SelfFixture, ps, PARK_ID


class DeleteTest(SelfFixture):
    def test_terminal_only_and_keeps_external_data(self):
        import tower_plugins.parking.park_delete as park_delete
        transcript = self.tmp / 'original.jsonl'
        transcript.write_text('original')
        for status in ('draft', 'running', 'awaiting_manager', 'resuming'):
            ps.write_job(PARK_ID, {'status': status})
            with patch('tower_plugins.parking.park_delete._tasks') as task:
                self.assertEqual(park_delete.delete(PARK_ID)['verdict'], 'refuse')
                task.assert_not_called()
        ps.write_job(PARK_ID, {'status': 'restored', 'restored': {'pane': 'new'}})
        with patch('tower_plugins.parking.park_delete._tasks', return_value='') as task:
            self.assertEqual(park_delete.delete(PARK_ID)['verdict'], 'ok')
            self.assertEqual(task.call_args.args[0], 'park-forget')
        self.assertFalse(ps.record_dir(PARK_ID).exists())
        self.assertFalse(ps.job_path(PARK_ID).exists())
        self.assertFalse(self.body.exists())
        self.assertEqual(transcript.read_text(), 'original')

    def test_failed_prepared_not_deletable(self):
        import tower_plugins.parking.park_delete as park_delete
        ps.write_job(PARK_ID, {'status': 'failed', 'prepared': True})
        with patch('tower_plugins.parking.park_delete._tasks') as task:
            self.assertEqual(park_delete.delete(PARK_ID)['verdict'], 'refuse')
            task.assert_not_called()

    def test_partial_failure_has_intent_retry_and_resume_rejected(self):
        import tower_plugins.parking.park_delete as park_delete
        import tower_plugins.parking.park_resume_chain as park_resume_chain
        ps.write_job(PARK_ID, {'status': 'parked'})
        with patch('tower_plugins.parking.park_delete._tasks', return_value=''), patch.object(ps, 'remove', side_effect=OSError('disk')):
            self.assertEqual(park_delete.delete(PARK_ID)['verdict'], 'refuse')
        self.assertTrue(ps.read_job(PARK_ID)['deleting'])
        with self.assertRaises(Exception):
            park_resume_chain.resume_park(PARK_ID)
        with patch('tower_plugins.parking.park_delete._tasks', return_value=''):
            self.assertEqual(park_delete.delete(PARK_ID)['verdict'], 'ok')

    def test_paths_and_symlink_refused(self):
        import tower_plugins.parking.park_delete as park_delete
        self.assertEqual(park_delete.delete('../escape')['verdict'], 'refuse')
        ps.write_job(PARK_ID, {'status': 'parked'})
        outside = self.tmp / 'outside'
        outside.write_text('keep')
        self.body.unlink()
        self.body.symlink_to(outside)
        with patch('tower_plugins.parking.park_delete._tasks') as task:
            self.assertEqual(park_delete.delete(PARK_ID)['verdict'], 'refuse')
            task.assert_not_called()
        self.assertEqual(outside.read_text(), 'keep')
