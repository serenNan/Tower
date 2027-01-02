"""总管发起的停放要真能收尾：会话交完自动确认，然后由发起人的窗口在后台关窗放号。"""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tower_plugins.parking.park_auto as park_auto
import tower_plugins.parking.park_initiate as park_initiate
import tower_plugins.parking.park_store as ps

from tests.park_self_fixture import SelfFixture, PARK_ID


class AutoConfirmTest(SelfFixture):
    def manager(self, session='sess-0', name='工作总管', pane='w3J:p0'):
        self.meta['initiated_by'] = {'kind': 'manager', 'session': session, 'name': name, 'pane': pane}
        ps.write(self.meta, '交接正文尚未提交')

    def finish(self, calls):
        """后台 continue 真跑：只替掉外部世界（herdr、台账子进程），阶段机本身照跑。"""
        import tower_plugins.parking.park_chain as park_chain
        with patch.dict(os.environ, {'HERDR_PANE_ID': 'w3J:p0'}), \
             patch.object(park_chain, '_panes', return_value=set()), \
             patch.object(park_chain, '_recheck', return_value={'ok': True}), \
             patch.object(park_chain, '_close_children', return_value=[]), \
             patch.object(park_chain, '_tasks', side_effect=lambda *a, **k: calls.append(a[0]) or '{}'):
            return park_chain.continue_park(PARK_ID)

    def test_manager_initiated_park_confirms_itself_then_closes_and_frees_the_number(self):
        self.manager()
        got = self.submit()
        self.assertTrue(got.get('auto_confirmed'), got)
        job = ps.read_job(PARK_ID)
        self.assertEqual((job['confirmation']['by'], job['confirmation']['kind']), ('sess-0', 'manager'))
        calls = []
        self.assertEqual(self.finish(calls)['status'], 'parked')
        self.assertEqual(calls, ['park-prepare', 'park-release'])
        self.assertTrue(ps.read_job(PARK_ID)['released'])

    def test_initiator_that_is_not_the_superior_does_not_confirm(self):
        self.manager(session='sess-9', name='想法总管')
        got = self.submit()
        self.assertNotIn('auto_confirmed', got)
        self.assertNotIn('confirmation', ps.read_job(PARK_ID))
        self.assertEqual(ps.read_job(PARK_ID)['status'], 'awaiting_manager')

    def test_user_initiated_park_still_waits_for_a_human(self):
        got = self.submit()
        self.assertNotIn('auto_confirmed', got)
        self.assertNotIn('confirmation', ps.read_job(PARK_ID))
        self.assertEqual(ps.read_job(PARK_ID)['waiting_for'], 'manager')

    def test_manager_initiated_without_a_superior_is_confirmed_as_user(self):
        self.meta['origin']['parent_session'] = ''
        self.meta['approval_kind'] = 'user'
        self.manager()
        got = self.submit()
        self.assertTrue(got.get('auto_confirmed'), got)
        job = ps.read_job(PARK_ID)
        self.assertEqual((job['confirmation']['by'], job['confirmation']['kind']), ('user', 'user'))

    def test_auto_confirmed_job_carries_the_continue_command(self):
        self.manager()
        got = self.submit()
        self.assertIn('park_receipt_cli.py continue', got.get('continue_command') or '')


