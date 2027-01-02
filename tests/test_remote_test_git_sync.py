import subprocess
import tempfile
import unittest
from pathlib import Path

from tower_app.remote_test import git_payload, git_receive
from tower_app.remote_test.manifest_paths import ManifestError


def sh(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True).stdout.decode().strip()


class GitSyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.repo, self.state = base / 'repo', base / 'state'
        self.repo.mkdir()
        sh(self.repo, 'init', '-q')
        sh(self.repo, 'config', 'user.email', 't@t')
        sh(self.repo, 'config', 'user.name', 't')
        (self.repo / '.gitignore').write_text('.env\nlocal/\n')
        (self.repo / 'pkg').mkdir()
        (self.repo / 'pkg' / '__init__.py').write_text('')
        (self.repo / 'pkg' / 'mod.py').write_text('VALUE = 1\n')
        (self.repo / 'tests').mkdir()
        (self.repo / 'tests' / 'test_mod.py').write_text('def test_x():\n    pass\n')
        sh(self.repo, 'add', '-A')
        sh(self.repo, 'commit', '-qm', 'one')
        self.project = {'repo_root': str(self.repo.resolve()), 'project_id': 'demo',
                        'common_dir': str(self.repo / '.git'), 'profile_id': 'p', 'profile_revision': 1}

    def tearDown(self):
        self.tmp.cleanup()

    def ship(self, rid, heads=None):
        bundle = git_payload.build(self.repo, self.project, Path(self.tmp.name) / ('stage-' + rid),
                                   'tests/test_mod.py', heads if heads is not None else
                                   git_receive.heads(self.state).get('demo', []))
        request = {'manifest': bundle['manifest'], 'project_id': 'demo',
                   **{k: bundle[k] for k in ('archive_digest', 'identity_digest', 'content_digest')}}
        return bundle, git_receive.receive(self.state, bundle['archive_path'], request, rid)

    def test_full_then_incremental_with_dirty_changes(self):
        bundle, src = self.ship('r1')
        self.assertIn('head.bundle', [f['path'] for f in bundle['manifest']['files']])
        self.assertEqual((src / 'pkg' / 'mod.py').read_text(), 'VALUE = 1\n')
        (self.repo / 'pkg' / 'mod.py').write_text('VALUE = 2\n')
        sh(self.repo, 'commit', '-qam', 'two')
        (self.repo / 'pkg' / 'mod.py').write_text('VALUE = 3\n')
        (self.repo / 'pkg' / 'new.py').write_text('NEW = 1\n')
        (self.repo / '.env').write_text('SECRET=1\n')
        bundle, src = self.ship('r2')
        self.assertEqual(bundle['manifest']['git_bases'], [sh(self.repo, 'rev-parse', 'HEAD~1')])
        self.assertEqual((src / 'pkg' / 'mod.py').read_text(), 'VALUE = 3\n')
        self.assertEqual((src / 'pkg' / 'new.py').read_text(), 'NEW = 1\n')
        self.assertFalse((src / '.env').exists())

    def test_same_commit_sends_no_bundle(self):
        self.ship('r1')
        bundle, src = self.ship('r2')
        self.assertNotIn('head.bundle', [f['path'] for f in bundle['manifest']['files']])
        self.assertTrue((src / 'tests' / 'test_mod.py').exists())

    def test_missing_base_reports_code(self):
        self.ship('r1')
        sh(self.repo, 'commit', '-q', '--allow-empty', '-m', 'two')
        bogus = git_payload.build(self.repo, self.project, Path(self.tmp.name) / 's3', 'tests/test_mod.py',
                                  [sh(self.repo, 'rev-parse', 'HEAD~1')])
        other = Path(self.tmp.name) / 'other-state'
        request = {'manifest': bogus['manifest'], 'project_id': 'demo',
                   **{k: bogus[k] for k in ('archive_digest', 'identity_digest', 'content_digest')}}
        with self.assertRaises(git_receive.GitReceiveError) as ctx:
            git_receive.receive(other, bogus['archive_path'], request, 'r3')
        self.assertEqual(ctx.exception.code, 'bundle_base_missing')

    def test_sensitive_untracked_rejects_whole_request(self):
        (self.repo / 'my_token.json').write_text('{}')
        with self.assertRaises(ManifestError) as ctx:
            git_payload.build(self.repo, self.project, Path(self.tmp.name) / 's', 'tests/test_mod.py', [])
        self.assertEqual(ctx.exception.code, 'untracked_rejected')
        self.assertIn('my_token.json', str(ctx.exception))

    def test_ignored_dir_not_shipped(self):
        (self.repo / 'local').mkdir()
        (self.repo / 'local' / 'customer.pdf').write_bytes(b'%PDF')
        bundle = git_payload.build(self.repo, self.project, Path(self.tmp.name) / 's', 'tests/test_mod.py', [])
        self.assertFalse(any('customer' in f['path'] for f in bundle['manifest']['files']))

    def test_tampered_archive_rejected(self):
        bundle = git_payload.build(self.repo, self.project, Path(self.tmp.name) / 's', 'tests/test_mod.py', [])
        request = {'manifest': bundle['manifest'], 'project_id': 'demo',
                   **{k: bundle[k] for k in ('archive_digest', 'identity_digest', 'content_digest')}}
        request['manifest'] = {**request['manifest'], 'test': 'tests/other.py'}
        with self.assertRaises(git_receive.GitReceiveError) as ctx:
            git_receive.receive(self.state, bundle['archive_path'], request, 'r1')
        self.assertEqual(ctx.exception.code, 'identity_mismatch')

    def test_missing_test_file(self):
        with self.assertRaises(ManifestError):
            git_payload.build(self.repo, self.project, Path(self.tmp.name) / 's', 'tests/nope.py', [])

    def test_heads_capped(self):
        self.ship('r0')
        for i in range(git_receive.KEEP_HEADS + 2):
            sh(self.repo, 'commit', '-q', '--allow-empty', '-m', str(i))
            self.ship(f'r{i + 1}')
        self.assertEqual(len(git_receive.heads(self.state)['demo']), git_receive.KEEP_HEADS)



