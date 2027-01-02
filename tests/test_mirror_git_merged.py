"""分支合完删了，还能从主线找回本会话在那个分支上的提交：快进、挑拣、中间夹别人的提交都要对。"""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.git_changes.mirror_git_merged as merged
import tower_plugins.git_changes.mirror_git_trail as trail
from tests.followkit import commit, git
from tests.test_mirror_git_follow import FollowFixture


class MergedTest(FollowFixture):
    def setUp(self):
        super().setUp()
        merged.forget()
        self.t0 = self.now - 7200
        self.t.said(self.t0, '开工')
        self.t.enter(self.x, 'worktree-x', self.base, self.repo)

    def do(self, files, subject, dt):
        self.t.bash(self.t0 + dt, f"git add -A && git commit -q -m '{subject}'", took=4)
        return commit(self.x, files, subject, self.t0 + dt + 2)

    def finish(self):
        self.t.leave()
        self.t.said(self.now - 60, '合完了')
        git(self.repo, 'worktree', 'remove', '--force', self.x)
        git(self.repo, 'branch', '-D', 'worktree-x')
        return merged.find(self.t.path, trail.runs(self.t.path), self.repo)

    def names(self, out):
        return {f['path']: (f['status'], f['add'], f['del']) for f in out['files']}

    def test_fast_forward(self):
        self.do({'b.py': '1\n2\n'}, '加 b', 60)
        tip = self.do({'a.py': 'a\nmore\n', 'b.py': '1\n2\n3\n'}, '改 a "引号" 和 b', 120)
        git(self.repo, 'merge', '-q', '--ff-only', 'worktree-x')
        out = self.finish()
        self.assertEqual((out['branch'], out['tip'], out['commits'], out['add'], out['del']), ('worktree-x', tip, 2, 4, 0))
        self.assertEqual(self.names(out), {'a.py': ('M', 1, 0), 'b.py': ('A', 3, 0)})

    def test_cherry_picked_between_other_peoples_commits(self):
        one = self.do({'b.py': '1\n'}, '加 b', 60)
        two = self.do({'b.py': '1\n2\n'}, '再改 b', 120)
        commit(self.repo, {'other.py': 'o\n'}, '别人的提交', self.t0 + 100)
        git(self.repo, 'cherry-pick', one)
        commit(self.repo, {'other2.py': 'o\n'}, '别人的提交二', self.t0 + 130)
        git(self.repo, 'cherry-pick', two)
        out = self.finish()
        self.assertEqual((out['commits'], self.names(out)), (2, {'b.py': ('A', 2, 0)}))
        patch = merged.patch(self.repo, out, 'b.py')
        self.assertEqual([l[1] for h in patch['hunks'] for l in h['lines'] if l[0] == '+'], ['1', '2'])
        self.assertIn('2 次提交', patch['note'])

    def test_same_subject_from_someone_else_is_not_mine(self):
        self.do({'b.py': '1\n'}, '修复', 60)
        git(self.repo, 'merge', '-q', '--ff-only', 'worktree-x')
        commit(self.repo, {'z.py': 'z\n'}, '修复', self.now - 100)
        self.assertEqual(list(self.names(self.finish())), ['b.py'])

    def test_deleted_without_merging(self):
        self.do({'b.py': '1\n'}, '没合的', 60)
        self.assertIsNone(self.finish())

    def test_subject_only_read_in_output_is_not_mine(self):
        """别人的提交标题只出现在命令输出里，不能算成本会话的。"""
        self.t.said(self.t0 + 58, 'git log 里看到：别人干的')
        commit(self.repo, {'z.py': 'z\n'}, '别人干的', self.t0 + 60)
        self.assertIsNone(self.finish())

    def test_short_subject_inside_other_words_is_not_mine(self):
        self.t.bash(self.t0 + 50, 'cat tests/fixtures.py && git commit -qm "update docs"', took=20)
        for i, subject in enumerate(('fix', 'update')):
            commit(self.repo, {f'z{i}.py': 'z\n'}, subject, self.t0 + 60 + i)
        self.assertIsNone(self.finish())

    def test_telling_someone_else_the_subject_is_not_mine(self):
        """派活时写了预定的提交标题，提交是执行者做的。"""
        self.t.tool(self.t0 + 50, 'SendMessage', {'to': 'w', 'message': '提交信息写「单票截单修复」\n单票截单修复\n'})
        self.t.bash(self.t0 + 55, "herdr pane send w 'git commit 标题用下面这行\n单票截单修复\n'")
        commit(self.repo, {'z.py': 'z\n'}, '单票截单修复', self.t0 + 300)
        self.assertIsNone(self.finish())

    def test_commit_that_never_returned_claims_nothing_later(self):
        self.t.ask(self.t0 + 50, 'Bash', {'command': "git commit -qm '修复'"})
        commit(self.repo, {'z.py': 'z\n'}, '修复', self.t0 + 400)
        self.assertIsNone(self.finish())

    def test_sending_a_commit_command_to_someone_else_is_not_mine(self):
        self.t.bash(self.t0 + 50, """herdr pane run w1 'git commit -qm "修复"' && herdr agent wait w1""", took=60)
        commit(self.repo, {'z.py': 'z\n'}, '修复', self.t0 + 70)
        self.assertIsNone(self.finish())

    def test_message_forms_that_are_mine(self):
        forms = [("git commit -q -F- <<'M'\n{}\n\n正文\nM", '用标准输入'), ('git add -A && git commit -m "$(cat <<\'EOF\'\n{}\nEOF\n)"', '用 heredoc'),
                 ('git -C /x commit --message="{}"', '长参数'), ('git commit -am {} && git push', 'wip'),
                 ('git commit -m "{}\n\nCo-Authored-By: x"', '带 $100 和 `code`')]
        for i, (command, subject) in enumerate(forms):
            typed = subject.replace('$', '\\$').replace('`', '\\`') if '"{}\n' in command else subject
            self.t.bash(self.t0 + 60 * i, command.replace('{}', typed), took=4)
            commit(self.x, {f'f{i}.py': '1\n'}, subject, self.t0 + 60 * i + 2)
        git(self.repo, 'merge', '-q', '--ff-only', 'worktree-x')
        self.assertEqual(self.finish()['commits'], len(forms))

    def test_message_written_to_a_file_first(self):
        self.t.tool(self.t0 + 20, 'Write', {'file_path': '/tmp/m.txt', 'content': '先写好说明\n\n正文\n'})
        self.t.bash(self.t0 + 60, 'git commit -q -F /tmp/m.txt', took=4)
        commit(self.x, {'b.py': '1\n'}, '先写好说明', self.t0 + 62)
        git(self.repo, 'merge', '-q', '--ff-only', 'worktree-x')
        self.assertEqual(self.finish()['commits'], 1)

    def test_patch_of_a_contiguous_range(self):
        self.do({'a.py': 'a\nb\n'}, '一', 60)
        self.do({'a.py': 'a\nb\nc\n'}, '二', 120)
        git(self.repo, 'merge', '-q', '--ff-only', 'worktree-x')
        out = self.finish()
        patch = merged.patch(self.repo, out, 'a.py')
        self.assertEqual((patch['add'], patch['del'], len(patch['hunks']), patch['status']), (2, 0, 1, 200))
        self.assertEqual(merged.patch(self.repo, out, 'nope.py')['status'], 404)
        self.assertEqual(merged.patch(self.repo, out, '../x')['status'], 404)

    def test_older_branch_is_used_when_the_last_one_had_no_commits(self):
        self.do({'b.py': '1\n'}, '真活', 60)
        git(self.repo, 'merge', '-q', '--ff-only', 'worktree-x')
        self.t.leave()
        self.t.enter(os.path.join(self.dir, 'empty'), 'worktree-empty', self.base, self.repo)
        self.assertEqual(self.finish()['branch'], 'worktree-x')

    def test_later_commits_made_elsewhere_beat_an_old_branch(self):
        """退出工作树后改用别的树提交：显示最近那批，不停在旧分支。"""
        self.do({'b.py': '1\n'}, '旧活', 60)
        git(self.repo, 'merge', '-q', '--ff-only', 'worktree-x')
        self.t.leave()
        self.t.said(self.t0 + 200, '换个树')
        y = self.tree('y')
        for i, dt in enumerate((4000, 4300)):
            self.t.bash(self.t0 + dt, f'cd {y} && git commit -qam "新活 {i}"', took=4)
            commit(y, {'c.py': 'c\n' * (i + 1)}, f'新活 {i}', self.t0 + dt + 2)
        git(self.repo, 'merge', '-q', '--ff-only', 'worktree-y')
        out = self.finish()
        self.assertEqual((out['branch'], out['commits'], list(self.names(out))), ('y', 2, ['c.py']))

    def test_committed_straight_in_main(self):
        self.t.leave()
        self.t.bash(self.t0 + 300, "git commit -qm '直接改主树'", took=4)
        commit(self.repo, {'m.py': 'm\n'}, '直接改主树', self.t0 + 302)
        self.assertEqual((self.finish()['branch'], merged.find(self.t.path, [], self.repo)['commits']), ('', 1))

    def test_main_moving_on_only_checks_new_commits(self):
        self.do({'b.py': '1\n'}, '加 b', 60)
        git(self.repo, 'merge', '-q', '--ff-only', 'worktree-x')
        first = self.finish()
        commit(self.repo, {'z.py': 'z\n'}, '别人后来的', self.now - 30)
        asked, real = [], merged._wrote
        with mock.patch.object(merged, '_wrote', side_effect=lambda *a: (asked.append(a[2]), real(*a))[1]):
            again = merged.find(self.t.path, trail.runs(self.t.path), self.repo)
        self.assertEqual((again, asked), (first, ['别人后来的']))


if __name__ == '__main__':
    unittest.main()
