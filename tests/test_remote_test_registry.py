import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tower_app.remote_test import registry


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / 'repo'
        self.git('init', str(self.repo))
        self.git('-C', str(self.repo), '-c', 'user.name=x', '-c', 'user.email=x@y',
                 'commit', '--allow-empty', '-m', 'init')
        self.config = self.root / 'registry.json'
        self.project = {'project_id': 'tower', 'common_dir': str(self.repo / '.git'),
                        'allowed_worktree_parents': [str(self.root)],
                        'profile': {'profile_id': 'tower', 'revision': 1,
                                    'allowlists': {'test': ['tests'], 'source': ['src'],
                                                  'config': [], 'fixture': {}},
                                    'plugins': [], 'tools': {}, 'dependencies': {}}}
        self.save()

    def git(self, *args):
        return subprocess.check_output(['git', *args], stderr=subprocess.DEVNULL)

    def save(self):
        self.config.write_text(json.dumps({'schema': 1, 'projects': [self.project]}))

    def test_missing_repo_and_fake_rejected(self):
        for value in (None, '.', str(self.root)):
            with self.subTest(value=value), self.assertRaises(ValueError):
                registry.resolve(value, self.config)

    def test_real_worktree_and_nested_repo(self):
        worktree = self.root / 'dynamic' / '123' / 'repo'
        worktree.parent.mkdir(parents=True)
        self.git('-C', str(self.repo), 'worktree', 'add', '--detach', str(worktree))
        self.assertEqual(registry.resolve(str(worktree), self.config)['project_id'], 'tower')
        nested = self.repo / 'nested'
        self.git('init', str(nested))
        with self.assertRaises(ValueError):
            registry.resolve(str(nested), self.config)
        self.project['allowed_worktree_parents'] = [str(self.root / 'dynamic-prefix')]
        self.save()
        with self.assertRaises(ValueError):
            registry.resolve(str(worktree), self.config)

    def test_one_environment_belongs_to_one_project(self):
        other = {**self.project, 'project_id': 'other', 'common_dir': str(self.root / 'other')}
        broken = {**other, 'project_id': 'broken', 'profile': 'x', 'common_dir': str(self.root / 'broken')}
        self.config.write_text(json.dumps({'schema': 1, 'projects': [self.project, broken]}))
        self.assertEqual(registry.profile('tower', self.config)['profile_id'], 'tower')
        self.config.write_text(json.dumps({'schema': 1, 'projects': [self.project, other]}))
        for call in (lambda: registry.profile('other', self.config), lambda: registry.resolve(str(self.repo), self.config)):
            with self.assertRaises(registry.RegistryError) as caught:
                call()
            self.assertEqual(caught.exception.code, 'unsupported_environment')

    def test_profile_independently_approved_and_environment(self):
        self.assertEqual(registry.profile('tower', self.config)['profile_id'], 'tower')
        with self.assertRaises(ValueError):
            registry.profile('msk', self.config)
        with self.assertRaises(ValueError):
            registry.check_environment({'dependencies': {'not-installed': '1'}, 'tools': {},
                                        'plugins': []}, {}, {})
