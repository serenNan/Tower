"""自动停放：台账用临时文件，herdr 和 tasks.py 调用全 mock，不碰真实窗口。"""
import contextlib, importlib.util, io, json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'
sys.path.insert(0, str(SCRIPTS))
_spec = importlib.util.spec_from_file_location('auto_park', Path(__file__).resolve().parents[1] / 'tower_plugins/parking/auto_park.py')
auto_park = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(auto_park)

NOW = 1_800_000_000
HOUR = 3600


class AutoParkTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.tasks = self.d / 'tasks.json'
        self.enterContext(mock.patch.dict(os.environ, {
            'TOWER_TASKS_FILE': str(self.tasks), 'HERDR_BIN_PATH': '/mock/herdr', 'HERDR_PANE_ID': 'w1:self'}))
        self.enterContext(mock.patch.object(auto_park.time, 'time', return_value=NOW))

    def log(self, name, hours_ago):
        path = self.d / name
        path.write_text('{}\n')
        os.utime(path, (NOW - hours_ago * HOUR,) * 2)
        return str(path)

    def pane(self, pane_id='w1:p1', hours_ago=72, **over):
        return dict(pane_id=pane_id, tab_id='w1:t1', agent='pi', agent_status='idle', focused=False, label='#A 等客户',
                    agent_session={'kind': 'path', 'value': self.log(pane_id.replace(':', '_') + '.jsonl', hours_ago)}) | over

    def task(self, tid='A', pane='w1:p1', **over):
        return dict(id=tid, title='等客户', state='running', pane=pane) | over

    def find(self, panes, tasks):
        self.tasks.write_text(json.dumps({'tasks': tasks}), encoding='utf-8')
        return auto_park.candidates(panes, auto_park.load_tasks(), 'w1:self', 48)

    def test_quiet_idle_line_is_candidate(self):
        got = self.find([self.pane(), self.pane('w1:p2', label='', agent_status='working')], [self.task()])
        self.assertEqual([(c['task']['id'], c['pane']['pane_id'], c['hours'], c['others']) for c in got], [('A', 'w1:p1', 72, 1)])

    def test_recent_busy_focused_self_and_unlabeled_are_kept(self):
        for change in (dict(hours_ago=47), dict(agent_status='working'), dict(agent_status='blocked'), dict(focused=True),
                       dict(pane_id='w1:self'), dict(label='电脑体检台'), dict(agent_session=None),
                       dict(agent_session={'kind': 'path', 'value': str(self.d / 'missing.jsonl')})):
            with self.subTest(change=change):
                pane = self.pane(**change)
                self.assertEqual(self.find([pane], [self.task(pane=pane['pane_id'])]), [])

    def test_closed_parked_and_untracked_panes_are_kept(self):
        for task in (self.task(state='closed'), self.task(state='parked'), self.task(pane='w1:p9')):
            with self.subTest(task=task):
                self.assertEqual(self.find([self.pane()], [task]), [])

    def run_main(self, argv, effects):
        """effects 只覆盖 herdr/台账那几条命令；采证据（git/记录）不在本测试的范围内。"""
        self.tasks.write_text(json.dumps({'tasks': [self.task()]}), encoding='utf-8')
        out, calls = io.StringIO(), []
        queue = list(effects)

        def run(cmd, **kw):
            calls.append(list(cmd))
            return queue.pop(0) if queue else subprocess.CompletedProcess(cmd, 0, '', '')
        with mock.patch.object(auto_park, 'pp') as pp, \
                mock.patch.object(auto_park.subprocess, 'run', side_effect=run), \
                mock.patch.object(auto_park.os, 'unlink'), contextlib.redirect_stdout(out):
            pp.proof_file.return_value = ('/tmp/p.json', {})
            pp.ph.git_snapshot.return_value = {}
            code = auto_park.main(argv)
        return code, out.getvalue(), calls

    def listed(self):
        return subprocess.CompletedProcess([], 0, json.dumps({'result': {'panes': [self.pane()]}}), '')

    def test_default_only_reports(self):
        code, out, calls = self.run_main([], [self.listed()])
        self.assertEqual((code, len(calls)), (0, 1))
        self.assertIn('#A 等客户', out)
        self.assertIn('只报不停', out)

    def test_apply_parks_closes_then_confirms_the_close(self):
        """关窗后必须回填确认：不回填的话台账里 close 为空，恢复时一律判 A。"""
        def answer(cmd, **kw):
            out = json.dumps({'parked': {'generation': 'g1'}}) if 'park' in cmd[2:3] else ''
            return subprocess.CompletedProcess(cmd, 0, out, '')
        self.tasks.write_text(json.dumps({'tasks': [self.task()]}), encoding='utf-8')
        out, calls = io.StringIO(), []

        def run(cmd, **kw):
            calls.append(list(cmd))
            return self.listed() if cmd[1:3] == ['pane', 'list'] else answer(cmd)

        with mock.patch.object(auto_park, 'pp') as pp, \
                mock.patch.object(auto_park.subprocess, 'run', side_effect=run), \
                mock.patch.object(auto_park.os, 'unlink'), contextlib.redirect_stdout(out):
            pp.proof_file.return_value = ('/tmp/p.json', {})
            pp.ph.git_snapshot.return_value = {}
            code = auto_park.main(['--apply'])
        self.assertEqual(code, 0)
        self.assertEqual(calls[1][2:4], ['park', 'A'])
        self.assertIn('--proof-file', calls[1])
        self.assertEqual(calls[2], ['/mock/herdr', 'pane', 'close', 'w1:p1'])
        self.assertEqual(calls[3][2:4], ['park-confirm', 'A'])
        self.assertIn('--closed', calls[3])
        self.assertIn('已停放并关窗', out.getvalue())

    def test_park_failure_keeps_pane_open(self):
        bad = subprocess.CompletedProcess([], 1, '', '取不到会话 id')
        code, out, calls = self.run_main(['--apply'], [self.listed(), bad])
        self.assertEqual((code, len(calls)), (1, 2))
        self.assertIn('取不到会话 id', out)

    def test_herdr_failure_reports_and_does_nothing(self):
        code, out, calls = self.run_main(['--apply'], [subprocess.CompletedProcess([], 1, '', 'boom')])
        self.assertEqual((code, len(calls)), (2, 1))


if __name__ == '__main__':
    unittest.main()
