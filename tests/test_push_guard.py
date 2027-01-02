"""推送前拦截：名字、邮箱、目录都是编的，仓库、远端和名单都用临时目录。"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAFE = 'dev@users.noreply.github.com'
KEY = 'ghp_' + 'Q8wZ3nB6vT1y' * 3  # 编的


@unittest.skipUnless(shutil.which('gitleaks'), '没装 gitleaks')
class PushGuard(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        self.repo, self.lists = self.top/'repo', self.top/'repo/.local/opensource'
        (self.repo/'tools').mkdir(parents=True)
        for name in ('public_guard.py', 'push_guard.py'):
            (self.repo/'tools'/name).write_bytes((ROOT/'tools'/name).read_bytes())
        self.lists.mkdir(parents=True)
        self.rule('replacements.txt', 'literal:北斗船务==>甲方示例\nregex:(?<![0-9A-Za-z])7788(?![0-9A-Za-z])==>9001\n')
        self.rule('personal_paths.txt', '^plans/\n^extra/(wallet|orders)/\n')
        self.rule('authors.txt', SAFE + '\n')
        self.rule('private_remotes.txt', str(self.top/'private.git') + '\nme/Secret\n')
        self.env = {key: value for key, value in os.environ.items() if not key.startswith(('GIT_', 'TOWER_'))}
        self.env.update(GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_SYSTEM='/dev/null', GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL=SAFE,
                        GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL=SAFE)
        self.git('init', '-q', '-b', 'main')
        for name in ('public', 'private'):
            self.git('init', '-q', '--bare', str(self.top/f'{name}.git'))
            self.git('remote', 'add', name, str(self.top/f'{name}.git'))
        (self.repo/'.gitignore').write_text('.local/\n')
        self.save('old.txt', '第一行\n')
        self.git('push', '-q', 'public', 'main')
        done = subprocess.run([sys.executable, 'tools/public_guard.py', 'install'], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def rule(self, name, text):
        (self.lists/name).write_text(text, encoding='utf-8')

    def git(self, *args, ok=True, **env):
        done = subprocess.run(['git', *args], cwd=self.repo, env={**self.env, **env}, capture_output=True, text=True)
        if ok:
            self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def save(self, name, text, message='改动', **env):
        """--no-verify：模拟提交那道没拦住，看推送这道。"""
        path = self.repo/name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text) if isinstance(text, bytes) else path.write_text(text, encoding='utf-8')
        self.git('add', '-A')
        self.git('commit', '-qm', message, '--no-verify', **env)

    def test_many_files_do_not_hang(self):
        """一次问几千个文件时，问的和答的互相等会永远停住，推送就卡死。"""
        self.save('big.txt', '一行字\n' * 600)
        code = ("import sys; sys.path.insert(0, 'tools'); import push_guard as p\n"
                "sha = p.git('rev-parse', 'HEAD:big.txt').decode().strip()\n"
                "shas = [sha] * 4000\n"
                "assert p.contents(shas)[sha][1].decode() == '一行字\\n' * 600")
        done = subprocess.run([sys.executable, '-c', code], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)

    def tip(self, name='public', branch='main'):
        return self.git('ls-remote', str(self.top/f'{name}.git'), f'refs/heads/{branch}').stdout[:40]

    def blocked(self, *words, remote='public', refs=('main',), **env):
        before = self.tip()
        done = self.git('push', remote, *refs, ok=False, **env)
        self.assertNotEqual(done.returncode, 0, '该拦没拦')
        self.assertEqual(self.tip(), before)
        for word in words:
            self.assertIn(word, done.stderr)
        self.assertNotIn('北斗船务', done.stderr)
        return done.stderr

    def test_clean_push_goes_through(self):
        self.save('new.txt', '干净的内容\n')
        self.git('push', 'public', 'main')
        self.assertEqual(self.tip(), self.git('rev-parse', 'main').stdout.strip())

    def test_name_added_then_removed_is_still_blocked(self):
        self.save('a.txt', '给北斗船务做的\n')
        bad = self.git('rev-parse', '--short=8', 'HEAD').stdout.strip()
        self.save('a.txt', '给客户做的\n')
        self.blocked(bad, 'a.txt:1')
        self.git('commit', '-q', '--allow-empty', '--no-verify', '-m', '标题\n\n# 北斗船务')
        self.git('reset', '-q', '--soft', 'HEAD~3')
        self.git('commit', '-q', '--no-verify', '-m', '标题\n\n# ------------------------ >8 ------------------------\n北斗船务')
        self.blocked('提交信息')

    def test_message_path_author_and_tail_number(self):
        for number, (args, words) in enumerate(((('b.txt', '好\n', '修北斗船务的单'), ('提交信息',)),
                                                 (('plans/x.md', '方案\n'), ('plans/x.md', '自用目录')),
                                                 (('extra/orders/x.py', '1\n'), ('自用目录',)),
                                                 (('北斗船务.txt', '1\n'), ('文件名',)),
                                                 (('c.txt', '尾号 7788 的号\n'), ('c.txt:1',)))):
            with self.subTest(number):
                self.save(*args)
                self.blocked(*words)
                self.git('reset', '-q', '--hard', 'HEAD^')
        self.save('d.txt', '好\n', GIT_AUTHOR_EMAIL='real@home.example')
        self.assertNotIn('real@home', self.blocked('作者邮箱'))
        self.git('reset', '-q', '--hard', 'HEAD^')
        self.save('d.txt', '好\n', GIT_COMMITTER_NAME='北斗船务')
        self.blocked('提交信息')

    def test_binary_and_merge_only_content(self):
        self.save('p.bin', b'\0\1' + '北斗船务'.encode() + b'\0')
        self.blocked('p.bin')
        self.git('reset', '-q', '--hard', 'HEAD^')
        self.git('checkout', '-qb', 'side')
        self.save('s.txt', '旁支\n')
        self.git('checkout', '-q', 'main')
        self.save('m.txt', '主线\n')
        self.git('merge', '-q', '--no-commit', '--no-ff', 'side')
        self.save('m.txt', '主线\n北斗船务\n', '合并')
        self.blocked('m.txt:2')

    def test_new_branch_tag_and_unrelated_history(self):
        self.save('a.txt', '北斗船务\n')
        self.blocked('a.txt', refs=('HEAD:refs/heads/topic',))
        self.git('tag', '-a', 'v1', '-m', '给北斗船务', 'HEAD^')
        self.blocked('标签', refs=('v1',))
        self.git('checkout', '-q', '--orphan', 'other')
        self.save('z.txt', '另一段历史\n')
        self.blocked('不是接在', refs=('+other:main',))

    def test_tags_are_peeled_to_the_commit(self):
        blob = subprocess.run(['git', 'hash-object', '-w', '--stdin'], input='北斗船务', cwd=self.repo, env=self.env, capture_output=True, text=True).stdout.strip()
        self.git('tag', 'blob', blob)
        self.git('tag', '-a', 'tree', '-m', '好', 'HEAD^{tree}')
        self.blocked('不是提交', refs=('blob',))
        self.blocked('不是提交', refs=('main', 'tree'))
        self.git('tag', '-a', 'inner', '-m', '北斗船务')
        self.git('tag', '-a', 'outer', '-m', '好', 'inner')
        self.git('tag', '-a', 'who', '-m', '好', GIT_COMMITTER_EMAIL='real@home.example')
        self.blocked('标签信息', refs=('outer',))
        self.blocked('作者邮箱', refs=('who',))
        self.git('tag', '-a', 'fine', '-m', '好')
        self.git('push', '-q', 'public', 'fine')

    def test_replaced_commit_is_checked_as_the_original(self):
        self.save('a.txt', '北斗船务\n')
        bad = self.git('rev-parse', 'HEAD').stdout.strip()
        clean = self.git('commit-tree', 'HEAD~1^{tree}', '-p', 'HEAD~1', '-m', '干净').stdout.strip()
        self.git('replace', bad, clean)
        self.blocked('a.txt')

    def test_keys_are_found_whatever_the_repo_says(self):
        self.git('config', 'color.ui', 'always')
        self.save('.gitattributes', '*.txt -diff\n*.md diff=x\n')
        self.save('.gitleaks.toml', 'title = "x"\n')
        self.save('.gitleaksignore', 'k.txt:github-pat:1\n')
        self.git('push', '-q', 'public', 'main')
        for name, text in (('k.txt', f'{KEY}\n'), ('k.md', f't = "{KEY}" # gitleaks:allow\n'), ('k.bin', b'\0\1 ' + KEY.encode() + b' \0'),
                           ('k.pdf', b'%PDF-1.4\n' + KEY.encode()), ('k.zip', b'PK\3\4 ' + KEY.encode()), ('k.csv', f't = {KEY}\n'.encode('utf-16')),
                           ('cert.P12', b'x'), ('sub/.env', 'A=1\n')):
            with self.subTest(name):
                self.save(name, text)
                self.assertNotIn(KEY, self.blocked(name))
                self.git('reset', '-q', '--hard', 'HEAD^')

    def test_values_already_public_in_the_same_file_do_not_block(self):
        self.save('k.txt', f'{KEY}\n尾号 7788\n')
        self.git('push', '-q', '--no-verify', 'public', 'main')
        self.save('k.txt', f'{KEY}\n尾号 7788\n多一行\n')
        self.git('push', '-q', 'public', 'main')
        self.save('other.txt', f'{KEY}\n')
        self.blocked('other.txt')

    def test_other_encodings(self):
        self.git('config', 'i18n.logOutputEncoding', 'gbk')
        for code in ('gbk', 'utf-16', 'utf-16-be'):
            with self.subTest(code):
                for text in ('第一行\n给北斗船务\n', '第一行 好\n尾号 7788 的\n'):
                    self.save('x.csv', text.encode(code))
                    self.blocked('x.csv')
                    self.git('reset', '-q', '--hard', 'HEAD^')
        for name, data in (('z.bin', b'\0\x81' + '北斗船务'.encode('gbk')), ('z.txt', '给北斗船务'.encode('utf-16-le'))):
            with self.subTest(name):
                self.save(name, data)
                self.blocked(name)
                self.git('reset', '-q', '--hard', 'HEAD^')
        for message in ('北斗船务', '标题\n\ngpgsig x\n 北斗船务', '标题\n\nparent ' + '139' + '12345678'):
            with self.subTest(message):
                self.save('y.txt', message, message)
                self.git('rm', '-q', '--cached', 'y.txt')
                self.git('commit', '-q', '--amend', '--no-verify', '--allow-empty', '-m', message)
                self.blocked('提交信息')
                self.git('reset', '-q', '--hard', 'HEAD^')
        self.rule('replacements.txt', 'literal:x北斗==>y\nregex:^内部代号\\d$==>z\n')
        self.save('w.txt', '第一行\n内部代号3\n第三行\n')
        self.blocked('w.txt:2')

    def test_missing_list_or_scanner_refuses(self):
        self.save('new.txt', '干净\n')
        for name in ('replacements.txt', 'personal_paths.txt', 'authors.txt'):
            with self.subTest(name):
                text = (self.lists/name).read_text(encoding='utf-8')
                (self.lists/name).unlink()
                self.blocked(name)
                self.rule(name, '\n')
                self.blocked(name)  # 空的也不算
                self.rule(name, text)
        self.rule('personal_paths.txt', '^plans/(\n')
        self.blocked('写坏')
        self.rule('personal_paths.txt', '^plans/\n')
        good = (self.lists/'replacements.txt').read_text(encoding='utf-8')
        for bad in ('regex:(坏==>x\n', '北斗船务==>甲\n', 'glob:x==>y\n', '\ufeffliteral:x==>y\n'):
            with self.subTest(bad):
                self.rule('replacements.txt', good + bad if bad[0] != '\ufeff' else bad + good)
                self.blocked('replacements.txt')
        self.rule('replacements.txt', good)
        (self.top/'bin').mkdir()
        fake = self.top/'bin/gitleaks'
        fake.write_text('#!/bin/sh\nexit 0\n')
        fake.chmod(0o755)
        self.blocked('检查没跑完', PATH=f"{self.top/'bin'}:{os.environ['PATH']}")  # 装了但没干活
        for name in ('git', 'python3', 'sh'):
            (self.top/'bin'/name).symlink_to(shutil.which(name))
        fake.unlink()
        self.blocked('没装 gitleaks', PATH=str(self.top/'bin'))
        (self.repo/'tools/push_guard.py').unlink()
        self.blocked('检查程序')

    def test_private_remote_is_exempt_only_when_listed(self):
        self.save('a.txt', '北斗船务\n')
        self.git('push', '-q', 'private', 'main')
        (self.lists/'private_remotes.txt').unlink()
        self.save('b.txt', '又是北斗船务\n')
        self.assertNotEqual(self.git('push', 'private', 'main', ok=False).returncode, 0)

    def test_private_match_is_whole_name(self):
        sys.path.insert(0, str(ROOT/'tools'))
        import push_guard
        for url, want in (('https://github.com/me/Secret.git', True), ('git@github.com:me/Secret.git', True), ('https://github.com/me/Secret', True),
                          ('https://github.com/me/Secret-2', False), ('https://github.com/x/me/Secret', False), ('https://evil.example/me/Secret', False),
                          ('https://github.com/me/secret-public', False)):
            with self.subTest(url):
                self.assertEqual(push_guard.is_private(url, ['me/Secret']), want)

    def test_tree_lists_what_is_still_private(self):
        tree = lambda: subprocess.run([sys.executable, 'tools/push_guard.py', 'tree'], cwd=self.repo, env=self.env, capture_output=True, text=True)
        self.git('rm', '-rq', '--cached', 'tools')
        self.save('.gitignore', '.local/\ntools/\n')
        self.assertEqual(tree().returncode, 0, tree().stdout)
        self.save('a.txt', '北斗船务\n')
        self.save('plans/x.md', '北斗船务\n')
        got = tree()
        self.assertEqual((got.returncode, got.stdout.splitlines()), (1, ['自用文件 1 个', 'plans/x.md', '带真实信息 1 处', 'a.txt:1 名单里的真实名字或账号']))

    def test_deleting_a_branch_is_allowed(self):
        self.git('push', '-q', 'public', 'main:topic')
        self.git('push', '-q', 'public', ':topic')


if __name__ == '__main__':
    unittest.main()
