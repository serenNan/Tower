"""从面板关 Windows 上的软件：谁能关、关哪些进程、停手和强制、关完核对。连 Windows 的那一步全用假的。"""
import base64
import ctypes
import json
import re
import time
import unittest
import zlib
from unittest import mock

from tests import test_mirror_nav_perf  # noqa: F401  带上脚本目录
from tower_plugins.machine import mirror_perf_actions as actions
from tower_plugins.remote_test import offload_apps as apps
from tower_plugins.remote_test import offload_memory as memory
from tower_plugins.remote_test import windows_close as closing

M = 1 << 20


def one(name, path, ids=('7:70',), size=100, kind='', product=''):
    return {'name': name, 'path': path, 'kind': kind, 'product': product, 'count': len(ids), 'size': size * M, 'ids': list(ids)}


STEAM = one('steam.exe', r'C:\Steam\steam.exe', ('10:1', '11:2'), 300)
HELPER = one('steamwebhelper.exe', r'C:\Steam\bin\steamwebhelper.exe', ('12:3',), 200)


def raw(*programs, linux=()):
    return {'total': 9000 * M, 'free': 1000 * M, 'vm': 0, 'direct': 0, 'voice': 0, 'linux': list(linux), 'kernel': 0, 'exact': True, 'programs': list(programs)}


class WhoTests(unittest.TestCase):
    def test_every_process_of_the_program_and_nothing_else(self):
        got = apps.targets([STEAM, HELPER, one('foo.exe', r'D:\foo.exe')], [], 'Steam')
        self.assertEqual(got, (['10:1', '11:2', '12:3'], 500 * M))

    def test_what_keeps_the_machine_reachable_cannot_be_closed(self):
        for name, path, kind, product in (
                ('svchost.exe', r'C:\Windows\System32\svchost.exe', '', ''), ('NahimicService.exe', r'C:\Windows\System32\NahimicService.exe', '', 'Nahimic'), ('Secure System', '', '', ''),
                ('MsMpEng.exe', r'C:\ProgramData\Microsoft\Windows Defender\MsMpEng.exe', '', ''), ('explorer.exe', r'C:\Windows\explorer.exe', '', ''),
                ('easytier-core.exe', r'C:\easytier\easytier-core.exe', '', ''), ('verge-mihomo.exe', r'C:\Program Files\Clash Verge\verge-mihomo.exe', '', ''),
                ('GameViewer.exe', r'D:\Apps\GameViewer\bin\GameViewer.exe', '', ''), ('ECAgent.exe', r'C:\Program Files (x86)\Sangfor\SSL\ECAgent.exe', '', 'EasyConnect'),
                ('nvcontainer.exe', r'C:\Program Files\NVIDIA Corporation\nvcontainer.exe', '', ''), ('wetype_server.exe', r'C:\Tencent\WeType\wetype_server.exe', '', ''),
                ('msedgewebview2.exe', r'C:\Edge\msedgewebview2.exe', '', ''), ('sshd.exe', r'C:\Program Files\OpenSSH\sshd.exe', '', 'OpenSSH'),
                ('python.exe', r'D:\Dev\Python\python.exe', '', 'Python'), ('node.exe', r'D:\node\node.exe', '', 'Node.js'), ('AutoHotkey64.exe', r'D:\AutoHotkey64.exe', '', 'AutoHotkey'),
                ('python3.exe', r'D:\p\python3.exe', '', 'Python'), ('WindowsTerminal.exe', r'C:\Program Files\WindowsApps\Microsoft.WindowsTerminal_1\WindowsTerminal.exe', '', 'Windows Terminal'),
                ('wsl.exe', r'C:\Program Files\WSL\wsl.exe', '', 'Windows Subsystem for Linux'), ('wslrelay.exe', r'C:\Program Files\WSL\wslrelay.exe', '', 'Windows Subsystem for Linux'),
                ('MouseWithoutBorders.exe', r'C:\Program Files (x86)\Microsoft Garage\Mouse without Borders\MouseWithoutBorders.exe', '', 'Mouse without Borders'),
                ('TabTip.exe', r'C:\Program Files\Common Files\microsoft shared\ink\TabTip.exe', '', 'Microsoft® Windows® Operating System'),
                ('WidgetBoard.exe', r'C:\Program Files\WindowsApps\MicrosoftWindows.Client.WebExperience_1\WidgetBoard.exe', '', 'Widgets'),
                ('python.exe', r'D:\t\python.exe', 'tests', 'Python'), ('pythonw.exe', r'C:\Python312\pythonw.exe', 'window', 'Python'), ('vmmemWSL', '', '', '')):
            program = one(name, path, kind=kind, product=product)
            for linux in ([], ['Ubuntu'], ['Ubuntu', 'Ubuntu2204']):
                shown = next(r for r in apps.listing([program], 100 * M, linux, 0)['rows'])
                self.assertNotIn('close', shown, name)
                self.assertEqual(apps.targets([program], linux, shown['name']), ([], 0), name)

    def test_rows_that_can_be_closed_say_what_happens(self):
        programs = [STEAM, one('WXWork.exe', r'D:\WXWork\WXWork.exe'), one('python.exe', r'D:\xiaohei-voice\python.exe', kind='voice', product='Python'), one('foo.exe', r'D:\foo.exe', product='Foo')]
        got = {row['name']: row.get('close') for row in apps.listing(programs, 700 * M, [], 50 * M)['rows']}
        self.assertEqual(got, {'Steam': apps.ASKS, '企业微信': '关了收不到消息，接单也会停', '语音助手': apps.WARN['语音助手'], 'Foo': apps.ASKS, '系统内核和驱动': None, '分不到某个软件的': None})

    def test_odd_ids_never_reach_the_script(self):
        self.assertEqual(apps.targets([one('foo.exe', r'D:\foo.exe', ('5:', "6:1'; calc", '8:9'))], [], 'foo')[0], ['8:9'])