class OrchestratorGitTests(unittest.TestCase):
    def run_manager(self, sources, build):
        from unittest.mock import patch
        from tower_app.remote_test import orchestrator
        project = {'project_id': 'p', 'profile_id': 'p', 'profile_revision': 1,
                   'profile': {'transport': 'git'}}
        status = {'enabled': True, 'git_heads': {'p': ['a' * 40]}}
        with tempfile.TemporaryDirectory() as temp, \
                patch('tower_app.remote_test.registry.resolve', return_value=project), \
                patch('tower_app.remote_test.client.status', return_value=status), \
                patch('tower_app.remote_test.client.room', return_value=''), \
                patch('tower_app.remote_test.manifest.build') as snapshot_build, \
                patch('tower_app.remote_test.git_payload.build', side_effect=build) as git_build, \
                patch('tower_app.remote_test.client.Channel') as channel:
            manager = orchestrator.Manager(Path(temp))
            rid = manager.submit('/repo', 'tests/a.py', sources)['request_id']
            manager.worker.join(2)
            return manager.result(rid), snapshot_build, git_build, channel

    def test_sources_rejected_without_connecting(self):
        result, snapshot_build, git_build, channel = self.run_manager(['a.py'], None)
        self.assertEqual(result['code'], 'git_mode_no_sources')
        snapshot_build.assert_not_called(); git_build.assert_not_called(); channel.assert_not_called()

    def test_git_project_uses_windows_heads(self):
        def build(*args):
            raise ManifestError('x', 'untracked_rejected')
        result, snapshot_build, git_build, _ = self.run_manager([], build)
        snapshot_build.assert_not_called()
        self.assertEqual(git_build.call_args.args[4], ['a' * 40])
        self.assertEqual(result['code'], 'untracked_rejected')


