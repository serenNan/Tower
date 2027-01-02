"""人工关闭链路必须真串起来 park → close → confirm，缺一步都不算停稳；演练零副作用。"""
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import tower_plugins.parking.park_handover as ph
import tower_plugins.parking.park_proof as pp
import tower_plugins.parking.park_record as rec
from park_proof_fixture import AWAITING, SNAP, Base, asst, done, launch
from park_handover_fixture import RECORD, task, turn
from tower_app import tasks
from tower_plugins.hub.ledger import tasks_park

class ParkCloseChainTest(unittest.TestCase):
    """第 3 条反例：人工关闭链路必须真串起来 park → close → confirm，缺一步都不算停稳。"""

    def setUp(self):
        self.pc = self.load()

    def load(self):
        path = Path(__file__).resolve().parents[1] / 'tower_plugins/parking/park_close.py'
        spec = importlib.util.spec_from_file_location('park_close_t', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    ANCHOR = {'pane': 'w3J:p1', 'cwd': '/repo/wt', 'runtime': 'claude', 'session': 's', 'terminal': 'term_1'}

    def live(self):
        """真 herdr 只给实况五要素：台账那行是稀疏的，身份必须从这里来。"""
        return mock.patch.object(self.pc.pp, 'live_anchor', return_value=(dict(self.ANCHOR), 'idle', ''))

    def test_chain_order_and_failure_stops_before_close(self):
        calls = []

        def run(cmd, **kw):
            calls.append(list(cmd))
            out = json.dumps({'parked': {'generation': 'g1'}}) if 'park' in cmd[2:3] else '{}'
            return subprocess.CompletedProcess(cmd, 0, out, '')
        with mock.patch.object(self.pc.subprocess, 'run', side_effect=run), \
                self.live(), \
                mock.patch.object(self.pc.pp, 'proof_file', return_value=('/tmp/p.json', {'collected': '', 'missing': []})), \
                mock.patch.object(self.pc.pp, 'collect', return_value={'collected': '', 'missing': []}), \
                mock.patch.object(self.pc, 'task_of', return_value={'id': 'A', 'pane': 'w3J:p1'}), \
                mock.patch.object(self.pc.os, 'unlink'):
            ok, why = self.pc.park_and_close('A', '用户', '拍方案', next_step='', herdr='/mock/herdr', apply=True)
        self.assertTrue(ok, why)
        steps = [[x for x in c if x in ('park', 'close', 'park-confirm') or x == 'pane'] for c in calls]
        self.assertEqual([s for s in steps if s], [['park'], ['pane', 'close'], ['park-confirm']])
        park_args = next(c for c in calls if c[2:3] == ['park'])
        for flag in ('--session', '--cwd', '--runtime'):  # 权威身份要随 park 写进台账，不能只留在 proof 里
            self.assertIn(flag, park_args)

    def tasks_file(self, tmp):
        """真实台账形状：只有 id/pane/space，session 空串，没有 cwd/terminal。"""
        path = Path(tmp) / 'tasks.json'
        path.write_text(json.dumps({'tasks': [{'id': 'A', 'state': 'running', 'pane': 'w3J:p1',
                                               'space': 'w3J', 'session': ''}]}), encoding='utf-8')
        return path

    def test_reused_number_picks_the_live_line(self):
        """编号会复用：同号的旧线已关，必须取在用的那条，否则会去关别人的窗口。"""
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'tasks.json'
        rows = [{'id': 'A', 'state': 'closed', 'space': 'w3J', 'pane': 'w3J:p1', 'updated': '2026-12-20T10:00'},
                {'id': 'A', 'state': 'running', 'space': 'w3J', 'pane': 'w3J:p2', 'updated': '2026-12-01T10:00'}]
        for tasks_rows in (rows, rows[::-1]):
            path.write_text(json.dumps({'tasks': tasks_rows}), encoding='utf-8')
            self.assertEqual(self.pc.task_of('A', str(path))['pane'], 'w3J:p2')
        self.assertIsNone(self.pc.task_of('B', str(path)))
        self.assertIsNone(self.pc.task_of('不是编号', str(path)))

    def test_dry_run_touches_nothing(self):
        """默认只演练：台账文件一个字节都不许变，也不许采证据、不许关窗口。"""
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        tf = self.tasks_file(tmp)
        before = (tf.read_bytes(), tf.stat().st_mtime_ns)
        with mock.patch.object(self.pc.subprocess, 'run') as run, \
                mock.patch.object(self.pc.pp, 'proof_file') as pf:
            ok, why = self.pc.park_and_close('A', '用户', '拍方案', herdr='/mock/herdr',
                                             apply=False, tasks_file=str(tf))
        self.assertTrue(ok, why)
        self.assertIn('演练', why)
        self.assertFalse(run.called, '演练不许跑任何外部命令（含 tasks.py park、pane close）')
        self.assertFalse(pf.called, '演练不许采证据落临时文件')
        self.assertEqual((tf.read_bytes(), tf.stat().st_mtime_ns), before, '演练不许改台账')

    def test_park_failure_never_closes_the_pane(self):
        calls = []

        def run(cmd, **kw):
            calls.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 1, '', '台账没写进去')
        with mock.patch.object(self.pc.subprocess, 'run', side_effect=run), \
                self.live(), \
                mock.patch.object(self.pc.pp, 'proof_file', return_value=('/tmp/p.json', {'collected': '', 'missing': []})), \
                mock.patch.object(self.pc.pp, 'collect', return_value={'collected': '', 'missing': []}), \
                mock.patch.object(self.pc, 'task_of', return_value={'id': 'A', 'pane': 'w3J:p1'}), \
                mock.patch.object(self.pc.os, 'unlink'):
            ok, why = self.pc.park_and_close('A', '用户', '拍方案', next_step='', herdr='/mock/herdr', apply=True)
        self.assertFalse(ok)

    def test_live_identity_unavailable_means_refusal(self):
        """herdr 取不到身份就不许写台账、不许关窗：否则留个无法核对的停放记录。"""
        calls = []
        with mock.patch.object(self.pc.subprocess, 'run', side_effect=lambda cmd, **kw: (
                calls.append(list(cmd)) or subprocess.CompletedProcess(cmd, 0, '{}', ''))), \
                mock.patch.object(self.pc.pp, 'live_anchor', return_value=({}, '', 'herdr 不可用')), \
                mock.patch.object(self.pc.pp, 'proof_file') as pf, \
                mock.patch.object(self.pc, 'task_of', return_value={'id': 'A', 'pane': 'w3J:p1'}):
            ok, why = self.pc.park_and_close('A', '用户', '拍方案', herdr='/mock/herdr', apply=True)
        self.assertFalse(ok)
        self.assertIn('身份', why)
        self.assertEqual(calls, [], '取不到身份时不许写台账、不许关窗')
        self.assertFalse(pf.called, '取不到身份时不许采证据')


if __name__ == '__main__':
    unittest.main()
