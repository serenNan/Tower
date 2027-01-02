"""固定外部动作测试；真实流程由 tasks 持锁调用。"""
import sys
import json
import os
import subprocess
import unittest
from tests.task_close_fixture import block_external_actions
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.hub.closeout.close_line_steps as steps


class StepTests(unittest.TestCase):
    def setUp(self):
        block_external_actions(self)

    def test_company_shared_state_and_no_record(self):
        task = dict(id=1, pane='p1', created='c', company='乙方', hub='work')
        other = dict(id=2, pane='p2', created='c', company='乙方', state='working')
        with self.assertRaises(ValueError):
            steps.company_plan(task, [task, other], '乙方 | 黄 | 等客户 |\n', dict(action='done'))
        self.assertEqual(steps.company_plan(task, [task], '', dict(action='done')), [])
        plan = steps.company_plan(task, [task, other], '',
                                  dict(action='wait', lamp='黄', text='客户已由工作总管接手'))
        self.assertEqual(plan, ['wait', '乙方', '黄', '客户已由工作总管接手'])

    def test_personal_never_touches_company_and_is_not_a_peer(self):
        personal = dict(id='K', pane='p1', created='c', company='通用', hub='personal')
        work = dict(id=2, pane='p2', created='c', company='通用', hub='work', state='running')
        self.assertEqual(steps.company_plan(personal, [personal, work], '通用 | 黄 | 等 |\n', dict(action='done')), [])
        self.assertEqual(steps.company_plan(personal, [personal], '', {}), [])
        biz = dict(id=3, pane='p3', created='c', company='乙方', hub='work')
        mine = dict(id='J', pane='p4', created='c', company='乙方', hub='personal', state='running')
        self.assertEqual(steps.company_plan(biz, [biz, mine], '乙方 | 黄 | 等 |\n', dict(action='done')),
                         ['done', '乙方'])

    def test_parked_peer_without_pane_still_counts(self):
        task = dict(id=1, pane='p1', created='c', company='乙方', hub='work')
        parked = dict(id=2, pane='', created='c', company='乙方', hub='work', state='parked')
        self.assertEqual(steps.live_peers(task, [task, parked]), [parked])
        self.assertEqual(steps.peer_key(parked), dict(id='2', hub='work'))
        self.assertEqual(steps.peer_key(task)['pane'], 'p1')
        # 退化分支 id 与 bound 同口径归一化：字母 id 统一大写
        self.assertEqual(steps.peer_key(dict(id='k', pane='', created='c', hub='work')),
                         dict(id='K', hub='work'))
        self.assertEqual(steps.peer_key(dict(id='2', pane='', created='c', hub='work')),
                         dict(id='2', hub='work'))
        with self.assertRaises(ValueError):
            steps.company_plan(task, [task, parked], '乙方 | 黄 | 等 |\n', dict(action='done'))

    def test_pane_close_and_confirmation_are_fixed_argv(self):
        with mock.patch.dict(os.environ, {'HERDR_PANE_ID':'parent'}):
            listed = lambda ps: subprocess.CompletedProcess([],0,json.dumps(dict(result=dict(panes=ps))),'')
            with mock.patch.object(steps.subprocess,'run',side_effect=[listed([dict(pane_id='wTEST:p2')]),
                    subprocess.CompletedProcess([],0,'',''),listed([])]) as run:
                steps.close_pane(dict(pane='wTEST:p2'))
            self.assertEqual(run.call_args_list[1].args[0][-3:],['pane','close','wTEST:p2'])

    def test_invalid_pane_responses_never_confirm_absence(self):
        for panes in ([dict(pane_id=42)], [dict(pane_id=' ')],
                      [dict(pane_id='wTEST:p2'), dict(pane_id='wTEST:p2')],
                      [dict(pane_id='nonsense')]):
            with self.subTest(panes=panes), mock.patch.dict(os.environ, {'HERDR_PANE_ID':'wTEST:p1'}), \
                 mock.patch.object(steps, 'command', return_value=json.dumps(dict(result=dict(panes=panes)))) as run:
                with self.assertRaises(ValueError):
                    steps.close_pane(dict(pane='wTEST:p2'))
                self.assertEqual(run.call_count, 1)

    def test_valid_absence_and_unreachable(self):
        with mock.patch.dict(os.environ, {'HERDR_PANE_ID':'wTEST:p1'}):
            with mock.patch.object(steps, 'command', return_value=json.dumps(dict(result=dict(panes=[])))) as run:
                steps.close_pane(dict(pane='wTEST:p2'))
                self.assertEqual(run.call_count, 2)
            with mock.patch.object(steps, 'command', side_effect=subprocess.TimeoutExpired('herdr', 30)) as run:
                with self.assertRaises(subprocess.TimeoutExpired):
                    steps.close_pane(dict(pane='wTEST:p2'))
                self.assertEqual(run.call_count, 1)

    def test_self_pane_blocks(self):
        with mock.patch.dict(os.environ,{'HERDR_PANE_ID':'p1'}),mock.patch.object(steps.subprocess,'run') as run:
            with self.assertRaises(ValueError):steps.close_pane(dict(pane='p1'))
            run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
