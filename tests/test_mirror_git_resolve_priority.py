"""H5：自己的非主树优先、所选树存在性、主树弱候选语义。"""
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.git_changes import mirror_git_changes_api as api

import tower_plugins.git_changes.mirror_git_resolve as res
from tests.test_mirror_git_resolve import INFO, MAIN, X, Y, PANE

Z = MAIN + '/.claude/worktrees/z'
REAL_ISDIR = res.os.path.isdir


class ResolveFixture(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(res, 'transcript_path', return_value='/t.jsonl'))
        self.ev = self.enterContext(mock.patch.object(res.mirror_git, 'evidence', return_value=(X, [], [])))
        self.picked = self.enterContext(mock.patch.object(res.mirror_git_pick, 'get', return_value=''))
        self.info = {**INFO, 'trees': INFO['trees'] + [{'path': Z, 'branch': 'feat/z', 'main': False}]}
        self.enterContext(mock.patch.object(res.mirror_git_worktree, 'listed', return_value=self.info))
        self.enterContext(mock.patch.object(res.os.path, 'isdir', return_value=True))
        self.scope = self.enterContext(mock.patch.object(res, 'task_scope', return_value={
            'status': 'recognized', 'path': Y, 'reason': '', 'candidates': [Y]}))



class OwnTreePriorityTest(ResolveFixture):
    def test_own_tree_beats_child_tree(self):
        out = res.resolve(PANE)
        self.assertEqual((out['selected'], out['source'], out['status']), (X, 'cwd', 'recognized'))
        self.scope.assert_not_called()

    def test_own_tree_beats_two_child_candidates(self):
        self.scope.return_value = {'status': 'ambiguous', 'path': None, 'reason': '', 'candidates': [Y, Z]}
        out = res.resolve(PANE)
        self.assertEqual((out['selected'], out['status'], out['candidates']), (X, 'recognized', []))
        self.scope.assert_not_called()

    def test_own_subdirectory_beats_pending_child_index(self):
        self.ev.return_value = (X + '/src', [], [])
        self.scope.return_value = {'status': 'unidentified', 'path': None, 'reason': 'indexing', 'candidates': [Y]}
        out = res.resolve(PANE)
        self.assertEqual((out['selected'], out['source'], out['reason']), (X, 'cwd', 'session'))
        self.scope.assert_not_called()

    def test_main_and_main_subdirectory_still_follow_child_tree(self):
        for cwd in (MAIN, MAIN + '/src'):
            with self.subTest(cwd=cwd):
                self.ev.return_value = (cwd, [], [])
                out = res.resolve(PANE)
                self.assertEqual((out['selected'], out['source'], out['reason']), (Y, 'scope', 'task'))

    def test_url_and_pick_still_override_own_tree(self):
        self.assertEqual(res.resolve(PANE, Y)['selected'], Y)
        self.picked.return_value = Y
        out = res.resolve(PANE)
        self.assertEqual((out['selected'], out['source']), (Y, 'pick'))

    def test_cwd_outside_listed_trees_does_not_consult_child_scope(self):
        self.ev.return_value = ('/outside', [], [])
        out = res.resolve(PANE)
        self.assertEqual((out['selected'], out['status']), ('/outside', 'unidentified'))
        self.scope.assert_not_called()


class SelectedDirectoryTest(ResolveFixture):
    def test_deleted_selection_from_url_pick_and_auto_is_path_missing(self):
        for source in ('url', 'pick', 'auto'):
            with self.subTest(source=source):
                self.ev.return_value = (MAIN, [(Y + '/a.py', 1)] if source == 'auto' else [], [])
                self.picked.return_value = Y if source == 'pick' else ''
                self.scope.return_value = ({'status': 'recognized', 'path': Y, 'reason': '', 'candidates': [Y]}
                                          if source == 'scope' else
                                          {'status': 'unidentified', 'path': None, 'reason': 'no-evidence', 'candidates': []})
                with mock.patch.object(res.os.path, 'isdir', side_effect=lambda p: p != Y):
                    block = res.block(PANE, Y if source == 'url' else None)
                self.assertEqual(block.get('error_code'), 'path_missing')
                self.assertIsNone(block['cwd'])
                self.assertEqual(len(block['worktree']['options']), 4)
                with mock.patch.object(api.snap, 'get') as snapshot:
                    body = json.loads(api._get('p', None, None, block=block, panes=[])[1])
                snapshot.assert_not_called()
                self.assertEqual(body['error_code'], 'path_missing')
                self.assertEqual(body['worktree'], block['worktree'])

    def test_deleted_scope_tree_no_longer_counts_as_task_tree(self):
        """任务归属指到的树目录没了：不再当归属（改前报 path_missing），回落主树；不为死树报错。"""
        self.ev.return_value = (MAIN, [], [])
        with mock.patch.object(res.os.path, 'isdir', side_effect=lambda p: p != Y):
            out = res.resolve(PANE)
        self.assertIsNone(out.get('error_code'))
        self.assertEqual((out['selected'], out['candidates']), (MAIN, []))

    def test_cwd_or_unidentified_fallback_disappears_after_initial_check(self):
        self.ev.return_value = (MAIN, [], [])
        for reason in ('no-evidence', 'error'):
            with self.subTest(reason=reason):
                self.scope.return_value = {'status': 'unidentified', 'path': None, 'reason': reason, 'candidates': []}
                with mock.patch.object(res.os.path, 'isdir', side_effect=[True, False]):
                    out = res.resolve(PANE)
                self.assertEqual(out.get('error_code'), 'path_missing')
                self.assertIsNone(out['cwd'])
                self.assertEqual(len(out['options']), 4)


class WeakEvidenceTest(ResolveFixture):
    def setUp(self):
        super().setUp()
        self.scope.return_value = {'status': 'unidentified', 'path': None, 'reason': 'no-evidence', 'candidates': []}

    def test_main_with_one_or_multiple_weak_candidates_is_recognized(self):
        for cwd in (MAIN, MAIN + '/src'):
            for candidates in ([Y], [Y, Z]):
                with self.subTest(cwd=cwd, candidates=candidates):
                    self.ev.return_value = (cwd, [], [(p + '/a.py', i) for i, p in enumerate(candidates)])
                    out = res.resolve(PANE)
                    self.assertEqual((out['selected'], out['status'], out['reason']), (MAIN, 'recognized', 'main'))
                    self.assertEqual(out['candidates'], candidates)

    def test_weak_candidates_are_retained_without_frontend_warning(self):
        from tests.test_mirror_ui_git_panel import run_js
        self.ev.return_value = (MAIN, [], [(Y + '/a.py', 1)])
        block = res.block(PANE)
        with mock.patch.object(res.os.path, 'isdir', side_effect=REAL_ISDIR):
            out = run_js('GV.data=listing({r:P,worktree:' + json.dumps(block['worktree']) + '});'
                         'out.label=tgWtAutoLabel(tgWtb());out.header=tgWtHtml();out.candidates=tgWtb().candidates;')
        self.assertEqual(out['label'], '自动')
        self.assertNotIn('未关联任务', out['header'])
        self.assertNotIn('is-todo', out['header'])
        self.assertEqual(out['candidates'], [Y])
