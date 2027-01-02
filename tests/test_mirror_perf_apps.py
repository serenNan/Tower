"""机器状态：应用归类、Chrome 调查、飞书/Chrome 告警、关自动化浏览器（全 mock，不碰真实进程）。"""
import json
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_plugins.machine.mirror_perf_actions as act
import tower_plugins.machine.mirror_perf_apps as apps
from tower_plugins.machine.mirror_perf_alerts import detect_alerts

G = 1024 ** 3
UUID = '47e51fd1-f005-423c-9842-47f91973f8cd'
MAIN = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
HELPER = '/Applications/Google Chrome.app/Contents/Frameworks/F/Helpers/Google Chrome Helper (Renderer).app/Contents/MacOS/Google Chrome Helper (Renderer) --type=renderer'
AGENT = MAIN + f' --user-data-dir=/private/tmp/claude-501/-Users-x-proj/{UUID}/scratchpad/chrome-yml --remote-debugging-port=9333 about:blank'
PIPE_AGENT = MAIN + ' --user-data-dir=/Users/u/.local/share/app-profile/work --remote-debugging-pipe'
TEST = '/p/.playwright/chromium-1223/chrome-mac-arm64/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing --no-sandbox'
SCRIPT = f'/usr/bin/python3 /private/tmp/claude-501/-Users-x-proj/{UUID}/scratchpad/open_yh.py'


class AppsTests(unittest.TestCase):
    def test_app_name_groups_helpers_by_app(self):
        self.assertEqual(apps.app_name(HELPER), 'Chrome')
        self.assertEqual(apps.app_name('/Applications/Lark.app/Contents/Frameworks/Lark Helper (Renderer).app/x'), '飞书')
        self.assertEqual(apps.app_name('/System/Library/Frameworks/WebKit.framework/XPCServices/com.apple.WebKit.WebContent.xpc/x'), 'WebKit 网页进程')
        self.assertEqual(apps.app_name('/Applications/WeChat.app/Contents/MacOS/WeChat'), '微信')
        self.assertIsNone(apps.app_name('/usr/bin/python3 x.py'))

    def test_browser_root_and_kind(self):
        self.assertTrue(apps.is_browser_root(MAIN))
        self.assertFalse(apps.is_browser_root(HELPER))
        self.assertFalse(apps.is_browser_root(MAIN + ' Helper'))
        self.assertFalse(apps.is_browser_root('/usr/bin/python3 x.py ' + MAIN))
        self.assertFalse(apps.is_browser_root('/x/Helpers/chrome_crashpad_handler --database=/Library/Google/Chrome'))
        self.assertEqual(apps.chrome_kind(MAIN), 'main')
        self.assertEqual(apps.chrome_kind(MAIN + ' --user-data-dir=/Users/u/MyProfile'), 'profile')
        self.assertEqual(apps.chrome_kind(AGENT), 'agent')
        self.assertEqual(apps.chrome_kind(MAIN + ' --user-data-dir=/var/folders/ab/playwright_profile'), 'agent')
        self.assertEqual(apps.chrome_kind(TEST), 'test')
        self.assertEqual(apps.chrome_kind(MAIN + ' --remote-debugging-pipe'), 'agent')
        beta = '/Applications/Google Chrome Beta.app/Contents/MacOS/Google Chrome Beta'
        self.assertTrue(apps.is_browser_root(beta + ' --user-data-dir=/Users/u/.local/share/app-profile/chrome'))
        self.assertFalse(apps.is_browser_root(HELPER.replace('Google Chrome', 'Google Chrome Beta')))
        self.assertFalse(apps.is_browser_root(beta + ' Helper'))
        self.assertEqual(apps.chrome_kind(beta + ' --user-data-dir=/Users/u/.local/share/app-profile/chrome'), 'profile')

    def test_chrome_rows_family_memory_owner_and_order(self):
        tree = {10: (1, 6400), 11: (10, 6400), 12: (10, 6400), 20: (1, 9940), 21: (20, 9940),
                30: (31, 9400), 31: (1, 9400), 32: (30, 9400)}
        args = {10: MAIN, 11: HELPER, 12: HELPER, 20: AGENT, 21: HELPER, 31: SCRIPT, 30: TEST, 32: HELPER}
        mem = {10: G, 11: 2 * G, 12: G, 20: 100, 21: 200, 30: 10, 31: 5, 32: 20}
        rows = apps.chrome_rows(tree, args, mem, {UUID: '#17 卯方示'})
        self.assertEqual([r['kind'] for r in rows], ['main', 'agent', 'test'])
        self.assertEqual((rows[0]['count'], rows[0]['memory'], rows[0]['owner']), (3, 4 * G, ''))
        self.assertEqual((rows[1]['memory'], rows[1]['owner'], rows[1]['started']), (300, '#17 卯方示', 9940))
        self.assertEqual((rows[2]['count'], rows[2]['owner']), (2, '#17 卯方示'))  # 归属来自父进程链上的脚本
        self.assertEqual(apps.chrome_rows(tree, args, mem, {})[2]['owner'], UUID[:8])

    def test_pytest_family(self):
        tree = {50: (1, 9), 51: (50, 9), 52: (51, 9), 53: (51, 9), 60: (1, 9)}
        args = {50: 'zsh -c python -m pytest -n 8', 51: 'python -m pytest -n 8', 52: 'python -c exec', 53: 'python -c exec', 60: HELPER}
        totals = apps.pytest_totals(tree, args, {51: 1, 52: 2 * G, 53: 2 * G})
        self.assertEqual(totals[51], 4 * G + 1)

    def test_parse_args_and_task_labels(self):
        args, tree, waiting = apps.parse_args(' 5 1 1-02:03:04 S+   /b/python3 -m pytest  x\n 6 5    00:09 U zsh\nbad\n', 100000)
        self.assertEqual(args, {5: '/b/python3 -m pytest  x', 6: 'zsh'})
        self.assertEqual((tree, waiting), ({5: (1, 100000 - 93784), 6: (5, 99991)}, {6}))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'tasks.json'
            path.write_text('{"tasks":[{"id":"17","title":"卯方示","session":"%s"},{"id":"1"}]}' % UUID)
            with mock.patch.dict(os.environ, {'TOWER_TASKS_FILE': str(path)}):
                self.assertEqual(apps.task_labels(), {UUID: '#17 卯方示'})
            with mock.patch.dict(os.environ, {'TOWER_TASKS_FILE': str(path) + '.missing'}):
                self.assertEqual(apps.task_labels(), {})


