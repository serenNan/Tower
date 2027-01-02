"""已核直接执行者最新 cwd 可证明任务归属（包含 pi 首行 cwd）。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.git_changes.mirror_git_task_scope as scope
from tests.test_mirror_git_resolve import INFO, MAIN, X, Y, PANE


class ChildCwdTest(unittest.TestCase):
    def run_scope(self, cwds, events=()):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        rows = [('self', 'sid-1', str(Path(tmp) / 'self.jsonl'))]
        Path(rows[0][2]).write_text(json.dumps({'cwd': Y}))  # 自己的 cwd 仍由自动层判断
        for i, cwd in enumerate(cwds):
            parent = Path(tmp) / ('--pi--' if i == 0 else 'claude')
            parent.mkdir(exist_ok=True)
            path = parent / ('child%d.jsonl' % i)
            path.write_text(json.dumps({'type': 'session', 'cwd': MAIN}) + '\n' +
                            json.dumps({'type': 'turn_context', 'payload': {'cwd': cwd}}))
            rows.append(('child%d' % i, 'c%d' % i, str(path)))
        with mock.patch.object(scope, 'peers', return_value=rows), \
                mock.patch.object(scope.index, 'cached', return_value=list(events)):
            return scope.task_scope({**PANE, 'id': 'self'}, INFO, [])

    def test_p1_child_latest_cwd_in_nested_worktree(self):
        out = self.run_scope([X + '/src'])
        self.assertEqual((out['status'], out['path']), ('recognized', X))

    def test_p1_distinct_children_remain_ambiguous(self):
        out = self.run_scope([X, Y])
        self.assertEqual((out['status'], out['path']), ('ambiguous', None))
        self.assertCountEqual(out['candidates'], [X, Y])

    def test_p1_self_main_and_other_repo_are_not_candidates(self):
        self.assertEqual(self.run_scope([MAIN, '/other'])['candidates'], [])

    def test_p1_literal_creation_is_supplementary_and_can_conflict(self):
        out = self.run_scope([X], [{'repo': MAIN, 'worktree': Y}])
        self.assertEqual(out['status'], 'ambiguous')

    def test_p1_pi_head_cwd_survives_large_tail(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        parent = Path(tmp) / '--pi--'
        parent.mkdir()
        path = parent / 'child.jsonl'
        path.write_text(json.dumps({'type': 'session', 'cwd': X}) + '\n' +
                        (json.dumps({'type': 'message', 'padding': 'x' * 1024}) + '\n') * 520)
        with mock.patch.object(scope, 'peers', return_value=[('child', 'pi-sid', str(path))]), \
                mock.patch.object(scope.index, 'cached', return_value=[]):
            out = scope.task_scope(PANE, INFO, [])
        self.assertEqual(out['path'], X)
