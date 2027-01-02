"""恢复编号线：释放记录 space 为空就用同一存档里的合法 space；非空保持原校验。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.parking.park_resume_chain as chain  # noqa: E402
import tower_plugins.parking.park_store as ps  # noqa: E402
from unittest import mock  # noqa: E402

PARK_ID = '11111111-2222-3333-4444-555555555555'
GEN = 'gen000000001'


class ResumeSpaceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        env = {'TOWER_PARKING_ROOT': str(self.tmp / 'parking'), 'TOWER_PARKING_JOBS': str(self.tmp / 'jobs'),
               'TOWER_TASKS_FILE': str(self.tmp / 'tasks.json'), 'TOWER_PIN_CMD': ''}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def archive(self, ledger_space, archive_space='w3J'):
        rel = {'park_id': PARK_ID, 'task_id': 7, 'generation': GEN, 'title': '货代规则修复',
               'hub': 'work', 'space': ledger_space}
        (self.tmp / 'tasks.json').write_text(json.dumps(
            {'next_id': 8, 'id_schema_version': 2, 'task_ids': {'work': 8}, 'tasks': [], 'released': [rel]}),
            encoding='utf-8')
        ps.write({'schema': 1, 'id': PARK_ID, 'created': '2026-11-13T10:00:00', 'stage': 'parked',
                  'generation': GEN,
                  'task': {'id': 7, 'hub': 'work', 'space': archive_space, 'title': '货代规则修复'},
                  'origin': {'pane': 'w3J:p1', 'session': 'sess-1', 'runtime': 'claude',
                             'model': 'opus', 'effort': 'medium', 'role': '未配置', 'cwd': str(self.tmp),
                             'transcript': '/tmp/r.jsonl', 'parent_session': 'sess-0'},
                  'evidence': {'captured_at': '2026-11-13T09:59:00'}}, '## 目标\n读文档\n')
        ps.write_job(PARK_ID, {'stage': 'parked', 'status': 'parked'})

    def test_empty_ledger_space_falls_back_to_archive_space(self):
        for blank in ('', '  ', None):
            with self.subTest(blank=blank):
                self.archive(blank)
                ctx = chain._context(PARK_ID, 'rgen-x')
                self.assertEqual(ctx['space'], 'w3J')

    def test_non_empty_ledger_space_keeps_original_check(self):
        self.archive('w9Z')
        self.assertEqual(chain._context(PARK_ID, 'rgen-x')['space'], 'w9Z', '非空且合法：用台账的')
        self.archive('bad space')
        with self.assertRaises(chain.Refused):
            chain._context(PARK_ID, 'rgen-x')

    def test_empty_both_or_archive_invalid_is_refused(self):
        for archive_space in ('x y', 'zzz'):
            with self.subTest(archive=archive_space):
                self.archive('', archive_space)
                with self.assertRaises(chain.Refused):
                    chain._context(PARK_ID, 'rgen-x')


if __name__ == '__main__':
    unittest.main()
