"""回执 CLI：ready/accept 的参数与退出码；accept 成功后尽力写回台账，失败不回滚且可重跑。"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))

import tower_plugins.parking.park_receipt_cli as cli
import tower_plugins.parking.park_store as ps

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'


def meta():
    return {
        'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00', 'stage': 'check',
        'generation': GEN,
        'task': {'id': 7, 'hub': 'work', 'space': 'w3J', 'title': '货代规则修复', 'company': '乙方',
                 'cat': 'fix'},
        'origin': {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude', 'model': 'opus',
                   'effort': 'medium', 'role': '未配置', 'cwd': '/repo', 'transcript': '/tmp/r.jsonl',
                   'parent_session': 'sess-0'},
        'evidence': {'captured_at': '2026-11-13T09:59:00'},
    }


class ReceiptCliTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / 'parking'
        self.jobs = Path(self._tmp.name) / 'jobs'
        self._old = {k: os.environ.get(k) for k in ('TOWER_PARKING_ROOT', 'TOWER_PARKING_JOBS',
                                                    'TOWER_TASKS_FILE', 'TOWER_PIN_CMD')}
        os.environ['TOWER_PARKING_ROOT'] = str(self.root)
        os.environ['TOWER_PARKING_JOBS'] = str(self.jobs)
        self.tasks = Path(self._tmp.name) / 'tasks.json'
        self.tasks.write_text(json.dumps({'next_id': 10, 'id_schema_version': 2,
                                          'task_ids': {'work': 9}, 'tasks': [],
                                          'released': []}), encoding='utf-8')
        os.environ['TOWER_TASKS_FILE'] = str(self.tasks)
        os.environ['TOWER_PIN_CMD'] = ''  # 空串：tasks 子进程不再起后台 pin-refresh/真 sync
        ps.write(meta(), '## 目标\n草稿\n')
        self.doc = str(ps.record_dir(PARK_ID) / 'handover.md')
        from tests.park_self_fixture import submitted
        submitted(PARK_ID)
        caller = patch('tower_plugins.parking.park_auth.current', return_value={'pane': 'w3J:p0', 'session': 'sess-0'})
        caller.start()
        self.addCleanup(caller.stop)

    def tearDown(self):
        for k, v in self._old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code if isinstance(e.code, int) else 1
        return code, out.getvalue()

    def sha(self):
        import hashlib
        return hashlib.sha256(Path(self.doc).read_bytes()).hexdigest()

    def test_ready_requires_sha256_argument(self):
        code, out = self.run_cli('ready', '--park-id', PARK_ID, '--generation', GEN,
                                 '--doc', self.doc)
        self.assertEqual(code, 2)

    def test_ready_refuses_wrong_session(self):
        code, out = self.run_cli('ready', '--park-id', PARK_ID, '--generation', GEN,
                                 '--doc', self.doc, '--sha256', self.sha(), '--session', 'sess-x')
        self.assertEqual(code, 1)
        self.assertIn('上级', out)

    def test_ready_ok_with_real_parent(self):
        code, out = self.run_cli('ready', '--park-id', PARK_ID, '--generation', GEN,
                                 '--doc', self.doc, '--sha256', self.sha(), '--session', 'sess-0')
        self.assertEqual(code, 0, out)
        self.assertEqual(ps.read_job(PARK_ID)['confirmation']['by'], 'sess-0')

    def test_accept_refuses_when_ledger_has_no_claim(self):
        ps.write_job(PARK_ID, {'resume': {}, 'status': 'parked'})
        code, out = self.run_cli('accept', '--park-id', PARK_ID, '--generation', GEN,
                                 '--resume-generation', 'rgen-A', '--new-pane', 'w3J:p9',
                                 '--new-session', 'sess-new', '--task', '9',
                                 '--doc', self.doc, '--sha256', self.sha())
        self.assertEqual(code, 1)
        self.assertIn('恢复代次', out)

    def _live_task(self, task_id=9, pane='w3J:p9', session='sess-new'):
        data = json.loads(self.tasks.read_text(encoding='utf-8'))
        data['tasks'] = [{'id': task_id, 'title': '恢复出来的线', 'state': 'running',
                          'pane': pane, 'session': session, 'cwd': '/repo',
                          'model': 'opus', 'effort': 'medium'}]
        self.tasks.write_text(json.dumps(data), encoding='utf-8')

    def test_accept_ok_writes_ledger_once(self):
        self._ledger_resume('rgen-A')
        self._live_task()
        ps.write_job(PARK_ID, {'resume': {'generation': 'rgen-A'}, 'status': 'parked'})
        calls = []

        def fake_run(argv, **kw):
            calls.append(argv)
            class R:
                returncode = 0
                stdout = '{}'
                stderr = ''
            return R()
        with patch.object(cli.subprocess, 'run', side_effect=fake_run), \
                patch.object(cli, '_pane_exists', return_value=True), \
                patch.object(cli, '_pane_session', return_value='sess-new'), \
                patch.object(cli, '_task_of', return_value={'id': 9, 'pane': 'w3J:p9',
                                                            'state': 'running', 'session': 'sess-new'}):
            code, out = self.run_cli('accept', '--park-id', PARK_ID, '--generation', GEN,
                                     '--resume-generation', 'rgen-A', '--new-pane', 'w3J:p9',
                                     '--new-session', 'sess-new', '--task', '9',
                                     '--doc', self.doc, '--sha256', self.sha())
        self.assertEqual(code, 0, out)
        self.assertEqual(len(calls), 1)
        self.assertIn('park-resolved', calls[0])
        self.assertEqual(ps.read_job(PARK_ID)['restored']['pane'], 'w3J:p9')

    def _ledger_resume(self, generation):
        data = json.loads(self.tasks.read_text(encoding='utf-8'))
        data['released'] = [{'park_id': PARK_ID, 'task_id': 7, 'generation': GEN,
                             'space': 'w3J', 'hub': 'work', 'title': '货代规则修复',
                             'resume': {'generation': generation}}]
        self.tasks.write_text(json.dumps(data), encoding='utf-8')

    def test_accept_takes_binding_from_ledger_over_stale_job(self):
        """台账是权威绑定：作业文件里的旧代次不能覆盖它。"""
        ps.write_job(PARK_ID, {'resume': {'generation': 'rgen-old'}, 'status': 'parked'})
        self._ledger_resume('rgen-new')
        code, out = self.run_cli('accept', '--park-id', PARK_ID, '--generation', GEN,
                                 '--resume-generation', 'rgen-old', '--new-pane', 'w3J:p9',
                                 '--new-session', 'sess-new', '--task', '9',
                                 '--doc', self.doc, '--sha256', self.sha())
        self.assertEqual(code, 1)
        self.assertIn('恢复代次', out)
        self.assertFalse(ps.read_job(PARK_ID).get('restored'))

    def test_accept_ledger_failure_keeps_job_and_is_retryable(self):
        self._ledger_resume('rgen-A')
        self._live_task()
        ps.write_job(PARK_ID, {'resume': {'generation': 'rgen-A'}, 'status': 'parked'})

        def boom(argv, **kw):
            raise OSError('台账不可写')
        with patch.object(cli.subprocess, 'run', side_effect=boom), \
                patch.object(cli, '_pane_exists', return_value=True), \
                patch.object(cli, '_pane_session', return_value='sess-new'), \
                patch.object(cli, '_task_of', return_value={'id': 9, 'pane': 'w3J:p9',
                                                            'state': 'running', 'session': 'sess-new'}):
            code, out = self.run_cli('accept', '--park-id', PARK_ID, '--generation', GEN,
                                     '--resume-generation', 'rgen-A', '--new-pane', 'w3J:p9',
                                     '--new-session', 'sess-new', '--task', '9',
                                     '--doc', self.doc, '--sha256', self.sha())
        self.assertEqual(code, 1, out)  # 台账没写成就不算收尾
        self.assertIn('重试', out)
        self.assertFalse(ps.read_job(PARK_ID).get('restored'))


if __name__ == '__main__':
    unittest.main()
