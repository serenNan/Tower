"""主树会话看哪棵树：命令实际在哪跑、上次进入且还在的树；别人的家、只看一眼、手选都不受影响。"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.git_changes import mirror_git

import tower_plugins.git_changes.mirror_git_resolve as res
import tower_plugins.git_changes.mirror_git_trail as trail
import tower_plugins.git_changes.mirror_git_worktree as worktree
from tests.followkit import Transcript, commit, git

NOSCOPE = {'status': 'unidentified', 'path': None, 'reason': 'no-evidence', 'candidates': []}


class FollowFixture(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(self.enterContext(tempfile.TemporaryDirectory()))
        self.repo = os.path.join(self.dir, 'repo')
        os.mkdir(self.repo)
        git(self.repo, 'init', '-q', '-b', 'main')
        self.now = time.time()
        self.base = commit(self.repo, {'a.py': 'a\n'}, 'init', self.now - 90000)
        self.x = self.tree('x')
        self.t = Transcript(os.path.join(self.dir, 'me.jsonl'), self.repo)
        self.paths = {'p1': self.t.path}
        self.enterContext(mock.patch.object(res, 'transcript_path', side_effect=lambda p: self.paths.get(p.get('id'))))
        self.enterContext(mock.patch.object(res, 'task_scope', side_effect=lambda *a: dict(NOSCOPE)))
        self.picked = self.enterContext(mock.patch.object(res.mirror_git_pick, 'get', return_value=''))
        worktree._LISTED.clear()
        trail.forget()

    def tree(self, name):
        path = os.path.join(self.dir, name)
        git(self.repo, 'worktree', 'add', '-q', '-b', 'worktree-' + name, path)
        return path

    def pane(self, pid='p1'):
        return {'id': pid, 'sid': 'sid-' + pid, 'agent': 'claude'}

    def look(self, **kw):
        return res.resolve(self.pane(), kw.get('wt'), kw.get('panes') or [self.pane()])


class CommandTreeTest(FollowFixture):
    def run_in(self, tree, n, form='cd {} && ls'):
        for i in range(n):
            self.t.bash(self.now - 600 + i * 5, form.format(tree))

    def test_three_commands_in_a_tree_move_the_panel(self):
        self.run_in(self.x, 3)
        out = self.look()
        self.assertEqual((out['selected'], out['source'], out['status'], out['reason']), (self.x, 'auto', 'recognized', 'cmd'))

    def test_git_dash_c_and_quoted_paths_count(self):
        self.run_in(self.x, 2, 'git -C {} status')
        self.run_in(self.x, 1, 'cd "{}/" && pytest')
        self.assertEqual(self.look()['selected'], self.x)

    def test_a_peek_does_not_move_it(self):
        self.run_in(self.x, 2)
        out = self.look()
        self.assertEqual((out['selected'], out['reason']), (self.repo, 'main'))

    def test_commands_in_main_do_not_pull_it_back(self):
        """部署台的样子：树里和主树交替跑，仍算在树里干活。"""
        self.run_in(self.x, 3)
        self.run_in(self.repo, 5)
        self.assertEqual(self.look()['selected'], self.x)

    def test_newest_tree_wins(self):
        y = self.tree('y')
        self.run_in(self.x, 6)
        self.run_in(y, 3)
        self.assertEqual(self.look()['selected'], y)

    def test_another_live_sessions_home_is_not_mine(self):
        other = Transcript(os.path.join(self.dir, 'other.jsonl'), self.x)
        other.bash(self.now, 'ls')
        self.paths['p2'] = other.path
        self.run_in(self.x, 5)
        self.assertEqual(self.look(panes=[self.pane(), self.pane('p2')])['selected'], self.repo)

    def test_text_that_only_mentions_a_tree_is_ignored(self):
        for i in range(4):
            self.t.bash(self.now, f'echo "先 cd {self.x} 再说"; cat {self.x}/a.py')
        self.assertEqual(self.look()['selected'], self.repo)

    def test_hand_pick_still_wins(self):
        self.run_in(self.x, 5)
        self.picked.return_value = self.repo
        self.assertEqual((self.look()['selected'], self.look()['source']), (self.repo, 'pick'))

    def test_later_edit_in_main_beats_older_commands(self):
        self.run_in(self.x, 3)
        self.t.tool(self.now, 'Edit', {'file_path': self.repo + '/a.py'})
        self.assertEqual((self.look()['selected'], self.look()['reason']), (self.repo, 'main-write'))

    def test_writing_a_report_under_local_is_not_working_in_main(self):
        self.run_in(self.x, 3)
        self.t.tool(self.now, 'Write', {'file_path': self.repo + '/.local/handoff/r.md'})
        self.assertEqual(self.look()['selected'], self.x)


class LastTreeTest(FollowFixture):
    def visit(self, tree, at, branch=None):
        self.t.said(at, '开工')
        self.t.enter(tree, branch or 'worktree-' + os.path.basename(tree), self.base, self.repo)
        self.t.bash(at + 10, 'ls')
        self.t.leave()
        self.t.said(at + 20, '出来了')

    def test_left_but_not_merged_tree_stays(self):
        self.visit(self.x, self.now - 3600)
        commit(self.x, {'b.py': 'b\n'}, 'wip', self.now - 3000)
        out = self.look()
        self.assertEqual((out['selected'], out['source'], out['reason']), (self.x, 'auto', 'last'))

    def test_deleted_tree_goes_back_to_main_and_is_remembered(self):
        self.visit(self.x, self.now - 3600)
        git(self.repo, 'worktree', 'remove', '--force', self.x)
        out = self.look()
        self.assertEqual((out['selected'], out['last']), (self.repo, 'worktree-x'))

    def test_tree_left_long_ago_is_not_shown(self):
        self.visit(self.x, self.now - 5 * 86400)
        self.t.said(self.now, '几天后在主树聊别的')
        self.assertEqual(self.look()['selected'], self.repo)

    def test_tree_reused_by_another_branch_is_not_mine(self):
        self.visit(self.x, self.now - 3600, branch='worktree-old-name')
        self.assertEqual(self.look()['selected'], self.repo)

    def test_never_entered_a_tree(self):
        self.t.bash(self.now, 'ls')
        out = self.look()
        self.assertEqual((out['selected'], out['last']), (self.repo, ''))


class TrailTest(FollowFixture):
    def test_only_new_bytes_are_read_again(self):
        self.t.enter(self.x, 'worktree-x', self.base, self.repo)
        for i in range(50):
            self.t.bash(self.now, 'echo ' + 'z' * 2000)
        self.assertEqual([r['branch'] for r in trail.runs(self.t.path)], ['worktree-x'])
        read = []
        real = trail._blocks
        with mock.patch.object(trail, '_blocks', side_effect=lambda fh, pos: (read.append(pos), real(fh, pos))[1]):
            trail.runs(self.t.path)
            self.assertEqual(read, [])
            self.t.leave()
            y = self.tree('y')
            self.t.enter(y, 'worktree-y', self.base, self.repo)
            self.assertEqual([r['branch'] for r in trail.runs(self.t.path)], ['worktree-x', 'worktree-y'])
        self.assertGreater(read[0], 100000)

    def test_truncated_file_is_read_from_scratch(self):
        self.t.enter(self.x, 'worktree-x', self.base, self.repo)
        self.t.bash(self.now, 'echo ' + 'z' * 5000)
        trail.runs(self.t.path)
        Transcript(self.t.path, self.repo).enter(self.x, 'worktree-n', self.base, self.repo)
        self.assertEqual([r['branch'] for r in trail.runs(self.t.path)], ['worktree-n'])

    def test_half_written_last_line_is_picked_up_later(self):
        self.t.bash(self.now, 'ls')
        with open(self.t.path, 'a') as f:
            f.write('{"type":"worktree-state","worktreeSession":{"worktreePath":"%s",' % self.x)
        self.assertEqual(trail.runs(self.t.path), [])
        with open(self.t.path, 'a') as f:
            f.write('"worktreeBranch":"worktree-x","originalHeadCommit":""},"sessionId":"s"}\n')
        self.assertEqual([r['branch'] for r in trail.runs(self.t.path)], ['worktree-x'])

    def test_quoted_event_inside_a_tool_result_is_ignored(self):
        self.t.bash(self.now, 'echo \'{"type":"worktree-state","worktreeSession":{"worktreeBranch":"fake"}}\'')
        self.assertEqual(trail.runs(self.t.path), [])

    def test_missing_file_is_empty(self):
        self.assertEqual(trail.runs('/no/such.jsonl'), [])
        self.assertEqual(mirror_git.commands('/no/such.jsonl'), [])


if __name__ == '__main__':
    unittest.main()
