"""有效pytest配置选择；不导入pytest或收集测试。"""
import tempfile
import unittest
from pathlib import Path

from tower_app.remote_test import pytest_config


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, text):
        (self.root / name).write_text(text)

    def test_unrelated_pyproject_does_not_shadow_setup_cfg(self):
        self.write('pyproject.toml', '[project]\nname="business"\n')
        self.write('setup.cfg', '[tool:pytest]\naddopts=-ra\n')
        self.assertEqual(pytest_config.select(self.root, files=['setup.cfg']), 'setup.cfg')

    def test_multiple_effective_configs_require_explicit_profile(self):
        self.write('pytest.ini', '')
        self.write('tox.ini', '[pytest]\naddopts=-ra\n')
        with self.assertRaises(ValueError) as caught:
            pytest_config.select(self.root, files=['pytest.ini', 'tox.ini'])
        self.assertEqual(caught.exception.code, 'unsupported_environment')
        self.assertEqual(pytest_config.select(self.root, {'pytest_config': 'tox.ini'},
                                            files=['tox.ini']), 'tox.ini')
        with self.assertRaises(ValueError):
            pytest_config.select(self.root, {'pytest_config': 'tox.ini'}, files=['pytest.ini'])

    def test_malformed_config_never_guesses_a_fallback(self):
        self.write('pyproject.toml', '[tool.pytest.ini_options\n')
        self.write('pytest.ini', '[pytest]\n')
        with self.assertRaises(ValueError) as caught:
            pytest_config.select(self.root, files=['pytest.ini'])
        self.assertEqual(caught.exception.code, 'unsupported_environment')
        self.write('pytest.ini', '[pytest\n')
        with self.assertRaises(ValueError):
            pytest_config.select(self.root, {'pytest_config': 'pytest.ini'}, files=['pytest.ini'])

    def test_no_effective_config_and_explicit_escape_rejected(self):
        self.write('pyproject.toml', '[project]\nname="business"\n')
        self.assertIsNone(pytest_config.select(self.root, files=[]))
        with self.assertRaises(ValueError):
            pytest_config.select(self.root, {'pytest_config': '../pytest.ini'}, files=['../pytest.ini'])

    def test_known_unsupported_pytest_configuration_never_becomes_empty(self):
        cases = {'.pytest.ini': '[pytest]\n', 'pytest.toml': '[pytest]\n',
                 '.pytest.toml': '[pytest]\n',
                 'pyproject.toml': '[tool.pytest]\naddopts = ["-ra"]\n'}
        for filename, content in cases.items():
            with self.subTest(filename=filename):
                self.write(filename, content)
                with self.assertRaises(ValueError) as caught:
                    pytest_config.select(self.root, files=[])
                self.assertEqual(caught.exception.code, 'unsupported_environment')
                self.assertIn('支持', str(caught.exception))
                (self.root / filename).unlink()
