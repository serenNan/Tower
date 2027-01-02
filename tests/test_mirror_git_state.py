"""Git 身份契约：只在 TEMP 创建真实仓库，不接触运行中的会话。"""
import json
import subprocess
import unittest
from unittest import mock

from tests import test_mirror_git_changes as fixtures
run = fixtures.run
from tower_plugins.git_changes import mirror_git as git

from tower_plugins.git_changes import mirror_git_changes as gc

from tower_plugins.git_changes import mirror_git_changes_api as api



def porcelain(branch, status='', head='a' * 40):
    rows = [f'# branch.oid {head}', f'# branch.head {branch or "(detached)"}']
    entries = iter(status.replace('\n', '\0').split('\0') if '\0' not in status else status.split('\0'))
    for line in entries:
        if len(line) < 3:
            continue
        xy, path = line[:2].replace(' ', '.'), line[3:]
        if line.startswith('??'):
            rows.append('? ' + path)
        elif 'R' in xy or 'C' in xy:
            rows.extend([f'2 {xy} N... 100644 100644 100644 abc abc R100 {path}', next(entries)])
        elif xy == 'UU':
            rows.append(f'u {xy} N... 100644 100644 100644 100644 abc abc abc {path}')
        else:
            rows.append(f'1 {xy} N... 100644 100644 100644 abc abc {path}')
    return '\0'.join(rows) + '\0'


