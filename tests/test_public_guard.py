"""提交前拦真实信息：名字、手机号都是编的，仓库和名单都用临时目录。"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import public_guard as guard  # noqa: E402

PHONE = '139' + '12345678'


class PublicGuard(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name).resolve()/'repo'
        (self.repo/'tools').mkdir(parents=True)
        (self.repo/'tools/public_guard.py').write_bytes((ROOT/'tools/public_guard.py').read_bytes())
        (self.repo/'.local/opensource').mkdir(parents=True)
        (self.repo/'.local/companies').mkdir()
        (self.repo/'.local/companies/天狼货运-问题单.md').touch()
        (self.repo/'.local/opensource/replacements.txt').write_text(
            'literal:北斗船务==>甲方示例\nregex:/Users/realname\\b==>/Users/you\nregex:(?<![0-9A-Za-z])7788(?![0-9A-Za-z])==>9001\n', encoding='utf-8')
        (self.repo/'.local/opensource/ignore.txt').write_text('问题单\n向北斗船务必\n', encoding='utf-8')
        self.env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        self.env.update(GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.com',
                        GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.com')
        self.git('init', '-q')
        (self.repo/'.gitignore').write_text('.local/\n')
        self.write('old.txt', '老客户北斗船务\n第二行\n')
        self.git('add', '.')
        self.git('commit', '-qm', '初始')
        self.assertEqual(self.tool('install').returncode, 0)

    def git(self, *args, cwd=None, ok=True):
        done = subprocess.run(['git', *args], cwd=cwd or self.repo, env=self.env, capture_output=True, text=True)
        if ok:
            self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def tool(self, *args):
        return subprocess.run([sys.executable, 'tools/public_guard.py', *args], cwd=self.repo, env=self.env, capture_output=True, text=True)

    def write(self, name, text):
        (self.repo/name).write_text(text, encoding='utf-8')

    def commit(self, name, text, message='改动', cwd=None):
        (Path(cwd or self.repo)/name).write_text(text, encoding='utf-8')
        self.git('add', '--', name, cwd=cwd)
        return self.git('commit', '-qm', message, cwd=cwd, ok=False)

    def test_real_values_stop_the_commit_without_being_printed(self):
        for number, value in enumerate(('北斗船务', '天狼货运', '/Users/realname/x', PHONE, 'ghp_'+'a1'*18, '12345678@'+'qq.com')):
            with self.subTest(number):
                done = self.commit('new.txt', f'第一行\n带着 {value} 的\n')
                self.assertEqual(done.returncode, 1)
                self.assertIn('new.txt:2', done.stderr)
                self.assertNotIn(value, done.stderr)
                self.assertNotIn(value, (self.repo/'.local/public-guard.log').read_text(encoding='utf-8'))
        self.assertEqual(self.commit('new.txt', '编的客户\n').returncode, 0)

    def test_message_and_file_name_are_checked(self):
        done = self.commit('a.txt', '普通\n', '修好北斗船务的单子')
        self.assertEqual(done.returncode, 1)
        self.assertIn('提交说明第 1 行', done.stderr)
        self.git('reset', '-q')
        done = self.commit('北斗船务.txt', '普通\n')
        self.assertEqual(done.returncode, 1)
        self.assertIn('文件名 〇〇.txt', done.stderr)
        self.assertNotIn('北斗船务', done.stderr)

    def test_lines_that_already_had_it_can_still_be_edited(self):
        self.assertEqual(self.commit('old.txt', '第二行\n老客户北斗船务，改了几个字\n').returncode, 0)
        self.assertEqual(self.commit('old.txt', '老客户北斗船务\n又写一次北斗船务\n').returncode, 1)

    def test_common_words_and_made_up_values_pass(self):
        text = '问题单 7788\n方向北斗船务必看清\n13800138000 139****5678 13900001234 1700000000123\nuser@example.com /Users/you\n+++ 这行本身就是加号\n'
        done = self.commit('ok.txt', text)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.commit('ok.txt', text+'向北斗船务问\n').returncode, 1)          # 只放过整句说法，名字单独出现照拦

    def test_worktrees_share_the_hook_and_the_list(self):
        tree = self.repo.parent/'tree'
        self.git('worktree', 'add', '-q', str(tree), '-b', 'line')
        self.assertEqual(self.commit('new.txt', '天狼货运\n', cwd=tree).returncode, 1)

    def test_new_worktrees_see_the_private_plans(self):
        plans = self.repo/'.local/private/openspec'
        (plans/'changes').mkdir(parents=True)
        tree = self.repo.parent/(self.repo.name + '-plans')
        self.git('worktree', 'add', '-q', str(tree), '-b', 'plans')
        self.assertEqual((tree/'openspec').resolve(), plans.resolve())
        self.git('worktree', 'remove', '--force', str(tree))
        self.assertTrue((plans/'changes').is_dir(), '删工作树不能带走原件')

    def test_plans_already_in_the_branch_are_left_alone(self):
        (self.repo/'.local/private/openspec').mkdir(parents=True)
        (self.repo/'openspec').mkdir()
        (self.repo/'openspec/old.md').write_text('旧方案\n')
        self.git('add', '-f', 'openspec')
        self.git('commit', '-q', '-m', '旧方案')
        tree = self.repo.parent/(self.repo.name + '-old')
        self.git('worktree', 'add', '-q', str(tree), '-b', 'old')
        self.assertFalse((tree/'openspec').is_symlink())
        self.git('rm', '-rq', 'openspec')
        self.git('commit', '-q', '-m', '搬走')
        self.git('merge', '-q', '--ff-only', self.git('rev-parse', 'HEAD').stdout.strip(), cwd=tree)
        self.assertTrue((tree/'openspec').is_symlink(), '合进搬走那步以后要接上')

    def test_drafts_in_an_old_tree_stay_visible(self):
        (self.repo/'.local/private/openspec').mkdir(parents=True)
        self.write('.gitignore', (ROOT/'.gitignore').read_text(encoding='utf-8'))
        self.git('commit', '-qam', '忽略规则')
        tree = self.repo.parent/'drafts'
        self.git('worktree', 'add', '-q', str(tree), '-b', 'drafts')
        self.assertEqual(self.git('status', '--porcelain', cwd=tree).stdout, '', '链接不该算改动')
        (tree/'openspec').unlink()
        (tree/'openspec').mkdir()
        (tree/'openspec/draft.md').write_text('没提交的草稿')
        self.assertIn('openspec/', self.git('status', '--porcelain', cwd=tree).stdout)
        self.assertNotEqual(self.git('worktree', 'remove', str(tree), ok=False).returncode, 0)
        done = subprocess.run([sys.executable, str(self.repo/'tools/public_guard.py'), 'link'], cwd=tree, env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0)
        self.assertIn('openspec', done.stderr)
        self.assertEqual((tree/'openspec/draft.md').read_text(), '没提交的草稿')

    def test_install_links_right_away_and_keeps_other_checkout_hooks(self):
        (self.repo/'.local/private/openspec').mkdir(parents=True)
        other = self.repo/'.git/hooks/post-checkout'
        other.write_text('#!/bin/sh\n# git-lfs\n')
        (self.repo/'.git/hooks/pre-push').unlink()
        done = self.tool('install')
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn('post-checkout', done.stdout)
        self.assertEqual(other.read_text(), '#!/bin/sh\n# git-lfs\n')
        self.assertTrue((self.repo/'.git/hooks/pre-push').exists(), '推送检查照装')
        self.assertTrue((self.repo/'openspec').is_symlink())

    def test_without_private_plans_nothing_is_linked(self):
        tree = self.repo.parent/(self.repo.name + '-none')
        self.git('worktree', 'add', '-q', str(tree), '-b', 'none')
        self.assertFalse(os.path.lexists(tree/'openspec'))

    def test_someone_elses_hook_is_kept(self):
        hook = self.repo/'.git/hooks/pre-commit'
        hook.write_text('#!/bin/sh\nexit 0\n')
        self.assertEqual(self.tool('install').returncode, 1)
        self.assertEqual(hook.read_text(), '#!/bin/sh\nexit 0\n')

    def test_without_a_list_generic_formats_still_count(self):
        (self.repo/'.local/opensource/replacements.txt').unlink()
        self.assertEqual(self.commit('new.txt', PHONE+'\n').returncode, 1)
        done = self.commit('new.txt', '北斗船务\n')
        self.assertEqual(done.returncode, 0)
        self.assertIn('没有真实名单', done.stderr)

    def test_no_local_folder_at_all(self):
        (self.repo/'.local').rename(self.repo.parent/'gone')
        self.assertEqual(self.commit('new.txt', '普通\n').returncode, 0)
        self.assertEqual(self.commit('new.txt', PHONE+'\n').returncode, 1)

    def test_odd_line_breaks_and_country_code(self):
        for text in ('好\r北斗船务\n', '好\u2028北斗船务\n', '好\x0c北斗船务\n', f'+86{PHONE}\n', f'86{PHONE}\n', f'+86 {PHONE}\n'):
            with self.subTest(ascii(text)):
                (self.repo/'new.txt').write_bytes(text.encode())
                self.git('add', 'new.txt')
                self.assertEqual(self.git('commit', '-qm', '改动', ok=False).returncode, 1)

    def test_a_broken_list_does_not_stop_everyone(self):
        with (self.repo/'.local/opensource/replacements.txt').open('a', encoding='utf-8') as out:
            out.write('# 说明\n   \nliteral:==>空\nregex:[坏了==>x\nregex:==>x\nregex:a*==>x\n没有冒号\n')
        done = self.commit('new.txt', '普通 abc\n')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('写坏了', done.stderr)
        self.assertEqual(self.commit('new.txt', '北斗船务\n').returncode, 1)

    def test_every_way_of_committing(self):
        self.write('old.txt', '天狼货运\n')
        self.assertEqual(self.git('commit', '-qam', '改动', ok=False).returncode, 1)
        self.assertEqual(self.git('commit', '-qm', '改动', '--', 'old.txt', ok=False).returncode, 1)
        self.git('checkout', '-q', '--', 'old.txt')
        self.git('mv', 'old.txt', '天狼货运.txt')
        self.assertEqual(self.git('commit', '-qm', '改动', ok=False).returncode, 1)
        self.git('mv', '天狼货运.txt', '新名字.txt')                                             # 只改名，旧内容不追究
        self.assertEqual(self.git('commit', '-qm', '改动', ok=False).returncode, 0)
        done = self.commit('中文 目录说明.txt', '天狼货运\n')
        self.assertIn('中文 目录说明.txt:1', done.stderr)
        self.write('中文 目录说明.txt', '普通\n')
        self.git('add', '-A')
        self.env['GIT_EDITOR'] = "sh -c 'echo 天狼货运 > \"$1\"' sh"
        self.assertEqual(self.git('commit', '-q', ok=False).returncode, 1)

    def test_log_hides_names_in_the_folder(self):
        tree = self.repo.parent/'天狼货运'
        self.git('worktree', 'add', '-q', str(tree), '-b', 'line')
        self.assertEqual(self.commit('new.txt', '天狼货运\n', cwd=tree).returncode, 1)
        self.assertNotIn('天狼货运', (self.repo/'.local/public-guard.log').read_text(encoding='utf-8'))

    def test_bad_arguments_show_usage(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(guard.main(['message']), 2)


if __name__ == '__main__':
    unittest.main()
