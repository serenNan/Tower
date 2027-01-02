"""Git 解析边界：子目录、主树、目录删除、无转录与刷新校验。"""
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.git_changes import mirror_git_changes_api as api

import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_ui_git_panel as panel
from tests.test_mirror_git_resolve import INFO, MAIN, X, Y, PANE


REAL_ISDIR = res.os.path.isdir


class ResolveEdgesTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(res, 'transcript_path', return_value='/t.jsonl'))
        self.ev = self.enterContext(mock.patch.object(res.mirror_git, 'evidence', return_value=(MAIN, [], [])))
        self.enterContext(mock.patch.object(res.mirror_git_pick, 'get', return_value=''))
        self.listed = self.enterContext(mock.patch.object(res.mirror_git_worktree, 'listed', return_value=INFO))
        self.enterContext(mock.patch.object(res.os.path, 'isdir', return_value=True))
        self.scope = self.enterContext(mock.patch.object(res, 'task_scope', return_value={
            'status': 'unidentified', 'path': None, 'reason': 'no-evidence', 'candidates': []}))

    def test_p2_subdirectory_normalizes_to_owning_tree(self):
        for root in (MAIN, X):
            self.ev.return_value = (root + '/src', [], [])
            out = res.resolve(PANE)
            self.assertEqual(out['selected'], root)
            self.assertEqual(out['source'], 'cwd')
            self.assertTrue(out['branch'])

    def test_p3_idle_main_is_recognized(self):
        out = res.resolve(PANE)
        self.assertEqual((out['status'], out['reason']), ('recognized', 'main'))

    def test_p5_weak_candidates_keep_main_recognized(self):
        self.ev.return_value = (MAIN, [], [(X + '/a.py', 1)])
        out = res.resolve(PANE)
        self.assertEqual((out['selected'], out['status'], out['candidates']), (MAIN, 'recognized', [X]))

    def test_p6_missing_cwd_keeps_options_and_skips_snapshot(self):
        with mock.patch.object(res.os.path, 'isdir', return_value=False):
            block = res.block(PANE)
        self.assertEqual(block.get('error_code'), 'path_missing')
        self.assertIsNone(block['cwd'])
        self.assertEqual(len(block['worktree']['options']), 3)
        with mock.patch.object(api.snap, 'get') as get:
            body = json.loads(api._get('p', None, None, block=block, panes=[])[1])
        get.assert_not_called()
        self.assertEqual(body['error_code'], 'path_missing')
        self.assertEqual(body['worktree'], block['worktree'])

    def test_p6_missing_nested_tree_recovers_from_existing_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            deleted = str(Path(tmp) / 'gone' / 'sub')
            self.ev.return_value = (deleted, [], [])
            self.listed.side_effect = lambda cwd, **kw: INFO if cwd == tmp else {'repo': '', 'trees': []}
            # 恢复真实 isdir（setUp 里的 mock 只用于虚构的 /repo 测试夹具）。
            with mock.patch.object(res.os.path, 'isdir', side_effect=REAL_ISDIR):
                out = res.resolve(PANE)
        self.assertEqual(out.get('error_code'), 'path_missing')
        self.assertEqual(len(out['options']), 3)

    def test_p6_missing_cwd_can_manually_select_surviving_tree(self):
        with mock.patch.object(res.os.path, 'isdir', side_effect=lambda p: p == Y):
            out = res.resolve(PANE, Y)
        self.assertEqual((out['cwd'], out['source']), (Y, 'url'))

    def test_p6_fallback_preserves_worktree_block(self):
        block = {'cwd': None, 'error_code': 'path_missing', 'worktree': {'options': INFO['trees']}}
        with mock.patch.dict(api._PREVIOUS, clear=True):
            body = json.loads(api._fallback('p', '', time.perf_counter(), 'timeout', block)[1])
        self.assertEqual(body.get('worktree'), block['worktree'])
        self.assertEqual(body['error_code'], 'path_missing')

    def test_p9_save_retries_fresh_list_on_miss(self):
        self.listed.side_effect = lambda cwd, fresh=False: INFO if fresh else {'repo': MAIN, 'trees': INFO['trees'][:1]}
        with mock.patch.object(res.mirror_git_pick, 'set') as store:
            self.assertTrue(res.save(PANE, Y))
        self.listed.assert_any_call(MAIN, fresh=True)
        store.assert_called_once_with('sid-1', Y)

    def test_p11_no_transcript_has_explicit_error(self):
        self.ev.return_value = (None, [], [])
        block = res.block(PANE)
        self.assertEqual(block.get('error_code'), 'no_transcript')
        body = json.loads(api._get('p', None, None, block=block, panes=[])[1])
        self.assertEqual(body['error_code'], 'no_transcript')
        self.assertIn('会话还没有转录，暂时看不到工作目录', panel.PANEL_JS)

    def test_p6_save_surviving_tree_when_cwd_deleted(self):
        self.listed.side_effect = lambda cwd, **kw: INFO if cwd == '/' else {'repo': '', 'trees': []}
        with mock.patch.object(res.os.path, 'isdir', side_effect=lambda p: p in ('/', Y)), \
                mock.patch.object(res.mirror_git_pick, 'set') as store:
            self.assertTrue(res.save(PANE, Y))
        store.assert_called_once_with('sid-1', Y)

    def test_p9_fresh_invalid_choice_never_writes(self):
        with mock.patch.object(res.mirror_git_pick, 'set') as store:
            self.assertFalse(res.save(PANE, '/another/repo'))
        store.assert_not_called()
        self.listed.assert_any_call(MAIN, fresh=True)


class PanelErrorsTest(unittest.TestCase):
    def test_p6_deleted_directory_keeps_switcher_visible(self):
        from tests.test_mirror_ui_git_panel import run_js
        out = run_js('''
GV.data=listing({r:P,state:"error",error_code:"path_missing",worktree:{selected:"",source:"none",status:"unidentified",options:[{path:"/repo",branch:"main",main:true,label:"repo"}]}});
out.rail=tgRailHtml();
''')
        self.assertIn('目录可能已删除', out['rail'])
        self.assertIn('data-tgwt', out['rail'])

    def test_p11_no_transcript_renders_in_rail(self):
        from tests.test_mirror_ui_git_panel import run_js
        out = run_js('GV.data=listing({r:P,state:"error",error_code:"no_transcript"});out.rail=tgRailHtml();')
        self.assertIn('会话还没有转录，暂时看不到工作目录', out['rail'])

    def test_p3_main_recognized_label_is_auto_without_warning(self):
        from tests.test_mirror_ui_git_panel import run_js
        out = run_js('''
GV.data=listing({r:P,worktree:{selected:"/repo",status:"recognized",reason:"main",source:"cwd",main:true,options:[{path:"/repo",branch:"main",main:true,label:"repo"}]}});
out.label=tgWtAutoLabel(tgWtb());out.header=tgWtHtml();
''')
        self.assertEqual(out['label'], '自动')
        self.assertNotIn('未关联任务', out['header'])
        self.assertNotIn('is-todo', out['header'])