class GitStateTest(unittest.TestCase):
    setUp = fixtures.GitChangesTest.setUp
    base = fixtures.GitChangesTest.base

    def states(self):
        return git._read(str(self.repo.path)), gc.list_changes(str(self.repo.path))

    def assert_identity(self, branch, head, detached):
        old, new = self.states()
        self.assertIsNotNone(old, '旧 /m.git 必须保留 detached 对象')
        for out in (old, new):
            self.assertEqual((out['branch'], out['head'], out['detached']), (branch, head, detached))
        return old, new

    def test_attached_detached_clean_dirty_and_same_sha_signature(self):
        self.base()
        sha = run(self.repo.path, 'rev-parse', 'HEAD').strip()
        _, before = self.assert_identity('main', sha, False)
        run(self.repo.path, 'checkout', '--detach', '-q', sha)
        old, clean = self.assert_identity('', sha, True)
        self.assertFalse(old['dirty'])
        self.assertEqual([len(clean[k]) for k in ('staged', 'unstaged', 'untracked')], [0, 0, 0])
        self.assertNotEqual(before['sig'], clean['sig'])
        self.repo.write('a.txt', 'staged\n'); self.repo.stage('a.txt')
        self.repo.write('a.txt', 'unstaged\n'); self.repo.write('new.txt', 'new\n')
        old, dirty = self.assert_identity('', sha, True)
        self.assertTrue(old['dirty'])
        self.assertEqual([len(dirty[k]) for k in ('staged', 'unstaged', 'untracked')], [1, 1, 1])
        run(self.repo.path, 'checkout', '-q', 'main')
        self.assert_identity('main', sha, False)
        self.assertEqual(gc.file_patch(str(self.repo.path), 'staged', 'a.txt', dirty['sig'])['status'], 409)

    def test_unborn_non_git_and_failure_never_detached(self):
        self.assert_identity('main', None, False)
        self.assertIsNone(git._read(str(self.root)))
        out = gc.list_changes(str(self.root))
        self.assertFalse(out['detached']); self.assertIsNone(out['head']); self.assertTrue(out['error'])
        with mock.patch('subprocess.run', side_effect=OSError('fixture failure')):
            self.assertIsNone(git._read(str(self.repo.path)))
            out = gc.list_changes(str(self.repo.path))
        self.assertFalse(out['detached']); self.assertIsNone(out['head']); self.assertTrue(out['error'])

    def test_head_movement_invalidates_signature(self):
        self.base()
        before = gc.list_changes(str(self.repo.path))
        self.repo.write('a.txt', 'next\n'); self.repo.commit('next')
        after = gc.list_changes(str(self.repo.path))
        self.assertNotEqual(before['head'], after['head'])
        self.assertNotEqual(before['sig'], after['sig'])

    def test_detached_old_export_keeps_object(self):
        self.base()
        run(self.repo.path, 'checkout', '--detach', '-q', 'HEAD')
        self.assertIsNotNone(git._read(str(self.repo.path)))

    def test_real_gitchanges_export_and_missing_cwd_schema(self):
        self.base()
        run(self.repo.path, 'checkout', '--detach', '-q', 'HEAD')
        import tower_plugins.git_changes.mirror_git_snapshot as _snap
        _snap.clear()
        from tests import gitpanes
        gitpanes.install(self, {'fixture': str(self.repo.path)}, trees=[str(self.repo.path)])
        with mock.patch.object(_snap, 'peek', return_value=None):
            code, body, _, _ = api.get('fixture', None, None)
        out = json.loads(body)
        self.assertEqual(code, 200)
        self.assertEqual((out['head'], out['detached'], out['branch']),
                         (run(self.repo.path, 'rev-parse', 'HEAD').strip(), True, ''))
        _snap.clear()
        gitpanes2 = __import__('tests.gitpanes', fromlist=['install'])
        gitpanes2.install(self, {'missing': None})
        _, body, _, _ = api.get('missing', None, None)
        out = json.loads(body)
        self.assertEqual((out['head'], out['detached']), (None, False))
        self.assertTrue(out['error'])

    def test_conflict_and_rename_keep_literal_paths(self):
        self.base()
        # TEMP 两分支制造真实冲突，再验证 UU 与改动计数。
        run(self.repo.path, 'checkout', '-q', '-b', 'other')
        self.repo.write('a.txt', 'other\n'); self.repo.commit('other')
        run(self.repo.path, 'checkout', '-q', 'main')
        self.repo.write('a.txt', 'main\n'); self.repo.commit('main')
        r = subprocess.run(['git', 'merge', 'other'], cwd=self.repo.path, capture_output=True)
        self.assertEqual(r.returncode, 1)
        old, out = self.states()
        self.assertEqual(old['changed'], 1)
        self.assertEqual(out['staged'][0]['status'], 'U')
        self.assertEqual(out['unstaged'][0]['status'], 'U')

    def test_malformed_headers_are_errors_not_false_clean_or_detached(self):
        from tower_plugins.git_changes.mirror_git_state import read_status
        from tower_plugins.git_changes.mirror_git_run import GitError
        for raw in ('', '# branch.head (detached)\0',
                    '# branch.head (detached)\0# branch.oid (initial)\0',
                    '# branch.head main\0# branch.oid bad\0'):
            with self.subTest(raw=raw), self.assertRaises(GitError):
                read_status(lambda *args: raw)
        state, _ = read_status(lambda *args: porcelain('', head='a' * 64))
        self.assertEqual(state['head'], 'a' * 64)
        self.assertTrue(state['detached'])

    def test_real_rename_preserves_unicode_spaces_and_newline(self):
        self.base()
        name = '中文 renamed\n file.txt'
        self.repo.path.joinpath('keep.txt').rename(self.repo.path / name)
        self.repo.stage('keep.txt', name)
        old, out = self.states()
        self.assertEqual(old['changed_files'], [name])
        self.assertEqual([e['path'] for e in out['staged']], [name])
        self.assertEqual(out['staged'][0]['status'], 'R')

    def test_detached_head_must_resolve_to_commit(self):
        # 只损坏 TEMP fixture 的 HEAD；Git status 必须拒绝非 commit object。
        blob = subprocess.run(['git', 'hash-object', '-w', '--stdin'], cwd=self.repo.path,
                              input=b'blob', capture_output=True, check=True).stdout.decode().strip()
        self.repo.path.joinpath('.git/HEAD').write_text(blob + '\n')
        old, out = self.states()
        self.assertIsNone(old)
        self.assertFalse(out['detached']); self.assertIsNone(out['head'])
        self.assertTrue(out['error'])

    def test_real_detached_state_reaches_session_feed_export(self):
        from tests.test_mirror_git_ui import GitPageTest
        self.base()
        run(self.repo.path, 'checkout', '--detach', '-q', 'HEAD')
        harness = GitPageTest('test_feed_uses_transcript_and_returns_git_or_none')
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        with mock.patch.object(git, 'info', harness._real_git_info), \
                mock.patch.object(git, '_C', {}), \
                mock.patch.object(git, '_cwd', return_value=str(self.repo.path)):
            out = harness.ms.feed('w:p1')['git']
        self.assertEqual((out['head'], out['detached'], out['branch']),
                         (run(self.repo.path, 'rev-parse', 'HEAD').strip(), True, ''))
