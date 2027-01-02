"""面板上的 Windows 分担开关：全 mock，不连 Windows、不写真的审计日志。"""
import base64
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zlib
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.machine import mirror_perf_actions as act
from tower_plugins.remote_test import offload
from tower_plugins.remote_test import offload_apps as apps
from tower_plugins.remote_test import offload_memory as memory
from tower_plugins.remote_test.remote_test import __main__ as entry, policy
from tower_plugins.remote_test.remote_test.protocol import ProtocolError

OFF = {'gui_alive': True, 'enabled': False, 'cpu_percent': 80, 'active': None, 'descendants_unconfirmed': False}
ON = {**OFF, 'enabled': True}
GONE = {**OFF, 'gui_alive': False}


class SwitchTests(unittest.TestCase):
    def setUp(self):
        for name, value in (('_seen', {'state': 'loading'}), ('_reading', False), ('_turn', 0)):
            patcher = mock.patch.object(offload, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.enterContext(mock.patch.object(memory, 'latest', return_value={}))  # 内存单独测，这里不许真去读

    def click(self, action, statuses, enable=None, stop=None, launch='STARTED', slow=False, **extra):
        """statuses：每次查状态依次得到的结果，异常就抛出来。"""
        self.log, self.audit = [], []
        with mock.patch.object(offload.client, 'status', side_effect=list(statuses)), \
             mock.patch.object(offload.client, 'remote_enable', side_effect=enable) as self.enable, \
             mock.patch.object(offload.client, 'stop', side_effect=stop) as self.stop, \
             mock.patch.object(offload.subprocess, 'run', side_effect=subprocess.TimeoutExpired('winps', 15) if slow else [subprocess.CompletedProcess([], 0, launch, '')]) as self.launch, \
             mock.patch.object(offload.time, 'sleep'), \
             mock.patch.object(offload.grants, 'audit', side_effect=lambda event, **kw: self.audit.append((event, kw))), \
             mock.patch.object(act, '_log', side_effect=lambda run_id, msg: self.log.append(msg)), \
             mock.patch.object(act, '_trigger_refresh') as refresh:
            code, body = act.post({'action': action, **extra})
        refresh.assert_not_called()
        return code, json.loads(body)

    def test_open_asks_as_board_and_checks_afterwards(self):
        code, got = self.click('offload_on', [OFF, ON])
        self.assertEqual((code, got['ok']), (200, True))
        host, age, sha = self.enable.call_args.args
        self.assertEqual((host, len(sha)), ('board', 64))
        self.assertLess(age, 5)
        self.launch.assert_not_called()
        self.assertEqual([e for e, _ in self.audit], ['enable'])
        self.assertEqual(offload.view()['state'], 'on')

    def test_open_starts_the_windows_program_first(self):
        code, got = self.click('offload_on', [GONE, GONE, OFF, ON])
        self.assertEqual((code, got['ok']), (200, True))
        self.assertIn('--minimized', self.launch.call_args.kwargs['input'])

    def test_open_failures_say_why_and_never_enable(self):
        for statuses, launch, want in (([OSError('timed out')], '', '连不上'), ([GONE], 'NO_USER', '登录'), ([GONE], 'boom', '没启动')):
            with self.subTest(want):
                code, got = self.click('offload_on', statuses, launch=launch)
                self.assertEqual((code, got['ok']), (409, False))
                self.assertIn(want, got['error'])
                self.enable.assert_not_called()

    def test_open_while_last_test_is_stuck_is_not_success(self):
        stuck = {**OFF, 'descendants_unconfirmed': True}
        code, got = self.click('offload_on', [stuck])
        self.assertEqual((code, got['ok'], offload.view()['state']), (409, False, 'stuck'))
        self.enable.assert_not_called()
        code, got = self.click('offload_on', [OFF, {**stuck, 'enabled': True}])
        self.assertEqual((code, got['ok']), (409, False))
        self.assertTrue(offload.view()['enabled'])

    def test_open_timeout_is_settled_by_the_check(self):
        slow = subprocess.TimeoutExpired('winps', 5)
        for after, want in ((ON, (200, True)), (OFF, (500, False)), (slow, (409, False))):
            with self.subTest(want=want):
                code, got = self.click('offload_on', [OFF, after], enable=slow)
                self.assertEqual((code, got['ok']), want)
                self.assertEqual([e for e, _ in self.audit], ['enable'])

    def test_version_mismatch_is_not_called_offline(self):
        code, got = self.click('offload_on', [ProtocolError('unsupported_environment', 'x')])
        self.assertEqual((code, got['error'], offload.view()['state']), (409, offload.MISMATCH, 'mismatch'))

    def test_window_that_never_answers_is_reported(self):
        with mock.patch.object(offload, 'WINDOW_WAIT', 0):
            code, got = self.click('offload_on', [GONE])
        self.assertEqual((code, got['ok']), (409, False))
        self.assertIn('没反应', got['error'])
        self.assertIn('-ExecutionTimeLimit ([TimeSpan]::Zero)', offload.OPEN_WINDOW)  # 默认三天后会被结束
        self.assertNotIn('cmd.exe', offload.OPEN_WINDOW)  # 经批处理会在桌面留黑框

    def test_refused_or_unconfirmed_open_is_not_reported_as_done(self):
        code, got = self.click('offload_on', [OFF], enable=ProtocolError('manual_off_wins', 'x'))
        self.assertEqual((code, got['error']), (409, '刚刚才关掉，等几秒再点'))
        self.assertEqual([e for e, _ in self.audit], ['enable_denied'])
        code, got = self.click('offload_on', [OFF, OFF])
        self.assertEqual((code, got['ok']), (500, False))

    def test_close_trusts_the_check_not_the_reply(self):
        slow = subprocess.TimeoutExpired('winps', 5)
        for stop, after, want in ([lambda reason: {'stopped': True}], OFF, (200, True)), ([slow], OFF, (200, True)), ([slow], ON, (500, False)):
            with self.subTest(want=want):
                code, got = self.click('offload_off', [after], stop=stop[0] if callable(stop[0]) else stop)
                self.assertEqual((code, got['ok']), want)
        code, got = self.click('offload_off', [OSError('x')], stop=[slow])
        self.assertEqual((code, got['ok']), (409, False))

    def test_second_click_waits_for_the_first(self):
        with offload._acting:
            code, got = self.click('offload_on', [])
        self.assertEqual((code, got['ok']), (409, False))

    def test_limit_is_written_there_and_checked(self):
        code, got = self.click('offload_limit', [{**ON, 'cpu_percent': 50}], launch='LIMIT 50', limit=50)
        self.assertEqual((code, got['ok'], offload.view()['percent'], offload.view()['state']), (200, True, 50, 'on'))
        said = self.launch.call_args.kwargs['input']
        self.assertIn('cpu_percent=50)', said)
        self.assertIn(' -B ', said)  # 留下缓存文件，那边的程序下次就起不来
        self.enable.assert_not_called()  # 改上限不能顺手把分担打开
        self.assertEqual([e for e, _ in self.audit], ['limit'])

    def test_limit_that_did_not_stick_is_not_success(self):
        for after, want in ((ON, 500), (OSError('x'), 409)):
            code, got = self.click('offload_limit', [after], limit=50)
            self.assertEqual((code, got['ok']), (want, False))

    def test_limit_timeout_is_settled_by_the_check(self):
        for now, want in ((50, (200, True)), (80, (409, False))):
            code, got = self.click('offload_limit', [{**ON, 'cpu_percent': now}], slow=True, limit=50)
            self.assertEqual((code, got['ok']), want)
        self.assertIn('还没确认', got['error'])  # 迟到的那次可能还会生效，不能说没改成

    def test_only_the_three_levels_are_accepted(self):
        for bad in (100, 0, '50', 50.0, True, None, '1);evil('):
            code, got = self.click('offload_limit', [], limit=bad)
            self.assertEqual((code, got['ok']), (400, False), bad)
            self.launch.assert_not_called()

    def test_script_really_changes_only_the_limit(self):
        """把发过去的那段程序在本机真跑一遍，只换掉目录。"""
        with tempfile.TemporaryDirectory() as home:
            root = Path(home)
            (root / 'versions/v1').mkdir(parents=True)
            (root / 'versions/v1/remote_test').symlink_to(Path(policy.__file__).parent)
            (root / 'active-version.json').write_text('{"version": "v1"}')
            before = policy.update(root, enabled=True, cpu_percent=80)
            code = (offload.SET_LIMIT % 20).split("@'\n")[1].split("\n'@")[0]
            self.assertNotIn('"', code)  # 那边的命令行会把双引号吃掉
            code = code.replace(r"r'D:\Tools\AI-Tools\remote_test'", repr(home)).replace(r"r'\active", "'/active").replace(r"'\\versions\\'", "'/versions/'")
            code = code.replace('policy.update(', f'policy.update({home!r}, ')
            done = subprocess.run([sys.executable, '-I', '-B', '-c', code], capture_output=True, text=True)
            self.assertEqual(done.stdout.strip(), 'LIMIT 20', done.stderr)
            self.assertEqual(policy.read(root), {**before, 'cpu_percent': 20, 'revision': before['revision'] + 1})


class ViewTests(unittest.TestCase):
    setUp = SwitchTests.setUp
    def read(self, value):
        """后台线程改成当场跑，返回读完之后页面看到的。"""
        with mock.patch.object(offload.threading, 'Thread') as thread, \
             mock.patch.object(offload.client, 'status', side_effect=[value]):
            thread.side_effect = lambda target, args, **kw: mock.Mock(start=lambda: target(*args))
            first = offload.view()
            return first, offload.view()

    def test_page_never_waits_and_sees_result_next_time(self):
        busy = {**ON, 'active': {'test': 'webapp/tests/test_x.py::test_a', 'cpu_actual': 37}}
        for value, want in ((ON, 'on'), (OFF, 'off'), (GONE, 'closed'), ({**ON, 'descendants_unconfirmed': True}, 'stuck'),
                            (OSError('secret path'), 'offline'), (busy, 'on')):
            offload._seen = {'state': 'loading'}
            first, after = self.read(value)
            self.assertEqual((first['state'], after['state']), ('loading', want))
            self.assertNotIn('error', after)
        self.assertEqual((after['test'], after['cpu']), ('test_x.py', 37))

    def test_old_result_is_not_shown_as_current(self):
        offload._seen = {'state': 'on', 'at': 1000}
        with mock.patch.object(offload.threading, 'Thread'):
            self.assertEqual(offload.view(now=1005)['state'], 'on')
            self.assertEqual(offload.view(now=1100)['state'], 'loading')

    def test_read_started_before_a_click_does_not_overwrite_it(self):
        turn = offload._turn
        offload._keep({'state': 'on'})
        offload._keep({'state': 'off'}, turn)
        self.assertEqual(offload._seen['state'], 'on')

    def test_memory_goes_along_whatever_the_switch_says(self):
        memory.latest.return_value = {'memory': {'total': 16}, 'memory_age': 90}
        for value in (ON, GONE, ProtocolError('unsupported_environment', 'x')):
            offload._seen = {'state': 'loading'}
            for shown in self.read(value):
                self.assertEqual((shown['memory'], shown['memory_age']), ({'total': 16}, 90), value)

    def test_memory_is_left_alone_while_windows_is_unreachable(self):
        self.read(OSError('x'))
        memory.latest.reset_mock()
        self.assertEqual(offload.view()['state'], 'offline')
        memory.latest.assert_not_called()


class LatestTests(unittest.TestCase):
    GOT = {'total': 16, 'used': 10, 'tests': 2, 'voice': 3, 'apps': {'rows': []}}

    def setUp(self):
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'win.json'
        self.enterContext(mock.patch.dict(memory.os.environ, {'TOWER_WIN_MEMORY': str(self.file)}))
        self.clock = self.enterContext(mock.patch.object(memory.time, 'time', return_value=1000.0))
        self.err = self.enterContext(mock.patch('sys.stderr'))
        self.enterContext(mock.patch.multiple(memory, _last=None, _tried=0, _busy=False))
        self.thread = self.enterContext(mock.patch.object(memory.threading, 'Thread'))
        self.reading = self.enterContext(mock.patch.object(memory, 'read', return_value=(self.GOT, '')))

    def look(self, at):
        self.clock.return_value = at
        return memory.latest()

    def test_first_time_waits_without_blocking_then_shows(self):
        self.assertEqual(self.look(1000), {'memory_reading': True})
        self.assertEqual(self.look(1001), {'memory_reading': True})
        self.assertEqual(self.thread.call_count, 1)  # 一次只读一路
        memory._refresh()
        self.assertEqual(self.look(1002), {'memory': self.GOT})

    def test_old_reading_is_shown_at_once_with_its_age(self):
        self.look(1000), memory._refresh()
        self.assertEqual(self.look(1050), {'memory': self.GOT})  # 还新，后台换新的时不用催
        memory._refresh()
        self.assertEqual(self.look(1350), {'memory': self.GOT, 'memory_age': 300, 'memory_reading': True})
        self.assertEqual(self.look(1050 + 90000), {'memory_reading': True})  # 隔了一天多的不拿出来

    def test_restart_keeps_the_last_reading(self):
        self.look(1000), memory._refresh()
        memory._last, memory._tried = None, 0
        self.assertEqual(self.look(1120), {'memory': self.GOT, 'memory_age': 120, 'memory_reading': True})

    def test_broken_file_counts_as_never_read(self):
        for body in ('', '[1]', '{"total":1,"used":1,"tests":0,"voice":0,"at":null}', '{"total":1,"used":1,"tests":0,"at":999}'):
            memory._last, memory._busy = None, False
            self.file.write_text(body)
            self.assertEqual(self.look(1000), {'memory_reading': True}, body)

    def test_failure_says_so_keeps_the_old_one_and_stops_rushing(self):
        self.reading.return_value = (None, 'boom')
        self.look(1000), memory._refresh()
        self.assertEqual(self.look(1001), {'memory': None})
        self.assertIn('boom', ''.join(c.args[0] for c in self.err.write.call_args_list))

    def test_failure_after_a_good_reading_keeps_the_good_one(self):
        self.look(1000), memory._refresh()
        self.file.unlink()  # 不许靠存盘的那份补回来
        self.reading.return_value = (None, 'boom')
        self.look(1100), memory._refresh()
        self.assertEqual(self.look(1101), {'memory': self.GOT, 'memory_age': 101})

    def test_reading_shows_even_if_it_cannot_be_saved(self):
        with mock.patch.object(memory.safe_save, 'write', side_effect=OSError('disk full')):
            self.look(1000), memory._refresh()
        self.assertEqual(self.look(1001), {'memory': self.GOT})
        self.assertIn('disk full', ''.join(c.args[0] for c in self.err.write.call_args_list))

    def test_real_board_saves_without_any_setting(self):
        del memory.os.environ['TOWER_WIN_MEMORY']
        with mock.patch.object(memory.docs, 'main_repo', return_value=self.file.parent), mock.patch.object(memory.mirror_preview, 'active', return_value=False):
            self.look(1000), memory._refresh()
            memory._last, memory._tried = None, 0
            self.assertEqual(self.look(1120), {'memory': self.GOT, 'memory_age': 120, 'memory_reading': True})
        self.assertTrue((self.file.parent / '.local/win-memory.json').is_file())

    def test_preview_does_not_touch_the_real_file(self):
        del memory.os.environ['TOWER_WIN_MEMORY']
        with mock.patch.object(memory.mirror_preview, 'active', return_value=True), mock.patch.object(memory.safe_save, 'write') as write, \
             mock.patch.object(memory, '_load', return_value={'at': float('-inf')}):
            self.look(1000), memory._refresh()
        write.assert_not_called()


class MemoryTests(unittest.TestCase):
    RAW = {'total': 1000, 'free': 400, 'vm': 200, 'direct': 30, 'voice': 100, 'linux': ['Ubuntu'], 'kernel': 50, 'exact': True, 'programs': []}
    APPS = {'rows': [], 'small': {'count': 2, 'memory': 600}}

    def test_what_counts_as_tests(self):
        for change, want in (({}, 230), ({'linux': ['Ubuntu', 'Ubuntu2204']}, None), ({'linux': ['docker-desktop']}, 30),
                             ({'linux': [], 'vm': 0, 'direct': 0}, 0), ({'linux': None}, 30), ({'vm': 900}, 500)):
            self.assertEqual(memory.summary({**self.RAW, **change}), {'total': 1000, 'used': 600, 'tests': want, 'voice': 100, 'apps': self.APPS}, change)
        self.assertEqual(memory.summary({**self.RAW, 'voice': 5000}), {'total': 1000, 'used': 600, 'tests': 0, 'voice': 600, 'apps': self.APPS})  # 合起来不超过已用的

    def test_good_reply_is_read_past_other_output(self):
        said = 'noise\n' + json.dumps(self.RAW) + '\n'
        with mock.patch.object(memory.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, said, '')) as run:
            self.assertEqual(memory.read(), ({'total': 1000, 'used': 600, 'tests': 230, 'voice': 100, 'apps': self.APPS}, ''))
        self.assertIn('-n', run.call_args.args[0])
        self.assertNotIn('input', run.call_args.kwargs)  # 不走输入流：到得晚一点那边就收不到，还会挂着不退
        sent = run.call_args.args[0][-1]
        self.assertLess(len(sent), 6000)  # Windows 命令行最多八千来字
        asked = zlib.decompress(base64.b64decode(re.search(r"FromBase64String\('([^']+)'\)", sent)[1]), -15).decode()
        self.assertIn(r'''-notmatch 'launch\.py"?\s+"?(gui|status)\b' ''', asked)  # 分担窗口、面板自己来问状态的不算测试
        self.assertIn(r"'xiaohei-voice[\\/]win[\\/]serve\.py|tower-asr[\\/]voice_hear_serve\.py'", asked)  # 念字和听写；练声音、测速的脚本不算
        self.assertRegex(asked, r"Mark \(.*xiaohei-voice.*'voice'\n")
        self.assertRegex(asked, r"Mark \(.*remote_test.*notmatch.*'tests'\n")
        self.assertIn("direct = (Held 'tests'); voice = (Held 'voice');", asked)
        self.assertRegex(asked, r'(?s)do \{.*\$in\[\[int\]\$_\.ParentProcessId\].*\} while \(\$in\.Count -gt \$before\)')  # 子进程的子进程也算
        self.assertIn('wsl.exe -l --running', asked)  # 只看开着的，不把它叫醒
        self.assertEqual(asked.count('wsl.exe'), 1)
        self.assertRegex(asked, r"(?s)-eq 'voice' \} \| Group-Object ExecutablePath \|.*?Select-Object -First 1\n  \$top\.Own = .*WorkingSetSize\)\n\}")  # 模型文件按程序只补一次
        self.assertIn('exact = [bool]$own.Count', asked)
        back = asked[asked.index('$programs = @('):]
        self.assertNotIn('CommandLine', back)  # 命令行里可能有密码，只在那边认，不带回来
        self.assertEqual(re.findall(r'(\w+) = ', back[back.index('  @{'):back.index('\n})')]), ['kind', 'name', 'path', 'product', 'ids', 'count', 'size'])
        for spot in ('at + 80', "'<IIq', buf, at", '(116, 140, 164, 168, 172)', "-match '^vmmem') { $size = [long]$_.WorkingSetSize }"):
            self.assertIn(spot, asked)  # 在真机上和性能计数器对过的取数位置

    def test_less_exact_reading_leaves_a_trace(self):
        for exact in (True, False):
            said = json.dumps({**self.RAW, 'exact': exact})
            with mock.patch.object(memory.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, said, '')), redirect_stderr(StringIO()) as log:
                self.assertTrue(memory.read()[0])
            self.assertEqual('工作集' in log.getvalue(), not exact)

    def test_bad_replies_give_a_reason(self):
        for out in ('', '{"total": 1}', '{oops'):
            with mock.patch.object(memory.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, out, 'no')):
                got, why = memory.read()
            self.assertIsNone(got)
            self.assertTrue(why)