class SpawnTest(SelfFixture):
    """后台收尾：只在发起人自己的窗口起，起不来如实报错。"""

    def setUp(self):
        super().setUp()
        self.meta['initiated_by'] = {'kind': 'manager', 'session': 'sess-0', 'name': '工作总管'}
        ps.write(self.meta, '交接正文尚未提交')
        self.live = patch('tower_app.features.sessions.session_live.pane_agent',
                          side_effect=lambda pane: {'session': 'sess-0' if pane == 'w3J:p0' else 'sess-5'})
        self.live.start()
        self.addCleanup(self.live.stop)

    def test_spawn_runs_continue_in_the_starters_own_window(self):
        with patch.dict(os.environ, {'HERDR_PANE_ID': 'w3J:p0'}), \
                patch.object(park_auto, '_popen') as popen:
            ok, why = park_auto.spawn(PARK_ID)
        self.assertTrue(ok, why)
        argv = popen.call_args[0][0]
        self.assertIn('continue', argv)
        self.assertIn('--wait', argv)
        self.assertEqual(popen.call_args[0][1]['HERDR_PANE_ID'], 'w3J:p0')

    def test_spawn_refuses_in_someone_elses_window(self):
        with patch.dict(os.environ, {'HERDR_PANE_ID': 'w3J:p5'}), \
                patch.object(park_auto, '_popen') as popen:
            ok, why = park_auto.spawn(PARK_ID)
        self.assertFalse(ok)
        self.assertIn('不是发起停放的会话', why)
        popen.assert_not_called()

    def test_spawn_says_so_when_it_cannot_start_the_worker(self):
        with patch.dict(os.environ, {'HERDR_PANE_ID': 'w3J:p0'}), \
                patch.object(park_auto, '_popen', side_effect=OSError('no fork')):
            ok, why = park_auto.spawn(PARK_ID)
        self.assertFalse(ok)
        self.assertIn('需手工跑 continue', why)

    def test_wait_returns_true_once_the_receipt_lands(self):
        ps.write_job(PARK_ID, {'status': 'awaiting_child', 'confirmation': {'by': 'sess-0'}})
        self.assertTrue(park_auto.wait(PARK_ID, timeout=0.01, step=0.005))

    def test_wait_gives_up_when_the_job_already_ended(self):
        ps.write_job(PARK_ID, {'status': 'parked'})
        self.assertFalse(park_auto.wait(PARK_ID, timeout=0.01, step=0.005))


class ManagerFlowTest(SelfFixture):
    """总管批量发起：不在别处另走一套，start 里就带发起人和后台收尾。"""

    def test_start_records_the_manager_and_spawns_the_waiter(self):
        record = {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude', 'cwd': '/repo/wt',
                  'parent_session': 'sess-0', 'parent_pane': 'w3J:p0', 'approval_kind': 'manager',
                  'transcript': '/tmp/rec.jsonl', 'task': {'id': 7, 'hub': 'work'}}
        with patch.object(park_initiate, 'check', return_value=(202, {'record': record, 'task': record['task'], 'pane': {}})), \
                patch.object(park_initiate.park_service, 'run', return_value={'status': 'awaiting_child'}), \
                patch.object(park_initiate.park_service, 'create'), \
                patch.object(park_auto, 'spawn', return_value=(True, '')) as spawn:
            code, got = park_initiate.start('w3J:p1', 'work',
                                            initiated_by={'kind': 'manager', 'session': 'sess-0', 'name': '工作总管'})
        self.assertEqual(code, 202)
        self.assertTrue(got.get('waiting_continue'))
        spawn.assert_called_once_with(got['park_id'])

    def test_web_button_park_does_not_spawn_anything(self):
        record = {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude', 'cwd': '/repo/wt',
                  'parent_session': 'sess-0', 'parent_pane': 'w3J:p0', 'approval_kind': 'manager',
                  'transcript': '/tmp/rec.jsonl', 'task': {'id': 7, 'hub': 'work'}}
        with patch.object(park_initiate, 'check', return_value=(202, {'record': record, 'task': record['task'], 'pane': {}})), \
                patch.object(park_initiate.park_service, 'run', return_value={'status': 'awaiting_child'}), \
                patch.object(park_initiate.park_service, 'create'), \
                patch.object(park_auto, 'spawn', return_value=(True, '')) as spawn:
            code, got = park_initiate.start('w3J:p1', 'work')
        self.assertEqual(code, 202)
        self.assertNotIn('waiting_continue', got)
        spawn.assert_not_called()


if __name__ == '__main__':
    unittest.main()
