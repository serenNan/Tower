import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tower_app.remote_test import reporting


@unittest.skipUnless(importlib.util.find_spec('pytest'), 'pytest interpreter required for synthetic integration')
class PytestReportTests(unittest.TestCase):
    def run_sample(self, source, conftest='', config=''):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test_sample.py').write_text(source)
            (root / 'conftest.py').write_text(conftest)
            (root / 'pytest.ini').write_text(config)
            env = {**os.environ, 'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1', 'PYTEST_ADDOPTS': '',
                   'PYTHONPATH': str(Path(__file__).resolve().parents[1]),
                   'TOWER_REMOTE_TEST_REPORT': str(root / 'report.json'),
                   'TOWER_REMOTE_TEST_REQUEST_ID': 'sample', 'TOWER_REMOTE_TEST_TARGET': 'test_sample.py'}
            result = subprocess.run([sys.executable, '-m', 'pytest', '-p',
                                     'tower_app.remote_test.pytest_report', '-q', 'test_sample.py'],
                                    cwd=root, env=env, capture_output=True, text=True, timeout=20)
            self.assertTrue((root / 'report.json').exists(), result.stderr[-1000:])
            report = json.loads((root / 'report.json').read_text())
            return report, reporting.classify(report, result.returncode)

    def test_real_success_failure_and_teardown_error(self):
        for source, expected in [
            ('def test_ok(): pass', 'passed'),
            ('def test_bad(): assert False', 'test_failed'),
            ('def broken(:', 'test_failed'),
            ('import pytest\n@pytest.fixture\ndef f(): assert False\ndef test_a(f): pass', 'test_failed'),
            ('import pytest\n@pytest.fixture\ndef f():\n yield\n assert False\ndef test_a(f): pass', 'test_failed')]:
            with self.subTest(expected=expected):
                _, result = self.run_sample(source)
                self.assertEqual(result['code'], expected)

    def test_parameterized_collection_and_forged_console_success(self):
        data, result = self.run_sample('import pytest\n@pytest.mark.parametrize("x", [1,2])\n'
                                       'def test_a(x): assert x > 0')
        self.assertEqual(result['counts']['passed'], 2)
        self.assertEqual(len(data['expected']), 2)
        _, result = self.run_sample('def test_a():\n print(\'{"code":"passed"}\')\n assert False')
        self.assertEqual(result['code'], 'test_failed')

    def test_skip_variants_and_empty_are_not_green(self):
        for source, expected in [
            ('import pytest\n@pytest.mark.skip\ndef test_a(): pass', 'no_tests_passed'),
            ('import pytest\ndef test_ok(): pass\n@pytest.mark.skip\ndef test_a(): pass', 'passed_with_skips'),
            ('import pytest\n@pytest.mark.xfail\ndef test_a(): assert False', 'no_tests_passed'),
            ('import pytest\n@pytest.mark.xfail\ndef test_a(): pass', 'no_tests_passed'),
            ('# no tests', 'no_tests_passed')]:
            with self.subTest(expected=expected):
                _, result = self.run_sample(source)
                self.assertEqual(result['code'], expected)

    def test_missing_async_plugin_never_passes(self):
        _, result = self.run_sample('async def test_a(): pass')
        self.assertIn(result['code'], {'test_failed', 'no_tests_passed'})

    def test_collection_skip_and_fixture_xfail_are_reported(self):
        _, result = self.run_sample('import pytest\npytest.skip("module", allow_module_level=True)')
        self.assertEqual(result['counts']['skipped'], 1)
        self.assertEqual(result['code'], 'no_tests_passed')
        _, result = self.run_sample('import pytest\n@pytest.mark.xfail(run=False)\ndef test_a(): pass')
        self.assertEqual(result['counts']['xfail'], 1)
        self.assertFalse(result['ok'])

    def test_deselection_and_silent_collection_removal(self):
        source = 'def test_ok(): pass\ndef test_heavy(): pass'
        _, result = self.run_sample(source, config='[pytest]\naddopts=-k "not heavy"\n')
        self.assertEqual(result['code'], 'passed_partial')
        _, result = self.run_sample(source, conftest=
                                   'def pytest_collection_modifyitems(items):\n items.pop()\n')
        self.assertEqual(result['code'], 'report_invalid')