class CloseTests(unittest.TestCase):
    def close(self, *replies, name='Steam', force=False):
        """replies 依次是：关之前读到的、关的结果、关之后读到的。"""
        self.logs = []
        with mock.patch.object(memory, 'talk', side_effect=[(r, '') if r else (None, 'timeout') for r in replies]) as self.talk, mock.patch.object(memory, 'keep') as self.kept:
            code, text = actions.post({'action': 'win_close', 'app': name, 'force': force})
        return code, json.loads(text)

    def setUp(self):
        for patch in (mock.patch.object(actions, '_log', lambda run, text: self.logs.append(text)), mock.patch.object(actions, '_trigger_refresh', side_effect=AssertionError('不该重读本机'))):
            patch.start()
            self.addCleanup(patch.stop)

    def sent(self):

        text = self.talk.call_args_list[1].args[0][-1]
        self.assertLess(len(text), 8000)
        return zlib.decompress(base64.b64decode(re.search(r"FromBase64String\('([^']+)'\)", text)[1]), -15).decode()

    def test_done_reports_what_was_freed_and_updates_the_page(self):
        after = raw(one('foo.exe', r'D:\foo.exe'))
        self.assertEqual(self.close(raw(STEAM, HELPER), {'say': 'done', 'code': 20, 'left': 0, 'stopped': []}, after), (200, {'ok': True, 'message': '已关掉，腾出 500M'}))
        self.kept.assert_called_once_with(after)
        self.assertIn("'10:1,11:2,12:3'.Split(',')", self.sent())
        self.assertIn('if (-not $false -and', self.sent())
        self.assertIn('app=Steam force=False count=3', self.logs[0])

    def test_open_window_stops_and_offers_force(self):
        code, got = self.close(raw(STEAM), {'say': 'open', 'code': 10, 'left': 2})
        self.assertEqual((code, got['ok'], got['force']), (409, False, True))
        self.assertIn('要不要保存', got['error'])
        for say, force in (('nobody', True), ('unasked', True), ('service', True), ('slow', False)):
            code, got = self.close(raw(STEAM), {'say': say, 'code': 1, 'left': 2})
            self.assertEqual((code, got['ok'], got.get('force', False)), (409, False, force), say)
            self.assertEqual(self.talk.call_count, 2)
        self.assertNotIn('没动它', got['error'])  # 太慢没等到时，关闭的请求可能已经送到了

    def test_stopped_services_are_told(self):
        for after in (raw(), None):
            got = self.close(raw(STEAM), {'say': 'done', 'left': 0, 'stopped': ['A', 'B']}, after)[1]
            self.assertIn('2 个后台服务也停了', got['message'])
        self.assertIn('1 个后台服务已经停了', self.close(raw(STEAM), {'say': 'service', 'left': 1, 'stopped': ['A']})[1]['error'])

    def test_force_goes_straight_to_ending_it(self):
        self.assertEqual(self.close(raw(STEAM), {'say': 'done', 'code': 0, 'left': 0, 'stopped': []}, raw(), force=True)[0], 200)
        self.assertIn('if (-not $true -and', self.sent())
        self.close(raw(STEAM), {'say': 'done', 'code': 0, 'left': 0, 'stopped': []}, raw(), force='yes')  # 只认真正的 true
        self.assertIn('if (-not $false -and', self.sent())

    def test_not_success_unless_checked(self):
        for replies, want in (((None,), '连不上'), ((raw(STEAM), None), '不确定'), ((raw(STEAM), {'say': 'done', 'left': 1, 'stopped': []}), '1 个进程关不掉'),
                              ((raw(STEAM), {'say': 'done', 'left': 0, 'stopped': []}, raw({**STEAM, 'ids': ['99:9']})), '又自己打开'), ((raw(STEAM), {'odd': 1}), '不确定')):
            code, got = self.close(*replies)
            self.assertEqual((code in (409, 500), got['ok']), (True, False), want)
            self.assertIn(want, got['error'])
            self.assertNotIn('force', got)

    def test_protected_or_gone_is_refused_before_touching_anything(self):
        for name in ('Windows 系统', 'Steam', '没有的'):
            code, got = self.close(raw(one('svchost.exe', r'C:\Windows\svchost.exe')), name=name)
            self.assertEqual((code, self.talk.call_count), (409, 1), name)
        for name in (None, '', 3):
            self.assertEqual(self.close(name=name)[0], 400)

    def test_one_at_a_time(self):
        with closing._acting:
            code, got = self.close()
        self.assertEqual((code, self.talk.call_count), (409, 0))
        self.assertIn('还在关', got['error'])

    def test_script_checks_identity_and_leaves_no_task(self):
        text = closing.script(['10:1', '12:3'], False)
        self.assertNotIn('__', text.replace(re.search(r"b64decode\(''([^']+)''\)", text)[1], ''))
        self.assertIn('$_.CreationDate.Ticks -eq $want[[int]$_.ProcessId]', text)
        self.assertRegex(text, r'(?s)finally \{ Unregister-ScheduledTask')
        self.assertNotIn('Set-Service', text)  # 不改开机启动
        self.assertLess(text.index("if ($say -eq 'done')"), text.index('Stop-Service'))  # 没说好之前一个都不结束
        self.assertLess(text.index("if ($say -eq 'done')"), text.index('Stop-Process'))
        self.assertIn('ToFileTimeUtc()', text)
        knock = base64.b64decode(re.search(r"b64decode\(''([^']+)''\)", text)[1]).decode()
        self.assertIn('born.dwLowDateTime) // 10 == want[pid]', knock)  # 发「关闭」之前也核对启动时刻
        self.assertNotIn('Dwm', knock)  # 另一个虚拟桌面上的窗口也算开着
        compile(knock, 'knock', 'exec')

    def watch(self, windows, alive=lambda t: True):
        """windows、alive 按第几秒回答；-> (结果, 第几秒)。"""
        clock, space = [0.0], {}
        exec(closing.WATCH, space)
        code = space['watch'](lambda: windows(clock[0]), lambda: alive(clock[0]), lambda: clock[0], lambda s: clock.__setitem__(0, clock[0] + s))
        return code, round(clock[0])

    def test_only_a_lasting_quiet_counts_as_closed(self):
        self.assertEqual(self.watch(lambda t: True), (10, 10))  # 一直开着
        self.assertEqual(self.watch(lambda t: t < 1, lambda t: t < 2), (20, 2))  # 退得干净，不多等
        self.assertEqual(self.watch(lambda t: t < 1), (20, 7))  # 缩到托盘
        self.assertEqual(self.watch(lambda t: t < 1 or t > 5)[0], 10)  # 先藏起来，几秒后才弹「要保存吗」
        self.assertEqual(self.watch(lambda t: False), (20, 6))  # 本来就没窗口

    def knock(self, owners, barred=(), closes=True):
        """真跑敲窗口那段，系统接口用假的。owners = {窗口: 进程号}；-> (结果, 收到「关闭」的窗口)。"""
        clock, told, error = [0.0], [], [0]
        user, core = mock.MagicMock(), mock.MagicMock()

        def rect(h, box):
            box._obj.right = box._obj.bottom = 9

        def born(handle, first, *rest):
            first._obj.dwLowDateTime = handle.value * 10

        def opened(rights, inherit, pid):
            error[0] = 5
            return None if pid in barred else pid
        user.GetWindowRect.side_effect = rect
        user.IsWindowVisible.side_effect = lambda h: not (closes and h.value in told)
        user.GetWindowLongW.return_value = 0
        user.GetWindowThreadProcessId.side_effect = lambda h, pid: setattr(pid._obj, 'value', owners[h.value])
        user.PostMessageW.side_effect = lambda h, *rest: told.append(h.value)
        user.EnumWindows.side_effect = lambda each, _: all(each(h, 0) for h in owners)
        core.OpenProcess.side_effect, core.GetProcessTimes.side_effect = opened, born
        core.GetExitCodeProcess.side_effect = lambda handle, code: setattr(code._obj, 'value', 259)

        def callback(*types):
            def wrap(body):
                def safe(*args):
                    try:
                        return body(*args)
                    except SystemExit:  # 和真的一样：回调里退不出去
                        return False
                return safe
            return wrap
        with mock.patch.multiple(ctypes, create=True, WinDLL=lambda name, **_: user if name == 'user32' else core, WINFUNCTYPE=callback, get_last_error=lambda: error[0]), \
                mock.patch('sys.argv', ['-c', '10:100', '11:110', '12:999']), mock.patch.object(time, 'time', lambda: clock[0]), \
                mock.patch.object(time, 'sleep', lambda s: clock.__setitem__(0, clock[0] + s)), self.assertRaises(SystemExit) as out:
            exec(compile(closing.KNOCK, 'knock', 'exec'), {})
        return out.exception.code, told

    def test_only_its_own_windows_are_asked(self):
        self.assertEqual(self.knock({1: 10, 2: 11, 3: 77, 4: 12}), (20, [1, 2]))  # 77 是别的软件；12 的启动时刻对不上，号被别人用了
        self.assertEqual(self.knock({1: 10}, closes=False), (10, [1]))

    def test_a_process_it_may_not_look_at_stops_everything(self):
        for owners in ({1: 11}, {1: 10, 2: 11}, {1: 10}):
            self.assertEqual(self.knock(owners, barred=(11,)), (30, []))

    def test_even_a_browser_with_many_processes_fits_the_command_line(self):
        ids = [f'{100000 + i * 37}:{639000000000000000 + i * 7654321}' for i in range(120)]
        self.assertLess(len(memory.command(closing.script(ids, False))[-1]), 8000)
