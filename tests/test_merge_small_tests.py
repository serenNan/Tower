"""自动合并的测试选择及结果解析，不启动真实pytest。"""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

SD = Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'
sys.path.insert(0, str(SD))
sys.path.insert(0, str(SD.parents[1]))
import tower_plugins.hub.closeout.merge_small_tests as runner

PYTEST = [sys.executable, '-m', 'pytest', '-n', '2', '-q']


class RelatedTestsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def put(self, name, text=''):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def test_selects_changed_and_stem_tests_and_skips_deleted(self):
        for path in ('tests/test_extra.py', 'tests/test_app_fast.py', 'tests/nested/test_app_more.py', 'tests/test_other.py'):
            self.put(path)
        entries = [('M', ['src/app.py']), ('A', ['tests/test_extra.py']), ('D', ['tests/test_removed.py'])]
        self.assertEqual(runner.selected(self.root, entries),
                         ['tests/nested/test_app_more.py', 'tests/test_app_fast.py', 'tests/test_extra.py'])

    def test_default_is_unittest_and_config_selects_pytest(self):
        files = ['tests/test_app.py']
        self.assertEqual(runner.command(self.root, files), [sys.executable, '-m', 'unittest', *files])
        for name, content in (('pytest.ini', ''), ('pyproject.toml', '[tool.pytest.ini_options]'),
                              ('setup.cfg', '[tool:pytest]'), ('tox.ini', '[pytest]')):
            with self.subTest(config=name):
                self.put(name, content)
                with mock.patch.object(runner, 'installed', return_value={'pytest', 'xdist'}):
                    self.assertEqual(runner.command(self.root, files), PYTEST + files)
                (self.root / name).unlink()

    def test_pytest_style_files_select_pytest_without_config(self):
        self.enterContext(mock.patch.object(runner, 'installed', return_value={'pytest', 'xdist'}))
        pytest_cmd = lambda files: PYTEST + files
        self.put('tests/test_fn.py', 'def test_a():\n    assert True\n')
        self.put('tests/test_imp.py', 'import pytest\n')
        self.put('tests/test_ut.py', 'import unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n')
        self.put('tests/test_ut_fn.py', 'import unittest\n\ndef test_helper():\n    pass\n')
        for files, expected in ((['tests/test_fn.py'], pytest_cmd), (['tests/test_imp.py'], pytest_cmd),
                                (['tests/test_ut.py'], None), (['tests/test_ut_fn.py'], None),
                                (['tests/test_ut.py', 'tests/test_fn.py'], pytest_cmd)):
            with self.subTest(files=files):
                want = expected(files) if expected else [sys.executable, '-m', 'unittest', *files]
                self.assertEqual(runner.command(self.root, files), want)

    def venv(self):
        """项目自带的运行环境：用本机 python 顶替，能认出是从哪条路径起的。"""
        own = self.root / '.venv/bin/python'
        own.parent.mkdir(parents=True)
        own.write_text(f'#!/bin/sh\nexport FROM_VENV=1\nexec {sys.executable} "$@"\n')
        own.chmod(0o755)
        return str(own)

    def test_project_environment_runs_its_own_tests(self):
        """当天三次合并都卡在这：项目的 pytest 装在自己的 .venv 里，系统里没有。"""
        own = self.venv()
        self.assertEqual(runner.command(self.root, ['tests/test_app.py']), [own, '-m', 'unittest', 'tests/test_app.py'])
        self.put('pytest.ini')
        with mock.patch.object(runner, 'installed', return_value={'pytest', 'xdist'}):
            self.assertEqual(runner.command(self.root, ['tests/test_app.py']), [own, *PYTEST[1:], 'tests/test_app.py'])
        with mock.patch.object(runner, 'installed', return_value={'pytest'}):  # 没装并行插件就串行跑，不带认不得的参数
            self.assertEqual(runner.command(self.root, ['tests/test_app.py']), [own, '-m', 'pytest', '-q', 'tests/test_app.py'])

    def test_project_environment_is_really_started(self):
        self.venv()
        self.put('app.py')
        self.put('tests/test_app.py', 'import os, shutil, unittest\n\nclass T(unittest.TestCase):\n    def test_a(self):\n'
                 '        self.assertEqual(os.environ["FROM_VENV"], "1")\n        self.assertIn(".venv/bin", shutil.which("python"))\n')
        self.assertEqual(runner.run(self.root, [('M', ['app.py'])]), 1)

    def test_missing_pytest_says_what_to_do(self):
        self.put('app.py')
        self.put('tests/test_app.py', 'import pytest\n')
        with mock.patch.object(runner, 'installed', return_value=set()), self.assertRaisesRegex(RuntimeError, 'pytest.*没装'):
            runner.run(self.root, [('M', ['app.py'])])

    def test_installed_asks_the_interpreter(self):
        self.assertEqual(runner.installed(sys.executable, self.root, 'json', 'no_such_module_x'), {'json'})

    def test_unittest_counts_and_failures(self):
        self.assertEqual(runner.results('Ran 12 tests in 0.1s\nOK (skipped=2)'), (10, [], True))
        self.assertEqual(runner.results('FAIL: test_a (test_app.AppTest)\nRan 1 test in 0.1s'),
                         (1, ['test_a (test_app.AppTest)'], True))

    def test_pytest_counts_and_failures(self):
        self.assertEqual(runner.results('\x1b[32m3 passed, 1 skipped\x1b[0m', True), (3, [], True))
        self.assertEqual(runner.results('FAILED tests/test_app.py::test_bad\n1 failed', True),
                         (0, ['tests/test_app.py::test_bad'], True))

    def test_source_without_tests_is_rejected_but_docs_can_have_zero(self):
        with self.assertRaisesRegex(RuntimeError, '没有找到'):
            runner.run(self.root, [('M', ['app.py'])])
        self.assertEqual(runner.run(self.root, [('M', ['README.md'])]), 0)

    def test_success_command_does_not_write_bytecode(self):
        self.put('tests/test_app.py')
        with mock.patch.object(runner.subprocess, 'run', return_value=mock.Mock(
                returncode=0, stdout='', stderr='Ran 1 test in 0.01s\nOK')) as run:
            self.assertEqual(runner.run(self.root, [('M', ['app.py'])]), 1)
        self.assertEqual(run.call_args.kwargs['env']['PYTHONDONTWRITEBYTECODE'], '1')

    def test_failure_reports_test_identifier(self):
        self.put('tests/test_app.py')
        with mock.patch.object(runner.subprocess, 'run', return_value=mock.Mock(
                returncode=1, stdout='', stderr='ERROR: test_bad (test_app.AppTest)\nRan 1 test in 0.1s')):
            with self.assertRaisesRegex(RuntimeError, 'test_bad'):
                runner.run(self.root, [('M', ['app.py'])])

    def test_zero_tests_is_not_reported_as_validation(self):
        self.put('tests/test_app.py')
        with mock.patch.object(runner.subprocess, 'run', return_value=mock.Mock(
                returncode=0, stdout='', stderr='Ran 0 tests in 0.01s\nOK')):
            with self.assertRaises(RuntimeError):
                runner.run(self.root, [('M', ['app.py'])])


    def test_all_skipped_tests_do_not_validate_source_change(self):
        self.put('tests/test_app.py')
        with mock.patch.object(runner.subprocess, 'run', return_value=mock.Mock(
                returncode=0, stdout='', stderr='Ran 1 test in 0.01s\nOK (skipped=1)')):
            with self.assertRaises(RuntimeError):
                runner.run(self.root, [('M', ['app.py'])])


class LightOkRunTest(unittest.TestCase):
    """--light-ok 下原生壳/文档不要求同名测试；开关关时仍报错。"""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.entries = [('M', ['ios/TowerMirror/X.swift'])]

    def test_light_shell_needs_no_named_test_with_switch_on(self):
        self.assertEqual(runner.run(self.root, self.entries, light_ok=True), 0)
        self.assertEqual(runner.selected(self.root, self.entries, light_ok=True), [])

    def test_light_shell_without_test_fails_with_switch_off(self):
        with self.assertRaisesRegex(RuntimeError, '没有找到'):
            runner.run(self.root, self.entries)


if __name__ == '__main__':
    unittest.main()
