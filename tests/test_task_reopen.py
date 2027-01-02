"""tasks.py reopen：已关线正规重开，清掉旧 close_line 进度让协议能再走一遍。"""
import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_app import tasks
from tests.task_close_fixture import CloseFixture


class ReopenFixture(CloseFixture):
    """在关线夹具上再铺一条带完整旧 close_line 痕迹的 closed 线。"""

    def setUp(self):
        super().setUp()
        task = dict(self.task, state='closed', outcome='completed',
                    stage='关闭', closed_reason='pane gone',
                    stages=[{'stage': '接单', 'at': '2026-10-28T17:54'},
                            {'stage': '关闭', 'at': '2026-10-29T09:00'}],
                    finish_cleanup=['token-a'],
                    close_line=dict(protocol='tower.tasks.close-line/v1',
                                    identity={k: self.task[k] for k in ('id', 'pane', 'created')},
                                    manifest_digest='0' * 64, done=['公司', 'Markdown', 'tasks'],
                                    closed_receipt=True, finish_receipt=True))
        data = json.loads(self.ledger.read_text())
        data['tasks'] = [task]
        self.ledger.write_text(json.dumps(data))

    def reopen(self, *extra, pane='new:p2'):
        argv = ['reopen', 'K', '--pane', pane, '--session', 'sess-2',
                '--runtime', 'opencode', '--agent', 'reopen-line', *extra]
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = tasks.main(argv)
        return code, out.getvalue()

    def ledger_task(self):
        return json.loads(self.ledger.read_text())['tasks'][0]


class ReopenTests(ReopenFixture, unittest.TestCase):
    def test_closed_to_open_clears_stale_close_progress(self):
        code, out = self.reopen()
        self.assertEqual(code, 0, out)
        task = self.ledger_task()
        self.assertEqual(task['state'], 'open')
        self.assertEqual(task['pane'], 'new:p2')
        self.assertEqual(task['session'], 'sess-2')
        self.assertEqual(task['runtime'], 'opencode')
        self.assertEqual(task['agent'], 'reopen-line')
        for stale in ('close_line', 'outcome', 'closed_reason', 'finish_cleanup'):
            self.assertNotIn(stale, task, stale)
        self.assertEqual(task['reopened']['count'], 1)

    def test_stages_history_preserved_and_reopen_appended(self):
        before = self.ledger_task()['stages']
        self.assertEqual(self.reopen()[0], 0)
        task = self.ledger_task()
        self.assertEqual(task['stages'][:len(before)], before)
        self.assertEqual(task['stages'][-1]['stage'], '重开')
        # 「重开」只是流水事件：当前 stage 保持原样，步骤条和只读线推断不受影响。
        self.assertEqual(task['stage'], '关闭')

    def test_repeat_reopen_keeps_counter(self):
        self.assertEqual(self.reopen(pane='again:p3')[0], 0)
        self.assertEqual(self.reopen()[0], 0)
        self.assertEqual(self.ledger_task()['reopened']['count'], 2)

    def test_stage_advances_after_reopen(self):
        self.assertEqual(self.reopen()[0], 0)
        with mock.patch.dict(os.environ, self.env):
            code = tasks.main(['set', 'K', '--stage', '等批'])
        self.assertEqual(code, 0)
        self.assertEqual(self.ledger_task()['stage'], '等批')

    def test_non_closed_rejected(self):
        data = json.loads(self.ledger.read_text())
        data['tasks'][0]['state'] = 'running'
        self.ledger.write_text(json.dumps(data))
        code, out = self.reopen()
        self.assertEqual(code, 1, out)
        self.assertIn('closed', out)
        self.assertEqual(self.ledger_task()['state'], 'running')

    def test_missing_id_rejected(self):
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.env), \
             contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
            code = tasks.main(['reopen', 'Z', '--pane', 'new:p2'])
        self.assertEqual(code, 1, out.getvalue())

    def test_open_reopened_line_can_switch_pane_and_clear_leftover(self):
        self.assertEqual(self.reopen()[0], 0)
        task = self.ledger_task()
        task['close_line'] = {'protocol': 'tower.tasks.close-line/v1', 'manifest_digest': '1' * 64}
        data = json.loads(self.ledger.read_text())
        data['tasks'] = [task]
        self.ledger.write_text(json.dumps(data))
        code, out = self.reopen(pane='next:p4')
        self.assertEqual(code, 0, out)
        task = self.ledger_task()
        self.assertEqual(task['pane'], 'next:p4')
        self.assertNotIn('close_line', task)
        self.assertEqual(task['reopened']['count'], 2)

    def test_open_line_never_reopened_still_rejected(self):
        data = json.loads(self.ledger.read_text())
        data['tasks'][0]['state'] = 'open'
        self.ledger.write_text(json.dumps(data))
        code, out = self.reopen()
        self.assertEqual(code, 1, out)
        self.assertIn('closed', out)

    def test_closed_with_reopened_history_counts_once(self):
        self.assertEqual(self.reopen()[0], 0)
        data = json.loads(self.ledger.read_text())
        data['tasks'][0]['state'] = 'closed'
        self.ledger.write_text(json.dumps(data))
        self.assertEqual(self.reopen(pane='third:p5')[0], 0)
        self.assertEqual(self.ledger_task()['reopened']['count'], 2)

    def test_old_ledger_schema_rejected(self):
        data = json.loads(self.ledger.read_text())
        data.pop('id_schema_version')
        self.ledger.write_text(json.dumps(data))
        code, out = self.reopen()
        self.assertEqual(code, 1, out)
        self.assertIn('migrate-ids', out)
        self.assertEqual(self.ledger_task()['state'], 'closed')

    def test_pane_required(self):
        with self.assertRaises(SystemExit):
            with mock.patch.dict(os.environ, self.env), \
                 contextlib.redirect_stderr(io.StringIO()):
                tasks.main(['reopen', 'K'])

    def test_reopened_line_can_run_close_line_again(self):
        import close_line
        # 重开换到新 pane，旧关闭请求的 pane 身份不能再被拿来关新线。
        self.assertEqual(self.reopen(pane=self.task['pane'])[0], 0)
        with mock.patch.dict(os.environ, self.env), \
             mock.patch.object(close_line.git, 'verify', return_value='证据已核'), \
             mock.patch('tower_plugins.hub.closeout.close_line_steps.close_pane'):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = tasks.main(self.argv())
        self.assertEqual(code, 0, out.getvalue())
        self.assertTrue(json.loads(out.getvalue())['complete'])
        self.assertEqual(self.ledger_task()['state'], 'closed')
