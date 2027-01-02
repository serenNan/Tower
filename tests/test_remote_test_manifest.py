import hashlib
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tests.test_remote_test_registry import RegistryTests
from tower_app.remote_test import manifest, manifest_receive, registry


class ManifestTests(RegistryTests):
    def setUp(self):
        super().setUp()
        (self.repo / 'tests').mkdir()
        (self.repo / 'src').mkdir()
        (self.repo / 'tests/test_a.py').write_text('def test_a(): pass\n')
        (self.repo / 'src/a.py').write_text('A = 1\n')
        self.project['profile']['allowlists']['config'] = ['pytest.ini']
        self.project['profile']['allowlists']['fixture'] = {
            'paths': ['tests/data'], 'extensions': ['.json']}
        self.save()
        self.approved = registry.resolve(str(self.repo), self.config)
        self.selections = {'test': ['tests/test_a.py'], 'source': ['src']}
        self.stage = self.root / 'stage'

    def build(self):
        return manifest.build(self.repo, self.selections, self.approved, self.stage,
                              test='tests/test_a.py')

    def test_roundtrip_and_three_digests(self):
        bundle = self.build()
        self.assertEqual(bundle['content_digest'], manifest.digest(bundle['manifest']['files']))
        self.assertEqual(bundle['identity_digest'], manifest.digest(bundle['manifest']))
        self.assertEqual(bundle['archive_digest'], hashlib.sha256(
            bundle['archive_path'].read_bytes()).hexdigest())
        dest = self.root / 'dest'
        manifest_receive.receive(bundle['archive_path'], dest, bundle['manifest'],
                                 **{k: bundle[k] for k in ('content_digest', 'identity_digest',
                                                          'archive_digest')},
                                 profile=self.approved['profile'])
        (dest / 'src/a.py').write_text('bad')
        with self.assertRaises(ValueError):
            manifest_receive.verify_tree(dest, bundle['manifest'], self.approved['profile'])

    def test_inputs_required_and_forbidden(self):
        (self.repo / 'tests/conftest.py').write_text('')
        with self.assertRaises(ValueError):
            self.build()
        self.selections['test'].append('tests/conftest.py')
        (self.repo / 'pytest.ini').write_text('[pytest]\n')
        with self.assertRaises(ValueError):
            self.build()
        self.selections['config'] = ['pytest.ini']
        self.build()
        (self.repo / 'src/link.py').symlink_to(self.repo / 'src/a.py')
        with self.assertRaises(ValueError):
            self.build()

    def test_dirty_changes_and_unrelated_dirty(self):
        bundle = self.build()
        (self.repo / 'unrelated.txt').write_text('fine')
        manifest.verify_source(bundle, self.repo, self.selections, self.approved)
        (self.repo / 'src/a.py').write_text('A = 2\n')
        with self.assertRaisesRegex(ValueError, 'source_changed'):
            manifest.verify_source(bundle, self.repo, self.selections, self.approved)

    def test_enumeration_changes(self):
        bundle = self.build()
        (self.repo / 'src/b.py').write_text('')
        with self.assertRaises(ValueError):
            manifest.verify_source(bundle, self.repo, self.selections, self.approved)

    def test_windows_names_and_fixture_policy(self):
        for path in ['src/CON.py', 'src/a:b.py']:
            (self.repo / path).write_text('')
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.build()
            (self.repo / path).unlink()
        bundle = self.build()
        duplicate = {**bundle['manifest']['files'][0], 'path': 'SRC/A.PY'}
        invalid = {**bundle['manifest'], 'files': [*bundle['manifest']['files'], duplicate]}
        with self.assertRaises(ValueError):
            manifest_receive.verify_tree(self.stage, invalid, self.approved['profile'])
        (self.repo / 'tests/data').mkdir()
        (self.repo / 'tests/data/account.json').write_text('{}')
        self.selections['fixture'] = ['tests/data']
        with self.assertRaises(ValueError):
            self.build()

    def test_receive_wrong_digest_missing_and_extra(self):
        bundle = self.build()
        kwargs = {k: bundle[k] for k in ('content_digest', 'identity_digest', 'archive_digest')}
        kwargs['profile'] = self.approved['profile']
        with self.assertRaises(ValueError):
            manifest_receive.receive(bundle['archive_path'], self.root / 'bad',
                                     bundle['manifest'], **{**kwargs, 'archive_digest': '0'*64})
        with zipfile.ZipFile(bundle['archive_path'], 'a') as archive:
            archive.writestr('extra.py', '')
        kwargs['archive_digest'] = hashlib.sha256(bundle['archive_path'].read_bytes()).hexdigest()
        with self.assertRaises(ValueError):
            manifest_receive.receive(bundle['archive_path'], self.root / 'extra',
                                     bundle['manifest'], **kwargs)

    def test_head_and_read_replacement_detected(self):
        bundle = self.build()
        self.git('-C', str(self.repo), '-c', 'user.name=x', '-c', 'user.email=x@y',
                 'commit', '--allow-empty', '-m', 'changed')
        with self.assertRaises(ValueError):
            manifest.verify_source(bundle, self.repo, self.selections, self.approved)
        original = manifest._read
        def mutate(root, rel):
            data = original(root, rel)
            if rel == 'src/a.py':
                (root / rel).write_text('changed after first pass')
            return data
        with patch.object(manifest, '_read', side_effect=mutate):
            with self.assertRaises(ValueError):
                self.build()
        self.assertFalse((self.stage / 'source.zip').exists())

    def test_read_inode_replacement_and_limits(self):
        original_open = manifest.os.open
        replaced = False
        def replace_after_open(path, flags):
            nonlocal replaced
            descriptor = original_open(path, flags)
            if Path(path).name == 'a.py' and not replaced:
                replaced = True
                alternate = Path(path).with_suffix('.replacement')
                alternate.write_bytes(Path(path).read_bytes())
                alternate.replace(path)
            return descriptor
        with patch.object(manifest.os, 'open', side_effect=replace_after_open):
            with self.assertRaisesRegex(ValueError, 'source_changed'):
                self.build()
        with patch.object(manifest, 'MAX_BYTES', 1):
            with self.assertRaises(ValueError):
                self.build()
        with patch('tower_app.remote_test.manifest_paths.MAX_FILES', 1):
            with self.assertRaises(ValueError):
                self.build()

    def test_canonical_stable_and_missing_file_rejected(self):
        first = self.build()
        second = self.build()
        for key in ('content_digest', 'identity_digest', 'archive_digest'):
            self.assertEqual(first[key], second[key])
        with zipfile.ZipFile(first['archive_path'], 'w') as archive:
            archive.writestr('src/a.py', 'A = 1\n')
        kwargs = {k: first[k] for k in ('content_digest', 'identity_digest', 'archive_digest')}
        kwargs['archive_digest'] = hashlib.sha256(first['archive_path'].read_bytes()).hexdigest()
        with self.assertRaises(ValueError):
            manifest_receive.receive(first['archive_path'], self.root / 'missing',
                                     first['manifest'], profile=self.approved['profile'], **kwargs)

    def test_corrupt_zip_is_identity_error_and_cleans_destination(self):
        bundle = self.build()
        bundle['archive_path'].write_bytes(b'not-a-zip')
        kwargs = {k: bundle[k] for k in ('content_digest', 'identity_digest', 'archive_digest')}
        kwargs['archive_digest'] = hashlib.sha256(bundle['archive_path'].read_bytes()).hexdigest()
        dest = self.root / 'corrupt'
        with self.assertRaises(ValueError) as caught:
            manifest_receive.receive(bundle['archive_path'], dest, bundle['manifest'],
                                     profile=self.approved['profile'], **kwargs)
        self.assertEqual(caught.exception.code, 'identity_mismatch')
        self.assertFalse(dest.exists())

    def test_same_bytes_replaced_between_passes_is_source_changed(self):
        bundle = self.build()
        original = self.repo / 'src/a.py'
        replacement = self.repo / 'src/replacement.py'
        replacement.write_bytes(original.read_bytes())
        replacement.replace(original)
        with self.assertRaisesRegex(ValueError, 'source_changed'):
            manifest.verify_source(bundle, self.repo, self.selections, self.approved)

    def test_head_changes_during_final_read_is_source_changed(self):
        bundle = self.build()
        original_read = manifest._read
        changed = False
        def read_then_commit(root, rel):
            nonlocal changed
            data = original_read(root, rel)
            if not changed:
                changed = True
                self.git('-C', str(root), '-c', 'user.name=x', '-c', 'user.email=x@y',
                         'commit', '--allow-empty', '-m', 'during-final-read')
            return data
        with patch.object(manifest, '_read', side_effect=read_then_commit):
            with self.assertRaisesRegex(ValueError, 'source_changed'):
                manifest.verify_source(bundle, self.repo, self.selections, self.approved)

    def test_required_files_fill_only_missing_and_allow_explicit_selection(self):
        (self.repo / 'pytest.ini').write_text('[pytest]\n')
        self.approved['profile']['required_files'] = {
            'source': ['src/a.py'], 'config': ['pytest.ini']}
        bundle = self.build()
        paths = [item['path'] for item in bundle['manifest']['files']]
        self.assertEqual(paths.count('src/a.py'), 1)
        self.assertIn('pytest.ini', paths)

    def test_reserved_controller_namespace_rejected_before_pack(self):
        for path in ('_tower_remote_test_controller_v2.py', '_tower_remote_test_controller_v2/module.py',
                     'src/_TOWER_REMOTE_TEST_CONTROLLER_V2.py', 'src/_tower_remote_test_controller_v2/module.py'):
            with self.subTest(path=path):
                source = self.repo / path
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_text('BUSINESS_VERSION = True\n')
                self.approved['allowlists']['source'] = [path]
                self.selections['source'] = [path]
                with self.assertRaises(ValueError) as caught:
                    self.build()
                self.assertEqual(caught.exception.code, 'unsupported_environment')
                self.assertIn('保留', str(caught.exception))
                self.assertFalse((self.stage / 'source.zip').exists())

    def test_receiver_independently_rejects_reserved_namespace(self):
        bundle = self.build()
        source = next(item for item in bundle['manifest']['files'] if item['kind'] == 'source')
        source['path'] = '_tower_remote_test_controller_v2.py'
        profile = {**self.approved['profile'], 'allowlists': {
            **self.approved['allowlists'], 'source': ['_tower_remote_test_controller_v2.py']}}
        with self.assertRaises(ValueError) as caught:
            manifest_receive.verify_tree(self.stage, bundle['manifest'], profile)
        self.assertEqual(caught.exception.code, 'unsupported_environment')
        from tower_app.remote_test.manifest_paths import approved
        self.assertEqual(approved('tests/data/remote_test.json', 'fixture',
                                  self.approved['allowlists']), 'tests/data/remote_test.json')

    def test_public_remote_test_business_module_remains_supported(self):
        business = self.repo / 'remote_test.py'
        business.write_text('BUSINESS_VERSION = True\n')
        self.approved['allowlists']['source'] = ['remote_test.py']
        self.selections['source'] = ['remote_test.py']
        bundle = self.build()
        self.assertIn('remote_test.py', [item['path'] for item in bundle['manifest']['files']])

    def test_only_effective_pytest_configuration_is_required(self):
        (self.repo / 'pyproject.toml').write_text('[project]\nname="business"\n')
        (self.repo / 'setup.cfg').write_text('[tool:pytest]\naddopts=-ra\n')
        self.approved['allowlists']['config'].append('setup.cfg')
        self.selections['config'] = ['setup.cfg']
        bundle = self.build()
        self.assertEqual(bundle['manifest']['config_set'], ['setup.cfg'])
        self.assertNotIn('pyproject.toml', [item['path'] for item in bundle['manifest']['files']])
        self.selections['config'] = []
        with self.assertRaises(ValueError):
            self.build()