class AlertTests(unittest.TestCase):
    def kinds(self, **app):
        return [a['kind'] for a in detect_alerts([], {}, {}, None, None, app)]

    def test_lark_4g_and_chrome_8g_boundaries(self):
        self.assertEqual(self.kinds(**{'飞书': 4 * G - 1, 'Chrome': 8 * G - 1}), [])
        self.assertEqual(self.kinds(**{'飞书': 4 * G, 'Chrome': 8 * G}), ['chrome', 'lark'])

    def test_pytest_alert_uses_family_total(self):
        procs = [{'pid': 51, 'name': 'Python', 'rss': 1024}]
        alert = detect_alerts(procs, {51: 'python -m pytest -n 8'}, {51: 1024}, None, {51: 5 * G})[0]
        self.assertEqual((alert['kind'], alert['memory']), ('pytest_high_n', 5 * G))
        self.assertIn('5.0G', alert['text'])


class CloseTests(unittest.TestCase):
    def setUp(self):
        for target in ('_log', '_trigger_refresh'):
            patcher = mock.patch.object(act, target)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (('wait_gone', {}), ('identity_error', '')):  # 假 pid 不去问真系统
            patcher = mock.patch.object(act.verify, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def close(self, uid, args):
        snapshot = {77751: args} if uid == os.getuid() else {}
        with mock.patch.object(act, '_ps_query', side_effect=[str(uid), args]), \
                mock.patch.object(act, '_user_procs', return_value=snapshot), \
                mock.patch.object(act.os, 'kill') as kill:
            code, body = act.post({'action': 'chrome_close', 'pid': 77751})
        return code, body, kill

    def test_closes_any_browser_root_but_nothing_else(self):
        for args in (MAIN, AGENT, TEST):
            code, _, kill = self.close(os.getuid(), args)
            self.assertEqual(code, 200)
            kill.assert_called_once_with(77751, signal.SIGTERM)
        for uid, args, want in ((os.getuid(), HELPER, 400),
                                (os.getuid(), SCRIPT, 400), (os.getuid() + 1, AGENT, 403)):
            code, _, kill = self.close(uid, args)
            self.assertEqual(code, want)
            kill.assert_not_called()
        self.assertEqual(act.post({'action': 'chrome_close', 'pid': True})[0], 400)

    def restart(self, args, left=None, later=()):
        """later：关掉后每次列进程看到的 {pid: 命令行}。"""
        states = [{77751: args, 90: PIPE_AGENT}, *later]
        with mock.patch.object(act, '_ps_query', side_effect=[str(os.getuid()), args]), \
                mock.patch.object(act, '_user_procs', side_effect=lambda: states.pop(0) if len(states) > 1 else states[0]), \
                mock.patch.object(act.mirror_perf, 'family_memory', return_value=4.2 * G), \
                mock.patch.object(act.verify, 'wait_gone', return_value=left or {}), \
                mock.patch.object(act.verify, 'family_memory', return_value=G), \
                mock.patch.object(act.smart_actions.time, 'sleep'), \
                mock.patch.object(act.smart_actions.subprocess, 'run', return_value=mock.Mock(returncode=0, stderr='')) as run, \
                mock.patch.object(act.os, 'kill') as kill:
            code, body = act.post({'action': 'chrome_restart', 'pid': 77751, 'started': 5})
        return code, json.loads(body), kill, [call.args[0] for call in run.call_args_list]

    def test_daily_chrome_restarts_as_its_own_instance(self):
        code, body, kill, opened = self.restart(MAIN, later=[{90: PIPE_AGENT}, {90: PIPE_AGENT, 78000: MAIN}])
        self.assertEqual((code, body['message']), (200, '你的 Chrome 4.2G → 1.0G（刚启动，用着会涨一些）'))
        kill.assert_called_once_with(77751, signal.SIGTERM)
        # 另一个自动化 Chrome 还开着，必须另起实例，否则只会把它叫到前面
        self.assertEqual(opened, [['open', '-g', '-n', '-a', '/Applications/Google Chrome.app']])

    def test_other_chrome_instances_do_not_count_as_the_daily_one(self):
        code, body, *_ = self.restart(MAIN, later=[{90: PIPE_AGENT}, {90: PIPE_AGENT, 91: AGENT, 92: HELPER}])
        self.assertEqual((code, body['ok']), (500, False))
        self.assertIn('没能重新打开', body['error'])

    def test_only_daily_chrome_restarts_and_only_after_it_exited(self):
        code, body, kill, opened = self.restart(AGENT)
        self.assertEqual((code, body['ok'], opened), (400, False, []))
        kill.assert_not_called()
        profile_beta = '/Applications/Google Chrome Beta.app/Contents/MacOS/Google Chrome Beta --user-data-dir=/Users/u/.local/share/app-profile/chrome'
        code, body, kill, opened = self.restart(profile_beta)
        self.assertEqual((code, body['ok'], opened), (400, False, []))
        kill.assert_not_called()
        code, body, _, opened = self.restart(MAIN, left={77751: 'S'})
        self.assertEqual((code, body['ok'], opened), (409, False, []))
        self.assertIn('没退出', body['error'])

    def test_reused_pid_or_session_browser_is_left_alone(self):
        for action in ('chrome_close', 'chrome_restart'):
            with mock.patch.object(act, '_ps_query', side_effect=[str(os.getuid()), MAIN]), \
                    mock.patch.object(act, '_user_procs', return_value={77751: MAIN}), \
                    mock.patch.object(act.verify, 'identity_error', return_value='目标已经变了') as check, mock.patch.object(act.os, 'kill') as kill:
                code, body = act.post({'action': action, 'pid': 77751, 'started': 5})
            self.assertEqual((code, json.loads(body)['error']), (409, '没动：目标已经变了'))
            check.assert_called_once_with(77751, 5)
            kill.assert_not_called()


class SafeReopenTests(unittest.TestCase):
    """关日常 Chrome 前核对同一 .app 的无窗口自动化实例；进程列表与文件系统全 mock。"""

    def setUp(self):
        for target in ('_log', '_trigger_refresh'):
            patcher = mock.patch.object(act, target)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (('wait_gone', {}), ('identity_error', '')):  # 假 pid 不去问真系统
            patcher = mock.patch.object(act.verify, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def close(self, procs, uid=None, args=MAIN, pid=77751):
        uid = os.getuid() if uid is None else uid
        with mock.patch.object(act, '_ps_query', side_effect=[str(uid), args]), \
                mock.patch.object(act, '_user_procs', return_value=procs), \
                mock.patch.object(act.os, 'kill') as kill:
            code, body = act.post({'action': 'chrome_close', 'pid': pid})
        payload = body if isinstance(body, dict) else __import__('json').loads(body)
        return code, payload, kill

    def test_refuses_when_headless_instance_of_same_app_alive(self):
        procs = {77751: MAIN, 80001: MAIN + ' --headless=new --user-data-dir=/tmp/m-chrome-reopen/p-headless about:blank'}
        code, body, kill = self.close(procs)
        self.assertEqual(code, 409)
        self.assertFalse(body['ok'])
        self.assertNotIn('80001', body['error'])
        self.assertIn('打开日常 Chrome', body['error'])
        kill.assert_not_called()

    def test_refuses_for_both_headless_spellings(self):
        """--headless 与 --headless=new / --headless=old 都算；独立参数才算。"""
        for headless in ('--headless', '--headless=new', '--headless=old'):
            code, body, kill = self.close({77751: MAIN, 80002: MAIN + ' ' + headless + ' about:blank'})
            self.assertEqual(code, 409, headless)
            kill.assert_not_called()

    def test_debug_port_or_temp_profile_alone_does_not_block(self):
        """不再因调试端口、临时资料夹推断无窗口：只有这些不算冲突。"""
        for other in (MAIN + ' --remote-debugging-port=9222 about:blank',
                      MAIN + ' --user-data-dir=/private/tmp/probe --new-window about:blank'):
            code, body, kill = self.close({77751: MAIN, 91000: other})
            self.assertEqual(code, 200, other)
            kill.assert_called_once_with(77751, signal.SIGTERM)

    def test_daily_target_with_debug_flags_is_still_protected(self):
        """目标本身带调试参数时仍当日常 Chrome 保护，不跳过核对。"""
        code, body, kill = self.close({77751: MAIN + ' --remote-debugging-port=9222'}, args=MAIN + ' --remote-debugging-port=9222')
        self.assertEqual(code, 200)
        kill.assert_called_once_with(77751, signal.SIGTERM)
        # 且这时别的 headless 依然能拦住它
        code, body, kill = self.close({77751: MAIN + ' --remote-debugging-port=9222', 80005: MAIN + ' --headless=new'},
                                      args=MAIN + ' --remote-debugging-port=9222')
        self.assertEqual(code, 409)
        kill.assert_not_called()

    def test_headless_substring_in_url_or_arg_value_is_not_headless(self):
        """网址/参数值里出现 --headless 字样不算独立参数。"""
        for other in (MAIN + ' --new-window http://x/?q=--headless',
                      MAIN + ' --user-data-dir=/tmp/dash--headlessdir --new-window about:blank',
                      MAIN + ' --app=http://x/--headless=1'):
            code, _, kill = self.close({77751: MAIN, 92000: other})
            self.assertEqual(code, 200, other)
            kill.assert_called_once_with(77751, signal.SIGTERM)

    def test_other_app_headless_does_not_block(self):
        for other in ('/Applications/Chromium.app/Contents/MacOS/Chromium --headless=new',
                      '/p/.playwright/chromium-1223/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing --headless=new --no-sandbox'):
            code, _, kill = self.close({77751: MAIN, 93000: other})
            self.assertEqual(code, 200, other)
            kill.assert_called_once_with(77751, signal.SIGTERM)

    def test_closes_when_no_conflict(self):
        procs = {77751: MAIN, 77752: HELPER, 77753: '/usr/bin/python3 unrelated.py'}
        code, body, kill = self.close(procs)
        self.assertEqual(code, 200)
        self.assertTrue(body['ok'])
        kill.assert_called_once_with(77751, signal.SIGTERM)

    def test_other_users_do_not_block(self):
        """_user_procs 已按 uid 过滤；列表里只剩自己的进程，不会把自己拦下。"""
        procs = {77751: MAIN}
        with mock.patch.object(act, '_ps_query', side_effect=[str(os.getuid()), MAIN]), \
                mock.patch.object(act, '_user_procs', return_value=procs), \
                mock.patch.object(act.os, 'kill') as kill:
            code, _ = act.post({'action': 'chrome_close', 'pid': 77751})
        self.assertEqual(code, 200)
        kill.assert_called_once_with(77751, signal.SIGTERM)

    def test_conservative_refusal_when_process_list_unreadable(self):
        for exc in (OSError('ps failed'), ValueError('empty'), __import__('subprocess').SubprocessError('timeout')):
            with mock.patch.object(act, '_ps_query', side_effect=[str(os.getuid()), MAIN]), \
                    mock.patch.object(act, '_user_procs', side_effect=exc), \
                    mock.patch.object(act.os, 'kill') as kill:
                code, body = act.post({'action': 'chrome_close', 'pid': 77751})
            self.assertEqual(code, 503, repr(exc))
            self.assertIn('无法核对', json.loads(body)['error'])
            kill.assert_not_called()

    def test_automation_instance_still_closable_per_row(self):
        """关 headless 目标本身不做冲突核对（原行为）；带调试参数的日常目标仍核对。"""
        headless = MAIN + ' --headless=new'
        with mock.patch.object(act, '_ps_query', side_effect=[str(os.getuid()), headless]), \
                mock.patch.object(act, '_user_procs', return_value={77751: headless}) as procs, \
                mock.patch.object(act.os, 'kill') as kill:
            code, body = act.post({'action': 'chrome_close', 'pid': 77751})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)['ok'])
        kill.assert_called_once_with(77751, signal.SIGTERM)
        procs.assert_called_once()

        with mock.patch.object(act, '_ps_query', side_effect=[str(os.getuid()), AGENT]), \
                mock.patch.object(act, '_user_procs', return_value={77751: AGENT}) as procs, \
                mock.patch.object(act.os, 'kill') as kill:
            code, _ = act.post({'action': 'chrome_close', 'pid': 77751})
        self.assertEqual(code, 200)
        kill.assert_called_once_with(77751, signal.SIGTERM)
        procs.assert_called_once()

    def test_refuses_when_target_disappeared_from_snapshot(self):
        """发信号前用完整快照确认目标仍在；快照里没有它就不发信号。"""
        with mock.patch.object(act, '_ps_query', side_effect=[str(os.getuid()), MAIN]), \
                mock.patch.object(act, '_user_procs', return_value={99999: MAIN}), \
                mock.patch.object(act.os, 'kill') as kill:
            code, body = act.post({'action': 'chrome_close', 'pid': 77751})
        self.assertEqual(code, 409)
        self.assertIn('状态已变', json.loads(body)['error'])
        kill.assert_not_called()

    def test_trailing_space_in_command_differs_only_by_whitespace(self):
        """快照行末尾多空格是 ps 对齐噪音，不该当成「目标已变」；两边 strip 后一致就放行。"""
        with mock.patch.object(act, '_ps_query', side_effect=[str(os.getuid()), MAIN]), \
                mock.patch.object(act, '_user_procs', return_value={77751: MAIN + '   '}), \
                mock.patch.object(act.os, 'kill') as kill:
            code, body = act.post({'action': 'chrome_close', 'pid': 77751})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)['ok'])
        kill.assert_called_once_with(77751, signal.SIGTERM)

    def test_refuses_when_snapshot_has_same_pid_other_command(self):
        """pid 被复用成别的进程时，命令行不一致也不发信号。"""
        with mock.patch.object(act, '_ps_query', side_effect=[str(os.getuid()), MAIN]), \
                mock.patch.object(act, '_user_procs', return_value={77751: '/usr/bin/python3 x.py'}), \
                mock.patch.object(act.os, 'kill') as kill:
            code, _ = act.post({'action': 'chrome_close', 'pid': 77751})
        self.assertEqual(code, 409)
        kill.assert_not_called()

    def test_app_root_handles_space_in_app_path(self):
        """应用路径含空格（如 Google Chrome.app 之外的自定义位置）也要剥对根。"""
        self.assertEqual(act._app_root('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'), '/Applications/Google Chrome.app')
        self.assertEqual(act._app_root('/Users/x/My Apps/Chromium.app/Contents/MacOS/Chromium'), '/Users/x/My Apps/Chromium.app')
        self.assertIsNone(act._app_root('/usr/bin/python3 x.py'))

    def test_user_process_list_filters_by_owner_and_keeps_long_command_lines(self):
        text = ('  100   501 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --headless=new '
                + '--user-data-dir=/tmp/very-long-profile-name ' * 20 + 'about:blank\n'
                '  200   502 /Applications/Google Chrome.app/Contents/MacOS/Google Chrome --headless=new\n'
                '  300   501 /usr/bin/python3 x.py\n'
                '  bad line\n')
        with mock.patch.object(act.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout=text)) as run:
            procs = act._user_procs()
        self.assertEqual(set(procs), {100, 300})
        self.assertIn('--headless=new', procs[100])
        self.assertIn('very-long-profile-name', procs[100])
        self.assertIn('-ww', run.call_args[0][0])

    def test_user_process_list_empty_or_failing_raises(self):
        for result in (mock.Mock(returncode=1, stdout='', stderr='denied'), mock.Mock(returncode=0, stdout='\n')):
            with mock.patch.object(act.subprocess, 'run', return_value=result):
                with self.assertRaises(ValueError):
                    act._user_procs()

    def test_chrome_open_uses_fixed_command_and_ignores_body(self):
        ok = mock.Mock(returncode=0, stdout='', stderr='')
        with mock.patch.object(act.subprocess, 'run', return_value=ok) as run:
            code, body = act.post({'action': 'chrome_open', 'path': '/tmp/evil',
                                   'args': ['--user-data-dir=/tmp/x'], 'pid': 1})
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)['ok'])
        self.assertIn('已请求', json.loads(body)['message'])
        self.assertEqual(list(run.call_args[0][0]),
                         ['/usr/bin/open', '-n', '/Applications/Google Chrome.app', '--args', '--new-window'])
        self.assertEqual(run.call_args[1]['timeout'], 5)

    def test_chrome_open_failure_reports_error(self):
        cases = ((mock.Mock(returncode=1, stdout='', stderr='LSOpenURLs failed'), None),
                 (None, OSError('open missing')),
                 (None, __import__('subprocess').TimeoutExpired('open', 5)))
        for result, exc in cases:
            kwargs = {'side_effect': exc} if exc else {'return_value': result}
            with mock.patch.object(act.subprocess, 'run', **kwargs):
                code, body = act.post({'action': 'chrome_open'})
            self.assertEqual(code, 500, repr(exc or result))
            self.assertFalse(json.loads(body)['ok'])


if __name__ == '__main__':
    unittest.main()
