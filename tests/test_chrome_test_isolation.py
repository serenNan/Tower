"""测试浏览器隔离：壳一律取自缓存的 Playwright headless shell，tower-test 拒绝直调日常 Chrome 的无头启动。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.coordination import heavy_gate as gate

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'tests' / 'tools'
SHOT = TOOLS / 'shot_cdp.mjs'
SHELL = TOOLS / 'playwright_shell.mjs'
LAYOUT = ROOT / 'tests' / 'test_mirror_nav_perf.py'
DAILY_CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
NODE = shutil.which('node')
FAKE_PLATFORM = 'mac-fixture'


def fake_shell(cache, revision, executable=True):
    """造一个只占位的壳文件，不下载、不执行。"""
    path = cache / f'chromium_headless_shell-{revision}' / f'chrome-headless-shell-{FAKE_PLATFORM}' / 'chrome-headless-shell'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\nexit 1\n')
    path.chmod(0o755 if executable else 0o644)
    return path


def resolve_shell(cache):
    """直接导入 resolveShell 测解析，不经过命令行、不依赖真实 npm 与平台架构。"""
    code = ('import {resolveShell} from ' + json.dumps(SHELL.as_uri()) + ';'
            'try{console.log(JSON.stringify(resolveShell(' + json.dumps(str(cache)) + ','
            + json.dumps(FAKE_PLATFORM) + ')))}'
            'catch(e){console.error(String(e.message||e));process.exit(1)}')
    return subprocess.run([NODE, '--input-type=module', '-e', code], capture_output=True, text=True, timeout=30)


@unittest.skipUnless(NODE, '需要 node')
class ShellResolveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache = Path(self.tmp.name) / 'ms-playwright'
        self.cache.mkdir()

    def test_picks_latest_revision_numerically(self):
        fake_shell(self.cache, 1223)
        newest = fake_shell(self.cache, 1234)
        fake_shell(self.cache, 999)
        got = resolve_shell(self.cache)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(json.loads(got.stdout)['shell'], str(newest))

    def test_skips_revision_without_executable(self):
        fake_shell(self.cache, 1234, executable=False)
        want = fake_shell(self.cache, 1230)
        got = resolve_shell(self.cache)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(json.loads(got.stdout)['shell'], str(want))

    def test_missing_shell_fails_without_falling_back_to_daily_chrome(self):
        got = resolve_shell(self.cache)
        self.assertNotEqual(got.returncode, 0)
        detail = got.stderr + got.stdout
        self.assertIn('headless', detail)
        self.assertNotIn('/Applications/Google Chrome.app', detail)


class NoHardcodedChromeTest(unittest.TestCase):
    def test_shot_tool_uses_cached_shell_and_keeps_its_contract(self):
        source = SHOT.read_text()
        for banned in ('/Applications/Google Chrome', 'remote-debugging-port', '--user-data-dir', '--headless=new'):
            self.assertNotIn(banned, source, banned)
        self.assertIn('playwright_shell', source)
        self.assertIn('viewport', source)
        for arg in ('process.argv.slice(2)', 'deviceScaleFactor', 'screenshot', 'waitForTimeout(3500)'):
            self.assertIn(arg, source, arg)

    def test_layout_test_shares_the_same_shell_resolution(self):
        source = LAYOUT.read_text()
        for banned in ('/Applications/Google Chrome', '_npx'):
            self.assertNotIn(banned, source, banned)
        self.assertIn('playwright_shell', source)

    def test_layout_reports_shell_resolution_timeout(self):
        sys.path.insert(0, str(ROOT))
        import tests.test_mirror_nav_perf as layout
        with mock.patch.object(layout.subprocess, 'run',
                               side_effect=subprocess.TimeoutExpired('node', 30)):
            with self.assertRaises(layout.ShellUnavailable) as caught:
                layout.cached_shell()
        self.assertIn('超时', str(caught.exception))

    def test_layout_reports_missing_shell_reason(self):
        sys.path.insert(0, str(ROOT))
        import tests.test_mirror_nav_perf as layout
        with mock.patch.object(layout.subprocess, 'run') as run:
            run.return_value = subprocess.CompletedProcess([], 1, '', '没找到缓存的 Playwright headless shell')
            with self.assertRaises(layout.ShellUnavailable) as caught:
                layout.cached_shell()
        self.assertIn('headless', str(caught.exception))


@unittest.skipUnless(NODE, '需要 node')
@unittest.skipIf(os.environ.get('TOWER_TEST_SKIP_HEAVY') == '1', 'TOWER_TEST_SKIP_HEAVY=1：跳过真浏览器')
class ShotToolRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.page = self.dir / 'fixture.html'
        self.page.write_text('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'
                             '<style>body{margin:0;background:#fff}i{display:block;height:40px;background:#123}</style>'
                             '<i></i>')
        self.png = self.dir / 'shot.png'

    def test_writes_png_and_reports_viewport(self):
        got = subprocess.run([NODE, str(SHOT), self.page.as_uri(), str(self.png), '390', '844'],
                             capture_output=True, text=True, timeout=180)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertIn('viewport 390x844', got.stdout)
        data = self.png.read_bytes()
        self.assertTrue(data.startswith(b'\x89PNG'))
        width = int.from_bytes(data[16:20], 'big')
        height = int.from_bytes(data[20:24], 'big')
        self.assertEqual((width, height), (780, 1688))

    def test_missing_shell_exits_nonzero(self):
        empty = self.dir / 'empty-cache'
        empty.mkdir()
        got = subprocess.run([NODE, str(SHOT), self.page.as_uri(), str(self.png), '390', '844'],
                             capture_output=True, text=True, timeout=60,
                             env=dict(os.environ, TOWER_PW_SHELL_CACHE=str(empty)))
        self.assertNotEqual(got.returncode, 0)
        self.assertIn('headless', got.stderr + got.stdout)
        self.assertFalse(self.png.exists())
        self.assertNotIn('ERR_UNSUPPORTED', got.stderr)
        self.assertNotIn('    at ', got.stderr)
        self.assertTrue(got.stderr.strip(), '缺壳要给出可读原因，不能只剩堆栈')

    def test_missing_playwright_module_is_reported_friendly(self):
        got = subprocess.run([NODE, str(SHOT), self.page.as_uri(), str(self.png), '390', '844'],
                             capture_output=True, text=True, timeout=60,
                             env=dict(os.environ, HOME=str(self.dir)))
        self.assertNotEqual(got.returncode, 0)
        detail = got.stderr + got.stdout
        self.assertIn('Playwright', detail)
        self.assertFalse(self.png.exists())


class GateHeadlessDenyTest(unittest.TestCase):
    def test_denies_daily_chrome_with_independent_headless(self):
        for flag in ('--headless', '--headless=new', '--headless=old'):
            with self.subTest(flag=flag):
                reason = gate.daily_chrome_headless([DAILY_CHROME, flag, 'about:blank'])
                self.assertIsNotNone(reason)
                self.assertIn('headless', reason)
                self.assertIn('专用', reason)

    def test_allows_daily_chrome_without_headless(self):
        self.assertIsNone(gate.daily_chrome_headless([DAILY_CHROME, '--new-window', 'about:blank']))
        self.assertIsNone(gate.daily_chrome_headless([DAILY_CHROME, '--log-level=--headless']))
        self.assertIsNone(gate.daily_chrome_headless([DAILY_CHROME, '--proxy-server=--headless']))

    def test_does_not_parse_shell_strings_or_other_browsers(self):
        for argv in (
                ['bash', '-c', DAILY_CHROME + ' --headless=new about:blank'],
                ['/bin/sh', '-c', 'exec ' + DAILY_CHROME + ' --headless'],
                ['/p/.playwright/chromium-1234/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing', '--headless'],
                ['/Applications/Chromium.app/Contents/MacOS/Chromium', '--headless'],
                ['node', 'x.mjs', '--headless'],
        ):
            with self.subTest(argv=argv):
                self.assertIsNone(gate.daily_chrome_headless(argv))

    def test_env_prefix_still_counts_as_direct_launch(self):
        for argv in (
                ['/usr/bin/env', DAILY_CHROME, '--headless=new', 'about:blank'],
                ['env', DAILY_CHROME, '--headless'],
                ['/usr/bin/env', 'FOO=1', DAILY_CHROME, '--headless=old'],
                ['env', 'A=1', 'B=2', 'C=', DAILY_CHROME, '--headless=new'],
        ):
            with self.subTest(argv=argv):
                self.assertIsNotNone(gate.daily_chrome_headless(argv))

    def test_env_prefix_does_not_misfire_on_normal_programs(self):
        for argv in (
                ['/usr/bin/env', 'python3', '-m', 'pytest', '--headless'],
                ['env', 'FOO=1', '/Applications/Chromium.app/Contents/MacOS/Chromium', '--headless'],
                ['env', 'FOO=1', DAILY_CHROME, '--new-window'],
                ['env', 'FOO=1', 'node', 'x.mjs', '--headless'],
        ):
            with self.subTest(argv=argv):
                self.assertIsNone(gate.daily_chrome_headless(argv))

    def test_main_refuses_before_queueing_or_spawning(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(gate, 'acquire') as acquire, \
                    mock.patch.object(gate, '_run') as run, \
                    mock.patch.object(gate, '_log') as log, \
                    mock.patch('sys.stderr') as err, \
                    mock.patch.dict(os.environ, TOWER_TEST_LOCK_DIR=tmp, TOWER_TEST_LOG=os.path.join(tmp, 't.log')):
                rc = gate.main(['--', DAILY_CHROME, '--headless=new', 'about:blank'])
        self.assertEqual(rc, 2)
        acquire.assert_not_called()
        run.assert_not_called()
        self.assertIn('专用', err.write.call_args_list[0][0][0])
        self.assertNotIn('about:blank', ''.join(str(c) for c in log.call_args_list))

    def test_other_commands_keep_running(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.dict(os.environ, TOWER_TEST_LOCK_DIR=tmp.name,
                             TOWER_TEST_MODE_FILE=tmp.name + '/mode', TOWER_TEST_LOG=tmp.name + '/t.log',
                             TOWER_TEST_HUB='personal', TOWER_TASKS_FILE=tmp.name + '/tasks.json'):
            self.assertEqual(gate.main([sys.executable, '-c', 'import sys; sys.exit(7)']), 7)


if __name__ == '__main__':
    unittest.main()
