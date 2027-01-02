from unittest.mock import patch
from tests.park_self_fixture import SelfFixture, ps, PARK_ID


class NumberlessTest(SelfFixture):
    def numberless(self):
        self.meta['task'].update(id=None, numberless=True)
        ps.write(self.meta, '有效正文')

    def test_numberless_store_prepare_release(self):
        import tower_plugins.parking.park_chain as park_chain
        self.numberless()
        from tests.park_self_fixture import submitted
        from tower_plugins.parking.park_confirmation import confirm
        submitted(PARK_ID)
        with patch('tower_plugins.parking.park_auth.manager', return_value='sess-0'):
            confirm(PARK_ID, self.meta['generation'], ps.read_job(PARK_ID)['doc']['body_sha256'])
        with patch.object(park_chain, '_panes', return_value=set()), patch.object(park_chain, '_tasks') as tasks, patch.object(park_chain, '_recheck', return_value={'ok': True}):
            self.assertTrue(park_chain.prepare_step({})(PARK_ID)['not_applicable'])
            self.assertTrue(park_chain.release_step({})(PARK_ID)['not_applicable'])
            tasks.assert_not_called()

    def test_numberless_resume_claim_and_assign_do_not_use_tasks(self):
        import tower_plugins.parking.park_resume_chain as resume
        self.numberless()
        ps.write_job(PARK_ID, {'status': 'parked', 'stage': 'parked'})
        self.meta['origin']['cwd'] = str(self.tmp)
        ps.write(self.meta, '有效正文')
        with patch.object(resume, '_tasks') as tasks:
            ctx = resume._claim(resume._context(PARK_ID, 'rgen-x'))
            ctx['pane'] = 'w3J:p9'
            assigned = resume._assign(ctx)
            self.assertIsNone(assigned['task_id'])
            tasks.assert_not_called()
        self.assertEqual(ps.read_job(PARK_ID)['resume']['generation'], 'rgen-x')