class ServiceGitTests(unittest.TestCase):
    def test_heads_of_empty_mirror(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            git_receive.mirror(state, 'demo')
            self.assertEqual(git_receive.heads(state), {'demo': []})


class GitSyncEdgeTests(GitSyncTests):
    def test_crlf_and_binary_changes_apply(self):
        (self.repo / 'win.txt').write_bytes(b'a\r\nb\r\n')
        (self.repo / 'blob.bin').write_bytes(bytes(range(256)))
        sh(self.repo, 'add', '-A'); sh(self.repo, 'commit', '-qm', 'crlf')
        self.ship('r1')
        (self.repo / 'win.txt').write_bytes(b'a\r\nc\r\n')
        (self.repo / 'blob.bin').write_bytes(bytes(range(255, -1, -1)))
        _, src = self.ship('r2')
        self.assertEqual((src / 'win.txt').read_bytes(), b'a\r\nc\r\n')
        self.assertEqual((src / 'blob.bin').read_bytes(), bytes(range(255, -1, -1)))

    def test_user_diff_config_ignored(self):
        sh(self.repo, 'config', 'diff.noprefix', 'true')
        sh(self.repo, 'config', 'diff.mnemonicPrefix', 'true')
        self.ship('r1')
        (self.repo / 'pkg' / 'mod.py').write_text('VALUE = 9\n')
        _, src = self.ship('r2')
        self.assertEqual((src / 'pkg' / 'mod.py').read_text(), 'VALUE = 9\n')

    def test_symlink_and_oversize_untracked_rejected(self):
        (self.repo / 'link.py').symlink_to(self.repo / 'pkg' / 'mod.py')
        (self.repo / 'big.bin').write_bytes(b'0' * (git_payload.MAX_UNTRACKED + 1))
        with self.assertRaises(ManifestError) as ctx:
            git_payload.build(self.repo, self.project, Path(self.tmp.name) / 's', 'tests/test_mod.py', [])
        self.assertIn('link.py', str(ctx.exception))
        self.assertIn('big.bin', str(ctx.exception))

    def test_traversal_entry_rejected(self):
        import hashlib, zipfile
        from tower_app.remote_test.manifest import digest
        archive = Path(self.tmp.name) / 'evil.zip'
        body = b'x'
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr('untracked/../../evil.py', body)
        files = [{'path': 'untracked/../../evil.py', 'kind': 'git', 'size': 1,
                  'sha256': hashlib.sha256(body).hexdigest()}]
        manifest = {'head': sh(self.repo, 'rev-parse', 'HEAD'), 'files': files}
        request = {'manifest': manifest, 'project_id': 'demo', 'content_digest': digest(files),
                   'identity_digest': digest(manifest),
                   'archive_digest': hashlib.sha256(archive.read_bytes()).hexdigest()}
        with self.assertRaises(ValueError):
            git_receive.receive(self.state, archive, request, 'r1')
        self.assertFalse((Path(self.tmp.name) / 'evil.py').exists())

    def test_old_branch_head_survives_eviction(self):
        old = sh(self.repo, 'rev-parse', 'HEAD')
        self.ship('r0')
        for i in range(git_receive.KEEP_HEADS + 1):
            sh(self.repo, 'commit', '-q', '--allow-empty', '-m', str(i))
            self.ship(f'n{i}')
        sh(self.repo, 'checkout', '-q', '--detach', old)
        self.ship('back')
        self.assertIn(old, git_receive.heads(self.state)['demo'])

    def test_prune_clears_worktree_metadata(self):
        import shutil
        _, src = self.ship('r1')
        shutil.rmtree(src.parent)
        git_receive.prune(self.state, 'demo')
        meta = self.state / 'repos' / 'demo.git' / 'worktrees'
        self.assertFalse(meta.exists() and any(meta.iterdir()))


class GuiStatusCostTests(unittest.TestCase):
    """GUI 每秒刷新 status：不能每次起 git 子进程，否则心跳超 5 秒被判 gui_lost。"""

    def test_plain_status_skips_git_heads(self):
        from unittest.mock import patch
        from tower_app.remote_test import service
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(git_receive, 'heads', side_effect=AssertionError('git spawned')):
            svc = service.WindowsService(Path(temp))
            with patch('tower_app.remote_test.policy.read', return_value={'enabled': False}), \
                    patch('tower_app.remote_test.policy.gui_alive', return_value=False):
                self.assertNotIn('git_heads', svc.status())

    def test_git_children_get_no_console_window(self):
        from unittest.mock import patch
        calls = []

        def fake(args, **kw):
            calls.append(kw)
            return subprocess.CompletedProcess(args, 0, b'', b'')
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(subprocess, 'CREATE_NO_WINDOW', 0x08000000, create=True), \
                patch.object(subprocess, 'run', side_effect=fake):
            (Path(temp) / 'repos' / 'demo.git').mkdir(parents=True)
            git_receive.heads(Path(temp))
            git_receive._git('status')
        self.assertTrue(calls)
        self.assertTrue(all(kw.get('creationflags') == 0x08000000 for kw in calls))


if __name__ == '__main__':
    unittest.main()
