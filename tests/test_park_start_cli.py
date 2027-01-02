"""E：总管批量停放（park_start.py + park_batch）——预览不算、--apply 才发起、总管只停自己分类的线。"""
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

_HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_HERE))

import tower_plugins.parking.park_batch as park_batch
import tower_plugins.parking.park_initiate as park_initiate

CLI = _HERE / 'skills' / 'central-hub' / 'scripts' / 'park_start.py'


def _task(tid, title='', pane='', hub='work', state='running'):
    return {'id': tid, 'title': title, 'pane': pane, 'hub': hub, 'state': state}


class Base(unittest.TestCase):
    def setUp(self):
        self.tasks = [
            _task(5, '#5 公司 · 甲', 'w3J:p5'),
            _task(19, '#19 公司 · 乙', 'w3J:p19'),
            _task(21, '#21 公司 · 丙', 'w3J:p21', hub='personal'),
            _task(7, '#7 已关', 'w3J:p7', state='closed'),
        ]
        self.peers = [{'session_id': 'sid-work', 'name': '工作总管', 'pane': 'w3J:p1', 'runtime': 'claude'},
                      {'session_id': 'sid-pers', 'name': '想法总管', 'pane': 'w3R:p1', 'runtime': 'claude'}]
        self.started = []
        patches = [
            mock.patch.object(park_batch, 'ledger_tasks', side_effect=lambda: self.tasks),
            mock.patch.object(park_batch.state, '_peers', side_effect=lambda: self.peers),
            mock.patch.object(park_batch.park_initiate, 'check', side_effect=self._check),
            mock.patch.object(park_batch.park_initiate, 'start', side_effect=self._start),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _check(self, pane_id):
        return 202, {'pane': pane_id}

    def _start(self, pane_id, hub, initiated_by=None, seen=False):
        self.started.append({'pane': pane_id, 'hub': hub, 'by': initiated_by})
        return 202, {'park_id': f'pk-{pane_id}', 'auto_confirmed': True}

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            with mock.patch.object(sys, 'argv', ['park_start.py'] + list(argv)):
                import importlib.util
                spec = importlib.util.spec_from_file_location('park_start_cli', CLI)
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                code = mod.main(list(argv))
        return code, out.getvalue(), err.getvalue()


class PreviewTest(Base):
    def test_preview_says_will_park_but_starts_nothing(self):
        code, out, _ = self.run_cli('5')
        self.assertEqual(self.started, [])
        self.assertIn('#5', out)
        self.assertIn('会停', out)
        self.assertEqual(code, 0)

    def test_preview_lists_reason_for_a_line_that_cannot_park(self):
        with mock.patch.object(park_batch.park_initiate, 'check', return_value=(409, {'reason': '还有在执行的后台任务'})):
            code, out, _ = self.run_cli('5')
        self.assertIn('不能停：还有在执行的后台任务', out)
        self.assertEqual(code, 1)

    def test_unknown_number_is_reported_not_silently_dropped(self):
        code, out, _ = self.run_cli('99')
        self.assertIn('#99', out)
        self.assertIn('台账里没有这条线', out)
        self.assertEqual(code, 1)

    def test_closed_task_is_not_a_candidate(self):
        code, out, _ = self.run_cli('7')
        self.assertIn('台账里没有这条线', out)
        self.assertEqual(code, 1)


class ApplyTest(Base):
    def test_apply_starts_each_line_through_the_same_path_as_the_button(self):
        code, out, _ = self.run_cli('5', '19', '--apply')
        self.assertEqual([s['pane'] for s in self.started], ['w3J:p5', 'w3J:p19'])
        self.assertTrue(all(s['by']['kind'] == 'user' for s in self.started))
        self.assertIn('已发起', out)
        self.assertEqual(code, 0)

    def test_apply_skips_the_bad_line_and_still_parks_the_good_one(self):
        real = self._check
        with mock.patch.object(park_batch.park_initiate, 'check',
                               side_effect=lambda p: (409, {'reason': '在跑'}) if p == 'w3J:p5' else real(p)):
            code, out, _ = self.run_cli('5', '19', '--apply')
        self.assertEqual([s['pane'] for s in self.started], ['w3J:p19'])
        self.assertIn('不能停：在跑', out)
        self.assertEqual(code, 1)


class UnknownBackgroundTest(Base):
    def test_waits_for_the_flag(self):
        with mock.patch.object(park_batch.park_initiate, 'check', return_value=(202, {'notice': '看不出'})):
            code, out, _ = self.run_cli('5', '--apply')
            self.assertEqual((code, self.started), (1, []))
            self.assertIn('--unknown-ok', out)
            code, _, _ = self.run_cli('5', '--apply', '--unknown-ok')
        self.assertEqual((code, len(self.started)), (0, 1))


class HubTest(Base):
    def test_missing_hub_is_skipped_with_a_hint(self):
        self.tasks = [_task(5, '#5 公司 · 甲', 'w3J:p5', hub='')]
        code, out, _ = self.run_cli('5')
        self.assertIn('缺归属，加 --hub', out)
        self.assertEqual(code, 1)

    def test_hub_flag_fills_in_the_missing_hub_on_apply(self):
        self.tasks = [_task(5, '#5 公司 · 甲', 'w3J:p5', hub='')]
        code, out, _ = self.run_cli('5', '--hub', 'work', '--apply')
        self.assertEqual([s['hub'] for s in self.started], ['work'])
        self.assertEqual(code, 0)

    def test_manager_as_passes_its_identity_as_the_initiator(self):
        self.run_cli('5', '--as', '工作总管', '--apply')
        self.assertEqual(self.started[0]['by']['session'], 'sid-work')
        self.assertEqual(self.started[0]['by']['kind'], 'manager')

    def test_manager_only_parks_lines_of_its_own_category(self):
        code, out, _ = self.run_cli('21', '--as', '工作总管', '--apply')
        self.assertEqual(self.started, [])
        self.assertIn('不归你管', out)
        self.assertEqual(code, 1)

    def test_unknown_as_name_fails_loudly(self):
        code, out, err = self.run_cli('5', '--as', '不存在总管', '--apply')
        self.assertEqual(self.started, [])
        self.assertIn('找不到会话', err)
        self.assertEqual(code, 2)

    def test_duplicate_manager_names_are_refused(self):
        self.peers = self.peers + [dict(self.peers[0])]
        code, out, err = self.run_cli('5', '--as', '工作总管')
        self.assertIn('有多个同名会话', err)
        self.assertEqual(code, 2)


class IdleTest(Base):
    def test_idle_picks_only_old_quiet_numbered_lines(self):
        now = time.time()
        panes = [
            {'pane_id': 'w3J:p5', 'label': '#5 甲', 'agent_status': 'idle', 'agent_session': {'kind': 'sid', 'value': 's5'}},
            {'pane_id': 'w3J:p6', 'label': '#6 乙', 'agent_status': 'idle', 'agent_session': {'kind': 'sid', 'value': 's6'}},
            {'pane_id': 'w3J:p8', 'label': '#8 丙', 'agent_status': 'working', 'agent_session': {'kind': 'sid', 'value': 's8'}},
            {'pane_id': 'w3J:p1', 'label': '工作总管', 'agent_status': 'idle', 'agent_session': {'kind': 'sid', 'value': 's1'}},
            {'pane_id': 'w3J:p0', 'label': '#5 本窗口', 'agent_status': 'idle', 'agent_session': {'kind': 'sid', 'value': 's0'}},
        ]
        self.tasks = [_task(5, '#5 甲', 'w3J:p5'), _task(6, '#6 乙', 'w3J:p6'),
                      _task(8, '#8 丙', 'w3J:p8'), _task(0, '#5 本窗口', 'w3J:p0')]
        ages = {'s5': 30, 's6': 2, 's8': 30, 's1': 30, 's0': 30}
        with mock.patch.object(park_batch, 'panes_all', return_value=panes), \
                mock.patch.object(park_batch, '_last_active',
                                  side_effect=lambda p: now - ages[p['agent_session']['value']] * 3600):
            rows, why, boss = park_batch.rows(hours=24, own_pane='w3J:p0')
        self.assertEqual(why, '')
        self.assertEqual([r['id'] for r in rows], ['5'])
        self.assertTrue(rows[0]['ok'])


if __name__ == '__main__':
    unittest.main()
