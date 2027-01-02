"""仅用临时Git主树和worktree验证自动合并事务。"""
import fcntl
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SD = Path(__file__).resolve().parents[1] / 'tower_plugins/hub/closeout'
SCRIPT = SD / 'merge_small.py'


class MergeSmallTest(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {'HERDR_BIN_PATH': '/nonexistent/herdr'})
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo, self.wt = self.root / 'repo', self.root / 'topic'
        self.repo.mkdir()
        self.git(self.repo, 'init', '-q', '-b', 'main')
        for key, value in (('user.name', 'Merge Test'), ('user.email', 'merge@example.invalid'),
                           ('commit.gpgsign', 'false'), ('core.hooksPath', '/dev/null')):
            self.git(self.repo, 'config', key, value)
        self.write(self.repo, {'app.py': 'VALUE = 1\n', 'notes.txt': 'original\n',
                              'tests/__init__.py': '', 'tests/test_app.py': self.fixture_text(1)})
        self.commit(self.repo)
        self.git(self.repo, 'worktree', 'add', '-q', '-b', 'topic', str(self.wt))

    def git(self, repo, *args):
        return subprocess.check_output(['git', '-C', str(repo), *args], stderr=subprocess.PIPE, text=True).strip()

    def write(self, repo, files):
        for name, text in files.items():
            p = repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)

    def commit(self, repo):
        self.git(repo, 'add', '-A')
        self.git(repo, 'commit', '-qm', 'fixture')

    def fixture_text(self, value):
        return f'import unittest\nfrom app import VALUE\nclass AppTest(unittest.TestCase):\n def test_value(self): self.assertEqual(VALUE, {value})\n'

    def change(self, expected=2):
        self.write(self.wt, {'app.py': 'VALUE = 2\n', 'tests/test_app.py': self.fixture_text(expected)})
        self.commit(self.wt)

    def snapshot(self):
        return (self.git(self.repo, 'rev-parse', 'HEAD'), self.git(self.repo, 'status', '--porcelain'),
                self.git(self.repo, 'diff', '--cached', '--binary'), self.git(self.repo, 'diff', '--binary'))

    def run_merge(self, *extra):
        return subprocess.run([sys.executable, str(SCRIPT), '--repo', str(self.repo),
                               '--branch', 'topic', *extra], capture_output=True, text=True, timeout=30)

    def assert_unchanged(self, before):
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(self.wt.exists())
        self.git(self.repo, 'show-ref', '--verify', 'refs/heads/topic')

    def test_success_merges_ordered_commits_and_removes_worktree_and_branch(self):
        self.change()
        self.write(self.wt, {'notes.md': 'second commit'})
        self.commit(self.wt)
        p = self.run_merge('--worktree', str(self.wt))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertRegex(p.stdout, r'^MERGED [0-9a-f]{40} 2 tests=1\n$')
        self.assertEqual((self.repo / 'app.py').read_text(), 'VALUE = 2\n')
        self.assertFalse(self.wt.exists())
        self.assertNotIn('refs/heads/topic', self.git(self.repo, 'show-ref'))
        self.assertEqual(len(self.git(self.repo, 'log', '-1', '--format=%P').split()), 1)

    def test_big_and_gate_error_do_not_create_lock_or_change_repository(self):
        self.change()
        self.write(self.wt, {f'extra_{i}.py': 'x' for i in range(7)})
        self.commit(self.wt)
        before = self.snapshot()
        p = self.run_merge()
        self.assertEqual(p.returncode, 2, p.stdout)
        self.assertTrue(p.stdout.startswith('BIG '))
        self.assertIn('部署台', p.stdout)
        self.assertIn('个人分类线自己', p.stdout)
        self.assertIn('待合，已交部署台', p.stdout)
        self.assertIn('内部审过后', p.stdout)
        self.assert_unchanged(before)
        self.assertFalse((self.repo / '.git/merge_small.lock').exists())

    def test_non_base_branch_is_rejected(self):
        self.change()
        self.git(self.repo, 'branch', 'other')
        self.git(self.repo, 'symbolic-ref', 'HEAD', 'refs/heads/other')
        before = self.snapshot()
        self.assertEqual(self.run_merge().returncode, 4)
        self.assert_unchanged(before)

    def test_overlapping_dirty_path_is_rejected(self):
        self.change()
        self.write(self.repo, {'app.py': 'do not overwrite'})
        before = self.snapshot()
        p = self.run_merge()
        self.assertEqual(p.returncode, 5, p.stdout)
        self.assertIn('app.py', p.stdout)
        self.assert_unchanged(before)

    def test_conflict_after_first_pick_rolls_back_entire_sequence(self):
        self.write(self.wt, {'tests/test_app.py': self.fixture_text(2)})
        self.commit(self.wt)
        self.write(self.wt, {'app.py': 'VALUE = 2\n'})
        self.commit(self.wt)
        self.write(self.repo, {'app.py': 'VALUE = 3\n'})
        self.commit(self.repo)
        self.write(self.repo, {'notes.txt': 'keep me'})
        before = self.snapshot()
        p = self.run_merge()
        self.assertEqual(p.returncode, 6, p.stdout + p.stderr)
        self.assert_unchanged(before)
        self.assertFalse((self.repo / '.git/CHERRY_PICK_HEAD').exists())
        self.assertFalse((self.repo / '.git/sequencer').exists())

    def dirty_layers(self):
        self.write(self.repo, {'notes.txt': 'staged\n'})
        self.git(self.repo, 'add', 'notes.txt')
        self.write(self.repo, {'notes.txt': 'unstaged\n', 'scratch.txt': 'untracked\n'})

    def test_failing_tests_restore_head_and_both_dirty_layers(self):
        self.change(expected=999)
        self.dirty_layers()
        before = self.snapshot()
        p = self.run_merge()
        self.assertEqual(p.returncode, 7, p.stdout + p.stderr)
        self.assertIn('test_value', p.stdout)
        self.assert_unchanged(before)
        self.assertEqual((self.repo / 'notes.txt').read_text(), 'unstaged\n')
        self.assertEqual((self.repo / 'scratch.txt').read_text(), 'untracked\n')
        self.assertEqual(self.git(self.repo, 'show', ':notes.txt'), 'staged')

    def test_success_preserves_both_unrelated_dirty_layers(self):
        self.change()
        self.dirty_layers()
        staged = self.git(self.repo, 'diff', '--cached', '--binary')
        unstaged = self.git(self.repo, 'diff', '--binary')
        p = self.run_merge()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.git(self.repo, 'diff', '--cached', '--binary'), staged)
        self.assertEqual(self.git(self.repo, 'diff', '--binary'), unstaged)
        self.assertEqual((self.repo / 'scratch.txt').read_text(), 'untracked\n')

    def test_lock_timeout_is_configurable_and_does_not_change_main(self):
        self.change()
        before = self.snapshot()
        with (self.repo / '.git/merge_small.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            p = self.run_merge('--lock-timeout', '0.03')
        self.assertEqual(p.returncode, 3, p.stdout)
        self.assert_unchanged(before)

    def test_existing_cherry_pick_is_not_aborted(self):
        self.change()
        marker = self.repo / '.git/CHERRY_PICK_HEAD'
        content = self.git(self.repo, 'rev-parse', 'HEAD') + '\n'
        marker.write_text(content)
        before = self.snapshot()
        self.assertEqual(self.run_merge().returncode, 4)
        self.assert_unchanged(before)
        self.assertEqual(marker.read_text(), content)

    def test_dirty_target_worktree_is_not_removed(self):
        self.change()
        self.write(self.wt, {'scratch.txt': 'unsaved'})
        before = self.snapshot()
        self.assertEqual(self.run_merge().returncode, 4)
        self.assert_unchanged(before)
        self.assertEqual((self.wt / 'scratch.txt').read_text(), 'unsaved')

    def test_wrong_worktree_is_rejected(self):
        self.change()
        before = self.snapshot()
        self.assertEqual(self.run_merge('--worktree', str(self.repo)).returncode, 4)
        self.assert_unchanged(before)

    def load_module(self):
        sys.path.insert(0, str(SD))
        self.addCleanup(sys.path.remove, str(SD))
        spec = importlib.util.spec_from_file_location('merge_small', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_success_calls_close_idle_codex_once(self):
        self.change()
        module = self.load_module()
        with mock.patch.object(module, 'close_idle_codex') as hook:
            self.assertEqual(module.main(['--repo', str(self.repo), '--branch', 'topic',
                                          '--worktree', str(self.wt)]), 0)
        hook.assert_called_once_with()

    def test_close_idle_codex_swallows_errors(self):
        module = self.load_module()
        with mock.patch.object(module.subprocess, 'run', side_effect=OSError('boom')) as run:
            module.close_idle_codex()
        self.assertIn('--apply', run.call_args.args[0])

    def test_cleanup_error_rolls_back_main(self):
        self.change()
        before = self.snapshot()
        module = self.load_module()
        with mock.patch.object(module, 'cleanup', side_effect=OSError('cleanup denied')):
            self.assertEqual(module.main(['--repo', str(self.repo), '--branch', 'topic']), 8)
        self.assert_unchanged(before)

    def test_missing_branch_is_big_without_modification(self):
        self.git(self.repo, 'worktree', 'remove', str(self.wt))
        self.git(self.repo, 'branch', '-D', 'topic')
        before = self.snapshot()
        p = self.run_merge()
        self.assertEqual(p.returncode, 2)
        self.assertTrue(p.stdout.startswith('BIG '))
        self.assertEqual(self.snapshot(), before)


    def test_ignored_user_file_is_preserved(self):
        self.change()
        self.write(self.wt, {'.gitignore': 'secret\n'})
        self.commit(self.wt)
        self.write(self.wt, {'secret': 'must survive'})
        before = self.snapshot()
        self.assertEqual(self.run_merge().returncode, 4)
        self.assert_unchanged(before)
        self.assertEqual((self.wt / 'secret').read_text(), 'must survive')

    def link_plans(self, *trees, target=None):
        """方案文档放在主仓库的私有目录，各工作树里只是链接。"""
        plans = self.repo/'.local/private/openspec'
        plans.mkdir(parents=True)
        (plans/'plan.md').write_text('原件')
        for tree in trees:
            (tree/'openspec').symlink_to(target or plans)
        return plans

    def test_link_to_private_plans_does_not_prevent_cleanup(self):
        self.change()
        self.write(self.wt, {'.gitignore': '.local/\n/openspec\n!/openspec/\n'})
        self.commit(self.wt)
        plans = self.link_plans(self.wt)
        p = self.run_merge()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse(self.wt.exists())
        self.assertEqual((plans/'plan.md').read_text(), '原件')

    def test_link_to_elsewhere_still_needs_a_look(self):
        self.change()
        self.write(self.wt, {'.gitignore': '/openspec\n!/openspec/\n'})
        self.commit(self.wt)
        self.link_plans(self.wt, target=self.root)
        self.assertEqual(self.run_merge().returncode, 4)

    def test_plans_are_not_merged_back_into_the_repo(self):
        self.write(self.repo, {'.gitignore': '.local/\n/openspec\n!/openspec/\n'})
        self.commit(self.repo)
        self.change()
        self.write(self.wt, {'openspec/changes/old/tasks.md': '老分支里的方案'})
        self.commit(self.wt)
        self.link_plans(self.repo)
        before = self.snapshot()
        p = self.run_merge()
        self.assertEqual(p.returncode, 4, p.stdout + p.stderr)
        self.assertIn('私有目录', p.stdout + p.stderr)
        self.assert_unchanged(before)
        self.assertTrue((self.repo/'openspec').is_symlink())
        self.git(self.wt, 'rm', '-rq', 'openspec')  # 后面补一个删除提交不算：中间那个提交照样带着方案进历史
        self.git(self.wt, 'commit', '-qm', '删掉')
        before = self.snapshot()
        self.assertEqual(self.run_merge().returncode, 4)
        self.assert_unchanged(before)

    def test_ignored_python_cache_does_not_prevent_cleanup(self):
        self.change()
        self.write(self.wt, {'.gitignore': '__pycache__/\n'})
        self.commit(self.wt)
        self.write(self.wt, {'__pycache__/app.pyc': 'regenerable'})
        p = self.run_merge()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse(self.wt.exists())

    def test_external_commit_during_tests_is_not_reset(self):
        self.change()
        module = self.load_module()
        def external_writer(repo, entries, light_ok=False):
            self.write(repo, {'notes.txt': 'external commit'})
            self.commit(repo)
            raise RuntimeError('test failure after external commit')
        with mock.patch.object(module.tests, 'run', side_effect=external_writer), mock.patch('builtins.print') as out:
            self.assertEqual(module.main(['--repo', str(self.repo), '--branch', 'topic']), 8)
        self.assertIn('不回退他人提交', out.call_args.args[0])
        self.assertEqual((self.repo / 'notes.txt').read_text(), 'external commit')
        self.assertTrue(self.wt.exists())

    def test_worktree_registration_change_rolls_back_without_deleting(self):
        self.change()
        before = self.snapshot()
        module = self.load_module()
        with mock.patch.object(module, 'target_worktree', side_effect=[self.wt, None]):
            self.assertEqual(module.main(['--repo', str(self.repo), '--branch', 'topic']), 8)
        self.assert_unchanged(before)

    def test_light_ok_merges_native_shell_without_tests(self):
        self.write(self.wt, {'ios/TowerMirror/X.swift': 'let x = 1\n',
                             'ios/TowerMirror/project.yml': 'name: TowerMirror\n'})
        self.commit(self.wt)
        self.assertEqual(self.run_merge().returncode, 2)
        p = self.run_merge('--light-ok', '--worktree', str(self.wt))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertRegex(p.stdout, r'^MERGED [0-9a-f]{40} 1 tests=0\n$')
        self.assertEqual((self.repo / 'ios/TowerMirror/X.swift').read_text(), 'let x = 1\n')
        self.assertFalse(self.wt.exists())
        self.assertNotIn('refs/heads/topic', self.git(self.repo, 'show-ref'))

    def test_branch_change_after_gate_is_not_picked(self):
        self.change()
        before = self.snapshot()
        module = self.load_module()
        classify, calls = module.gate.classify, []
        def advance(entries, config, light_ok=False):
            result = classify(entries, config, light_ok)
            calls.append(1)
            if len(calls) == 2:
                self.write(self.wt, {'second.py': 'new', 'third.py': 'new'})
                self.commit(self.wt)
            return result
        with mock.patch.object(module.gate, 'classify', side_effect=advance):
            self.assertEqual(module.main(['--repo', str(self.repo), '--branch', 'topic']), 4)
        self.assert_unchanged(before)


if __name__ == '__main__':
    unittest.main()
