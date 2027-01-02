import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tower_app.remote_test import reporting


@unittest.skipUnless(importlib.util.find_spec('pytest'), 'pytest interpreter required')
class EntryTests(unittest.TestCase):
    def test_plugin_namespace_does_not_replace_tested_packages(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            package = root / 'controller' / 'remote_test'
            shutil.copytree(Path(__file__).resolve().parents[1] / 'tower_app' / 'remote_test', package,
                            ignore=shutil.ignore_patterns('__pycache__'))
            source = root / 'source'
            source.mkdir()
            for name in ('remote_test', 'tower_app'):
                (source / name).mkdir()
                (source / name / '__init__.py').write_text('VALUE = "dirty-business-source"')
            (source / 'test_bytes.py').write_text(
                'import remote_test, tower_app\ndef test_bytes():\n'
                ' assert remote_test.VALUE == tower_app.VALUE == "dirty-business-source"\n')
            env = {**os.environ, 'PYTHONPATH': str(package.parent),
                   'PYTEST_DISABLE_PLUGIN_AUTOLOAD': '1', 'PYTEST_ADDOPTS': '',
                   'TOWER_REMOTE_TEST_REPORT': str(root / 'report.json'),
                   'TOWER_REMOTE_TEST_REQUEST_ID': 'entry', 'TOWER_REMOTE_TEST_TARGET': 'test_bytes.py'}
            result = subprocess.run([sys.executable, '-P', '-s', str(package / 'pytest_entry.py'),
                                     '-q', 'test_bytes.py'], cwd=source, env=env,
                                    text=True, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr[-1000:] + result.stdout[-1000:])
            report = json.loads((root / 'report.json').read_text())
            self.assertEqual(reporting.classify(report, 0)['code'], 'passed')
