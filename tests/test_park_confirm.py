"""park-confirm 不能只信参数：代次、锚点、herdr 实况都要核。"""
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
from tests.test_tasks import TasksTestCase

class ParkConfirmTests(TasksTestCase):
    """第 4 条反例：confirm 不能只信参数——代次、锚点、herdr 实况都要核。"""

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = tasks.main(list(argv))
        return code, out.getvalue()

    def setUp(self):
        super().setUp()
        self.d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = turn(self.d / 's-t.jsonl', AWAITING)
        self.workspaces = ['w3J', 'w3K']
        self.panes = [{'pane_id': 'w3J:p1', 'workspace_id': 'w3J', 'terminal_id': 'term_1', 'agent': 'claude',
                       'cwd': '/repo/wt', 'agent_session': {'value': 'sess-0001-abcd'},
                       'agent_status': 'idle'}]

    def herdr(self, panes=None):
        """假 herdr：pane list 必须带 --workspace，且只覆盖该工作区（真 herdr 就是这样）。"""
        panes = self.panes if panes is None else panes

        def run(args, **kw):
            if args[1:3] == ['workspace', 'list']:
                return subprocess.CompletedProcess(args, 0, json.dumps(
                    {'result': {'workspaces': [{'workspace_id': w} for w in self.workspaces]}}), '')
            if args[1:3] != ['pane', 'list']:
                return subprocess.CompletedProcess(args, 0, '{}', '')
            if panes is False:  # herdr 故障：非 0 退出
                return subprocess.CompletedProcess(args, 1, '', 'boom')
            ws = args[args.index('--workspace') + 1] if '--workspace' in args else None
            if ws not in self.workspaces:
                return subprocess.CompletedProcess(args, 1, json.dumps(
                    {'error': {'code': 'workspace_not_found'}}), '')
            rows = [p for p in panes if p.get('workspace_id') == ws]
            return subprocess.CompletedProcess(args, 0, json.dumps({'result': {'panes': rows}}), '')
        return mock.patch.object(subprocess, 'run', side_effect=run)

    def closed_panes(self):
        """关掉 w3J:p1 之后的实况：同工作区别的窗口还在（空列表不能当已关闭）。"""
        return [dict(self.panes[0], pane_id='w3J:p2', terminal_id='term_2')]

    def add(self):
        return json.loads(self.run_cli('add', '--title', '等拍', '--space', 'w3J', '--pane', 'w3J:p1',
                                       '--hub', 'personal')[1])['id']

    def park(self):
        tid = self.add()
        proof = {'collected': '', 'missing': [], 'at': '2026-11-12T04:00:00',
                 'anchor': {'pane': 'w3J:p1', 'cwd': '/repo/wt', 'runtime': 'claude',
                            'session': 'sess-0001-abcd', 'terminal': 'term_1'},
                 'transcript': None, 'git': SNAP, 'pending': 0, 'async': False, 'approval': False}
        pf = self.d / 'proof.json'
        pf.write_text(json.dumps(proof), encoding='utf-8')
        with self.herdr():
            code, out = self.run_cli('park', str(tid), '--waiting-on', '用户', '--waiting-for', '拍方案',
                                     '--proof-file', str(pf))
        self.assertEqual(code, 0, out)
        return tid, self.task(tid)['parked']['generation']

    def task(self, tid):
        with open(self.tasks_file) as f:
            return next(t for t in json.load(f)['tasks'] if t['id'] == tid)

    def confirm(self, tid, gen, *extra, panes=None):
        with self.herdr(panes):
            return self.run_cli('park-confirm', str(tid), '--generation', gen, *extra)

    def test_park_writes_proof_and_generation(self):
        tid, gen = self.park()
        p = self.task(tid)['parked']
        self.assertTrue(gen)
        self.assertEqual(p['proof']['anchor']['pane'], 'w3J:p1')
        self.assertRegex(p['at_precise'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d$')

    def test_closed_confirms_only_when_pane_is_gone(self):
        tid, gen = self.park()
        self.assertEqual(self.confirm(tid, gen, '--closed', panes=self.closed_panes())[0], 0)
        self.assertEqual(self.task(tid)['parked']['close'], 'closed')

    def test_pane_still_listed_is_refused(self):
        tid, gen = self.park()
        code, out = self.confirm(tid, gen, '--closed')
        self.assertEqual(code, 1)
        self.assertIn('仍在', out)
        self.assertNotEqual(self.task(tid)['parked'].get('close'), 'closed')

    def test_herdr_failure_is_not_closed(self):
        tid, gen = self.park()
        code, out = self.confirm(tid, gen, '--closed', panes=False)
        self.assertEqual(code, 1)
        self.assertIn('herdr', out)
        self.assertNotEqual(self.task(tid)['parked'].get('close'), 'closed')

    def test_empty_pane_list_is_not_evidence_of_closing(self):
        """工作区在、列表空：查不到就当已关闭会把别的 space 误判，一律拒绝。"""
        tid, gen = self.park()
        code, out = self.confirm(tid, gen, '--closed', panes=[])
        self.assertEqual(code, 1)
        self.assertIn('列表', out)
        self.assertNotEqual(self.task(tid)['parked'].get('close'), 'closed')

    def test_stale_generation_is_refused(self):
        tid, gen = self.park()
        code, out = self.confirm(tid, 'gen-old', '--closed', panes=self.closed_panes())
        self.assertEqual(code, 1)
        self.assertIn('代次', out)
        self.assertNotEqual(self.task(tid)['parked'].get('close'), 'closed')

    def test_identity_mismatch_in_proof_is_refused(self):
        tid, gen = self.park()
        with open(self.tasks_file) as f:
            data = json.load(f)
        t = next(t for t in data['tasks'] if t['id'] == tid)
        t['parked']['proof']['anchor']['session'] = 'sess-other'
        with open(self.tasks_file, 'w') as f:
            json.dump(data, f)
        code, out = self.confirm(tid, gen, '--closed', panes=self.closed_panes())
        self.assertEqual(code, 1)
        self.assertIn('身份', out)

    def test_close_failed_records_reason_and_keeps_session(self):
        tid, gen = self.park()
        self.assertEqual(self.confirm(tid, gen, '--close-failed', '超时')[0], 0)
        p = self.task(tid)['parked']
        self.assertEqual((p['close'], p['close_error']), ('failed', '超时'))
        self.assertEqual(p['session'], 'sess-0001-abcd')

    def test_park_refuses_when_the_pane_changed_after_reading_identity(self):
        """锁外读到的是 w3J:p1 的身份；锁内发现台账的 pane 已经换了 → 不能拿旧身份写停放记录。"""
        tid = self.add()
        pf = self.d / 'proof.json'
        pf.write_text(json.dumps({'anchor': {'pane': 'w3J:p1'}}), encoding='utf-8')
        real = tasks_park.load_proof

        def swap(_=None):  # 读完身份、进锁之前，别处把这线的 pane 换了
            with open(self.tasks_file) as f:
                data = json.load(f)
            next(t for t in data['tasks'] if t['id'] == tid)['pane'] = 'w3J:p9'
            with open(self.tasks_file, 'w') as f:
                json.dump(data, f)
            return real(pf)
        with self.herdr(), mock.patch.object(tasks_park, 'load_proof', side_effect=swap):
            code, out = self.run_cli('park', str(tid), '--waiting-on', '用户', '--waiting-for', '拍方案',
                                     '--proof-file', str(pf))
        self.assertEqual(code, 1, out)
        self.assertIn('窗口', out)
        self.assertNotEqual(self.task(tid)['state'], 'parked')

    def test_park_refuses_when_live_identity_is_unavailable(self):
        """herdr 查不到这个 pane 的身份 → 停放记录缺锚点，必须拒绝而不是写一份没法核的身份。"""
        tid = self.add()
        pf = self.d / 'proof.json'
        pf.write_text(json.dumps({'anchor': {'pane': 'w3J:p1', 'terminal': 't1'}}), encoding='utf-8')
        with self.herdr(panes=[]):
            code, out = self.run_cli('park', str(tid), '--waiting-on', '用户', '--waiting-for', '拍方案',
                                     '--proof-file', str(pf))
        self.assertEqual(code, 1, out)
        self.assertIn('身份', out)

    def test_real_ledger_shape_ends_in_b(self):
        """真实台账形状：行里只有 id/pane/space，session 空串，没有 cwd/terminal；身份全靠 live。"""
        status = self.d / 'status'
        status.mkdir()
        (status / 'sess-0001-abcd.json').write_text(json.dumps({'transcript': str(self.log)}), encoding='utf-8')
        os.environ['TOWER_BOARD_STATUS_DIR'] = str(status)
        self.addCleanup(os.environ.pop, 'TOWER_BOARD_STATUS_DIR', None)
        tid = self.add()
        parked = {'old_pane': 'w3J:p1'}  # 唯一能拿到的线索：要停的那条线的窗口
        with self.herdr():
            anchor, _, why = pp.live_anchor('w3J:p1')
            self.assertEqual(why, '')
            proof = pp.collect(parked, snap=SNAP)
        self.assertEqual(proof['missing'], [], proof['collected'])
        self.assertEqual(proof['anchor']['session'], 'sess-0001-abcd')
        pf = self.d / 'proof.json'
        pf.write_text(json.dumps(proof), encoding='utf-8')
        live = dict(parked, **anchor)  # park_close 就是这么把 live 身份一路带下去的
        with self.herdr():
            code, out = self.run_cli('park', str(tid), '--waiting-on', '用户', '--waiting-for', '拍方案',
                                     '--proof-file', str(pf), '--session', live['session'],
                                     '--cwd', live['cwd'], '--runtime', live['runtime'])
            self.assertEqual(code, 0, out)
            gen = self.task(tid)['parked']['generation']
            self.assertEqual(self.confirm(tid, gen, '--closed', panes=self.closed_panes())[0], 0)
        task = self.task(tid)
        self.assertEqual(task['parked']['close'], 'closed')
        with mock.patch.object(ph, 'cached_snapshot', return_value=SNAP):
            v = ph.verdict(task, {}, ph.record_for(task['parked']), SNAP)
        self.assertEqual(v['verdict'], 'B', v['reason'])

    def test_ledger_conflict_with_live_identity_is_still_rejected(self):
        """台账里非空的身份跟 live 对不上（中途换了会话）→ 取不到可信身份，一律拒。"""
        tid = self.add()
        self.run_cli('set', str(tid), '--session', 'sess-other')
        with self.herdr():
            anchor, _, why = pp.live_anchor('w3J:p1')
            self.assertEqual(anchor['session'], 'sess-0001-abcd')
            self.assertIn('不符', pp.live_identity({'old_pane': 'w3J:p1', 'session': 'sess-other'})[2])
        self.assertEqual(why, '')

    def test_new_park_gets_a_new_generation(self):
        tid, gen = self.park()
        self.confirm(tid, gen, '--close-failed', 'x')
        self.run_cli('unpark', str(tid), '--pane', 'w3J:p5')
        self.panes = [dict(self.panes[0], pane_id='w3J:p5')]
        with self.herdr():
            code, _ = self.run_cli('park', str(tid), '--waiting-on', '用户', '--waiting-for', '再拍')
        self.assertEqual(code, 0)
        self.assertNotEqual(self.task(tid)['parked']['generation'], gen)


if __name__ == '__main__':
    unittest.main()