class AppsTests(unittest.TestCase):
    M = 1 << 20

    def one(self, name, size, path='', kind='', product='', count=1):
        return {'ids': [f'{size}:1'], 'name': name, 'path': path, 'kind': kind, 'product': product, 'count': count, 'size': size * self.M}

    def listing(self, programs, used=2000, linux=(), kernel=0):
        return apps.listing(programs, used * self.M, list(linux), kernel * self.M)

    def test_processes_of_one_program_are_added_up_biggest_first(self):
        got = self.listing([self.one('WXWork.exe', 200, r'D:\Tools\WXWork\WXWork.exe', count=5), self.one('python.exe', 900, r'D:\Tools\xiaohei-voice\p.exe', 'voice', 'Python'),
                            self.one('WXWorkWeb.exe', 100, r'D:\Tools\WXWork\5.0\WXWorkWeb.exe', count=8), self.one('uTools.exe', 20, r'C:\u\uTools.exe', product='uTools'),
                            self.one('x.exe', 5, r'C:\x\x.exe')], kernel=150)
        self.assertEqual([(r['name'], r['memory'] // self.M, r['count']) for r in got['rows']], [('语音助手', 900, 1), ('分不到某个软件的', 625, 0), ('企业微信', 300, 13), ('系统内核和驱动', 150, 0)])
        self.assertEqual(got['small'], {'count': 2, 'memory': 25 * self.M})

    def test_all_parts_add_up_to_what_is_used(self):
        got = self.listing([self.one('a.exe', 100), self.one('b.exe', 7, r'D:\b.exe')], used=500, kernel=60)
        self.assertEqual(sum(r['memory'] for r in got['rows']) + got['small']['memory'], 500 * self.M)
        self.assertEqual([r['name'] for r in self.listing([self.one('a.exe', 900, 'D:')], used=500)['rows']], ['a'])

    def test_names_people_know(self):
        for name, path, product, want in (
                ('MsMpEng.exe', '', '', 'Windows 自带杀毒'), ('Memory Compression', '', '', '压缩起来的内存'), ('svchost.exe', r'C:\WINDOWS\System32\svchost.exe', '', 'Windows 系统'),
                ('Secure System', '', '', 'Windows 系统'), ('explorer.exe', r'C:\WINDOWS\Explorer.EXE', '', '桌面和文件夹窗口'),
                ('wetype_server.exe', r'C:\Program Files\Tencent\WeType\3\wetype_server.exe', '', '微信输入法'), ('Weixin.exe', r'D:\Tencent\Weixin\Weixin.exe', '', '微信'),
                ('msedgewebview2.exe', r'C:\Program Files (x86)\Microsoft\EdgeWebView\msedgewebview2.exe', '', 'Edge 网页组件'), ('wallpaper64.exe', r'D:\Apps\Steam\steamapps\common\wallpaper_engine\wallpaper64.exe', 'Wallpaper Engine', 'Wallpaper Engine'),
                ('foo.exe', r'D:\foo\foo.exe', 'Foo® Studio(TM)', 'Foo Studio'), ('bar.exe', r'D:\bar\bar.exe', '', 'bar'), ('python.exe', r'D:\t\python.exe', 'Python', 'Python'),
                ('pythonw.exe', r'C:\Python312\pythonw.exe', 'Python', 'Python'), ('MATLAB.exe', r'D:\MATLAB\bin\MATLAB.exe', 'MATLAB', 'MATLAB'), ('MathWorksServiceHost.exe', r'C:\u\MathWorks\x.exe', '', 'MATLAB 后台服务'),
                ('Ssms.exe', r'C:\Program Files\Microsoft SQL Server Management Studio\Ssms.exe', 'SQL Server Management Studio', 'SQL Server Management Studio'), ('sqlservr.exe', r'D:\SQL\MSSQL16.X\sqlservr.exe', '', 'SQL Server 数据库'),
                ('wechatdevtools.exe', r'C:\Tencent\t\wechatdevtools.exe', '微信开发者工具', '微信开发者工具'), ('NahimicService.exe', r'C:\Windows\System32\NahimicService.exe', 'Nahimic', 'Nahimic'),
                ('svchost.exe', r'C:\Windows\System32\svchost.exe', 'Microsoft® Windows® Operating System', 'Windows 系统')):
            self.assertEqual(self.listing([self.one(name, 99, path, product=product)], used=0)['rows'][0]['name'], want, name)

    def test_linux_counts_as_tests_only_when_nothing_else_runs_there(self):
        vm = self.one('vmmemWSL', 800)
        self.assertEqual(self.listing([vm, self.one('python.exe', 100, 'x', 'tests')], used=0, linux=['Ubuntu'])['rows'][0]['memory'], 900 * self.M)
        self.assertEqual(self.listing([self.one('pythonw.exe', 50, 'x', 'window')])['rows'][1]['name'], '测试分担窗口')
        both = self.listing([vm], used=0, linux=['Ubuntu', 'Ubuntu2204'])['rows'][0]
        self.assertEqual((both['name'], both['note']), ('Linux 虚拟机', '开着 Ubuntu、Ubuntu2204'))


class WindowsSideTests(unittest.TestCase):
    def test_windows_accepts_the_board_as_source(self):
        self.assertIn('board', policy.GRANT_HOSTS)
        args = entry.build_parser().parse_args(['enable', '--grant-host', 'board', '--grant-age', '1', '--grant-sha', 'a' * 64])
        self.assertEqual(args.grant_host, 'board')


if __name__ == '__main__':
    unittest.main()
