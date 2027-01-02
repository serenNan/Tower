"""改动接口里的 own 块：合并后留存、共用主树拆分、手选不拆、已合并文件能点开。"""
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.git_changes import mirror_git_changes_api as api

import tower_plugins.git_changes.mirror_git_merged as merged
import tower_plugins.git_changes.mirror_git_mine as mine
from tower_plugins.share import sandbox_proxy
from tests.followkit import Transcript, commit, git
from tests.test_mirror_git_follow import FollowFixture


class OwnApiTest(FollowFixture):
    def setUp(self):
        super().setUp()
        merged.forget()
        mine.forget()
        other = Transcript(os.path.join(self.dir, 'other.jsonl'), self.repo)
        other.said(self.now, '我也在主树')
        self.paths['p2'] = other.path
        self.live = [self.pane(), self.pane('p2')]
        self.enterContext(mock.patch.object(api, '_panes', side_effect=lambda: self.live))
        self.enterContext(mock.patch.object(api, 'transcript_path', side_effect=lambda p: self.paths.get(p.get('id'))))

    def body(self, wt=None):
        code, text, _, _ = api._get('p1', None, None, wt)
        self.assertEqual(code, 200)
        return json.loads(text)

    def leftovers(self):
        Path(self.repo, 'theirs.py').write_text('t\n')
        os.utime(Path(self.repo, 'theirs.py'), (self.now - 4000, self.now - 4000))

    def merge_x(self):
        at = self.now - 3000
        self.t.said(at, '开工')
        self.t.enter(self.x, 'worktree-x', self.base, self.repo)
        self.t.bash(at + 60, "git commit -qm '加 b'", took=4)
        commit(self.x, {'b.py': '1\n'}, '加 b', at + 62)
        git(self.repo, 'merge', '-q', '--ff-only', 'worktree-x')
        self.t.leave()
        self.t.said(at + 100, '合完')
        git(self.repo, 'worktree', 'remove', '--force', self.x)

    def test_never_changed_anything(self):
        self.t.said(self.now, '聊聊')
        self.leftovers()
        self.assertEqual(self.body()['own'], {'split': True, 'mine': [], 'merged': None})

    def test_after_merge(self):
        self.leftovers()
        self.merge_x()
        got = self.body()
        self.assertEqual((got['worktree']['last'], got['branch']), ('worktree-x', 'main'))
        self.assertEqual((got['own']['merged']['branch'], [f['path'] for f in got['own']['merged']['files']], got['own']['mine']),
                         ('worktree-x', ['b.py'], []))
        self.assertNotIn('shas', got['own']['merged'])
        code, text, _, _ = api._get('p1', 'merged', ('b.py', None))
        self.assertEqual((code, json.loads(text)['add']), (200, 1))
        self.assertEqual(api._get('p1', 'merged', ('theirs.py', None))[0], 404)

    def test_session_whose_own_tree_was_removed_under_it(self):
        git(self.repo, 'worktree', 'remove', '--force', self.x)
        git(self.repo, 'branch', '-D', 'worktree-x')
        self.x = os.path.join(self.repo, '.claude', 'worktrees', 'x')      # 真实布局：树在仓库里，删掉后靠上级目录找回仓库
        git(self.repo, 'worktree', 'add', '-q', '-b', 'worktree-x', self.x)
        self.t.cwd = self.x
        self.merge_x()
        got = self.body()
        self.assertEqual((got['state'], got['own']['merged']['branch']), ('ok', 'worktree-x'))

    def test_alone_in_main_is_listed_as_before(self):
        self.t.said(self.now, '聊聊')
        self.leftovers()
        self.live = [self.pane()]
        self.assertFalse(self.body()['own']['split'])

    def test_hand_picked_main_is_listed_as_before(self):
        self.t.said(self.now, '聊聊')
        self.leftovers()
        self.assertIsNone(self.body(self.repo)['own'])

    def test_clean_main_without_history_is_untouched(self):
        self.t.said(self.now, '聊聊')
        self.assertFalse(self.body()['own']['split'])

    def test_agents_without_call_times_are_not_judged(self):
        self.t.said(self.now, '聊聊')
        self.leftovers()
        self.live[0]['agent'] = 'agy'
        self.assertIsNone(self.body()['own'])

    def test_guest_link_can_open_merged_files_like_other_groups(self):
        self.assertTrue(sandbox_proxy.GET_SUBS.match('gitchanges/merged/b.py'))
        self.assertIsNone(sandbox_proxy.GET_SUBS.match('gitchanges/whatever/b.py'))


if __name__ == '__main__':
    unittest.main()
