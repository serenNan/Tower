"""截屏与录屏：整屏、选区、指定窗口，默认存到图片/截屏录屏，不碰真电脑。"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from tests.test_voice_press import Hands
from tower_plugins.voice.talk.mac import act, capture, orders, record_ui


class CaptureTest(Hands):
    def test_open_toolbar_is_not_start(self):
        with patch.object(capture, '_record_pids', return_value=[]), patch('subprocess.Popen') as launch:
            self.assertIn('先解锁', self.say('打开录屏', locked=True)['spoken'])
            self.assertFalse(self.say('打开录屏；开始录屏')['ok'])
            launch.assert_not_called()

    def test_status_only_observes_and_cannot_restart(self):
        with patch.object(capture, '_record_pids', return_value=[999]), patch('subprocess.Popen') as launch, patch('os.kill') as stop:
            self.assertIn('录屏进程', self.say('录屏状态')['spoken'])
            self.assertIn('先解锁', self.say('录屏状态', locked=True)['spoken'])
            self.assertFalse(self.say('停止录屏；开始录屏')['ok'])
            launch.assert_not_called()
            stop.assert_not_called()

    def setUp(self):
        super().setUp()
        self.calls = []
        self.cap_cmds = []
        self.cap_rc = 0
        self.cap_write = True
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.dict(os.environ, {'TOWER_VOICE_CAPTURE_DIR': self.tmp.name}))

    def run_(self, args, **more):
        name = Path(args[0]).name
        if name == 'cua-driver' and args[2] == 'hotkey':
            self.calls.append((args[2], json.loads(args[3])))
            return subprocess.CompletedProcess(args, 0, json.dumps(dict(effect='unverifiable')), '')
        if name == 'screencapture':
            self.cap_cmds.append(list(args[1:]))
            if self.cap_rc == 0 and self.cap_write:
                Path(args[-1]).write_bytes(b'png')
            return subprocess.CompletedProcess(args, self.cap_rc, '', 'err' if self.cap_rc else '')
        return super().run_(args, **more)

    def test_orders_and_locked_block(self):
        cases = {
            '截屏': ('screenshot', False, None),
            '截屏 选区': ('screenshot', True, None),
            '截屏 微信': ('screenshot', False, 'WeChat'),
            '开始录屏': ('start_record', False, None),
            '开始录屏 选区': ('start_record', True, None),
            '开始录屏 微信': ('start_record', False, 'WeChat'),
        }
        for text, want in cases.items():
            step, = orders.read(text)
            got = (step['do'], bool(step.get('pick')), step.get('app') and Path(step['app'].path).stem)
            self.assertEqual(got, want, text)
        opened, shot = orders.read('打开 微信；截屏')
        self.assertEqual(shot['app'], opened['app'])
        _, pick_shot = orders.read('打开 微信；截屏 选区')
        self.assertIsNone(pick_shot['app'], '选区不继承刚打开的软件')
        opened2, rec = orders.read('打开 微信；开始录屏')
        self.assertEqual(rec['app'], opened2['app'])
        with self.assertRaises(orders.Unclear):
            orders.read('截屏 没有的软件')
        for text in ('截屏', '截屏 选区', '开始录屏', '开始录屏 选区'):
            self.assertIn('先解锁', self.say(text, locked=True)['spoken'])
        self.assertEqual(self.calls, [])
        self.assertEqual(self.cap_cmds, [])

    def test_screenshot_full_area_and_window(self):
        got = self.say('截屏')
        self.assertTrue(got['ok'])
        self.assertIn('截好了', got['spoken'])
        self.assertEqual(self.cap_cmds[0][0], '-x')
        self.assertTrue(Path(self.cap_cmds[0][-1]).parent == Path(self.tmp.name))

        popens = []
        with patch('subprocess.Popen', side_effect=lambda cmd, **kw: popens.append(cmd) or MagicMock()):
            got2 = self.say('截屏 选区')
        self.assertTrue(got2['ok'])
        self.assertEqual(popens[0][1], '-i')
        self.assertTrue(Path(popens[0][-1]).parent == Path(self.tmp.name))

        self.cap_cmds.clear()
        got3 = self.say('截屏 微信')
        self.assertTrue(got3['ok'])
        self.assertEqual(self.cap_cmds[0][:3], ['-x', '-l', '2'])

        self.cap_rc = 1
        got4 = self.say('截屏')
        self.assertFalse(got4['ok'])
        self.assertIn('没截成', got4['spoken'])

        # rc=0 但没落盘同样报失败
        self.cap_rc, self.cap_write = 0, False
        got5 = self.say('截屏')
        self.assertFalse(got5['ok'])
        self.assertIn('没截成', got5['spoken'])
        self.cap_write = True

    def test_wechat_shot_takes_the_main_window_not_the_popup(self):
        """聊天记录小窗开在前面时，截的仍是微信主窗口；没有主窗口才截最前面那个。"""
        app = type('App', (), dict(name='微信'))()
        window = lambda number, title, z, pid=7: dict(pid=pid, window_id=number, title=title, z_index=z, bounds=dict(x=0, y=0, width=560, height=720))
        popup, main, other = window(9, '某某的聊天记录', 3), window(2, '微信', 1), window(5, '微信', 2, pid=8)
        for shown, want in (([popup, other, main], '2'), ([popup, other], '9')):
            self.cap_cmds.clear()
            with patch.object(act, '_seen', return_value=({}, shown, popup)), patch.object(act, 'run', side_effect=lambda *a, **k: self.run_(a)):
                capture.screenshot(app, False, lambda: True)
            self.assertEqual(self.cap_cmds[0][:3], ['-x', '-l', want])
        front, behind = window(4, '某个文档', 3), window(6, '飞书', 1)
        self.assertIs(capture._main(type('App', (), dict(name='飞书'))(), [front, behind], front), front, '别的软件照旧截最前面那个')

    def test_system_toolbar_routes(self):
        with patch.object(capture, '_record_pids', return_value=[]), patch.object(record_ui, 'operate', return_value='工具栏') as ui:
            for text, box, preview, full in [('打开录屏', None, True, False), ('开始录屏', None, False, False),
                    ('开始录屏 整屏', None, False, True), ('开始录屏 选区', None, True, False),
                    ('打开录屏 微信', (700, 50, 1100, 900), True, False)]:
                self.assertTrue(self.say(text)['ok'])
                self.assertEqual(ui.call_args.args[:3], (box, preview, full))

    def test_pick_never_reopens_or_guesses(self):
        with patch.object(capture, '_record_pids', return_value=[999]), patch('subprocess.Popen') as launch:
            for command in ('开始录屏 选区', '开始录屏 小球', '开始录屏 代选'):
                self.assertIn('已经在录屏', self.say(command)['spoken'])
            self.assertFalse(self.did('open'))
            launch.assert_not_called()
        with patch.object(capture, '_record_pids', return_value=[]), patch('subprocess.Popen') as launch:
            self.assertIn('哪', self.say('开始录屏 代选')['spoken'])
            launch.assert_not_called()

    def test_ball_only_when_unique_visible_and_stable(self):
        ball = dict(pid=94, window_id=8, title='Tower Voice Ball', layer=3, is_on_screen=True, on_current_space=True,
                    bounds=dict(x=903, y=30, width=114, height=114))
        owner = dict(pid=94, running=True, bundle_id='com.serennan.towermirror')
        with patch.object(capture, '_record_pids', return_value=[]), patch.object(act, 'tool') as driver, patch.object(record_ui, 'operate', return_value='工具栏') as launch:
            pet = dict(ball, title='', window_id=10, bounds=dict(x=50, y=80, width=120, height=120))
            for rows in ([], [pet], [dict(ball, title='')], [dict(ball, is_on_screen=False)], [ball, dict(ball, window_id=9)], [dict(ball, layer=0)]):
                driver.side_effect = [dict(apps=[owner]), dict(windows=rows), dict(windows=rows)]
                self.assertFalse(self.say('开始录屏 小球')['ok'])
            launch.assert_not_called()
            moved = dict(ball, bounds=dict(ball['bounds'], x=500))
            driver.side_effect = [dict(apps=[owner]), dict(windows=[ball]), dict(windows=[moved])]
            self.assertFalse(self.say('开始录屏 小球')['ok'])
            launch.assert_not_called()
            panel = dict(ball, window_id=9, bounds=dict(x=539, y=994, width=84, height=77))
            driver.side_effect = [dict(apps=[owner]), dict(windows=[panel, pet, ball]), dict(windows=[panel, pet, ball])]
            self.assertTrue(self.say('打开 微信；开始录屏 小球')['ok'])
            self.assertEqual(launch.call_args.args[0], (903, 30, 114, 114))
            self.assertEqual(driver.call_args.kwargs['pid'], 94)
            self.assertIn('先解锁', self.say('开始录屏 小球', locked=True)['spoken'])

    def test_half_screen_and_competing_start(self):
        with patch.object(capture, '_record_pids', side_effect=[[], [], [], [999]]), patch.object(act, 'tool', return_value=dict(width=1920, height=1080)), patch.object(record_ui, 'operate', return_value='工具栏') as ui:
            self.assertTrue(self.say('打开录屏 右半屏')['ok'])
            self.assertEqual(ui.call_args.args[0], (960, 0, 960, 1080))
            self.assertFalse(self.say('开始录屏 左半屏')['ok'])
            self.assertEqual(ui.call_count, 1)


class ToolbarTest(unittest.TestCase):
    def setUp(self):
        self.bar = dict(pid=95, window_id=101, buttons=[dict(label=name, element_token=name, enabled=True)
                        for name in ('录制', '录制所选部分', '关闭')])
        self.pid = self.enterContext(patch.object(record_ui, '_pid', return_value=95))
        self.read = self.enterContext(patch.object(record_ui, '_bar', return_value=self.bar))
        self.click = self.enterContext(patch.object(record_ui, '_click'))
        self.menu = self.enterContext(patch.object(record_ui, '_menu', return_value='recording'))
        self.show = self.enterContext(patch.object(record_ui, '_show', return_value=self.bar))
        self.enterContext(patch.object(record_ui.time, 'sleep'))
        self.enterContext(patch.object(record_ui.keyed, '_until', side_effect=lambda seconds, check: check()))

    def test_open_only_and_reuse(self):
        self.pid.side_effect = [None, 95]
        for attempt in range(2):
            self.assertIn('还没开始', record_ui.operate(None, True, False, lambda: True))
        self.show.assert_called_once()
        self.assertEqual([call.args[1] for call in self.click.call_args_list], [record_ui.PART]*2)

    def test_existing_recording_and_missing_selection_do_not_reopen(self):
        self.read.return_value = None
        self.assertIn('正在录屏', record_ui.status())
        with self.assertRaises(act.Failed):
            record_ui.operate(None, True, False, lambda: True)
        self.pid.return_value = None
        with self.assertRaises(act.Failed):
            record_ui.operate(None, False, False, lambda: True, current=True)
        self.show.assert_not_called()
        self.click.assert_not_called()

    def test_start_requires_stop_indicator(self):
        with self.assertRaisesRegex(act.Failed, '未确认'):
            record_ui.operate(None, False, False, lambda: True)
        self.read.side_effect = [self.bar, None]
        self.assertIn('正在录屏', record_ui.operate(None, False, False, lambda: True))
        self.assertEqual(self.click.call_args.args[1], record_ui.RECORD)

    def test_named_area_stays_visible_for_confirmation(self):
        with patch.object(act, 'tool', return_value=dict(width=1920, height=1080)), patch.object(record_ui, '_matches', return_value=True):
            self.assertIn('核对', record_ui.operate((903, 30, 114, 114), False, False, lambda: True))
            with self.assertRaises(act.Failed):
                record_ui.operate((-10, 30, 114, 114), False, False, lambda: True)
        self.click.assert_called_once()
        self.assertEqual(self.click.call_args.args[1], record_ui.PART)

    def test_stop_only_with_menu_and_verify_exit(self):
        with self.assertRaises(act.Failed):
            record_ui.stop(lambda: True)
        self.menu.assert_not_called()
        self.read.return_value = None
        with self.assertRaisesRegex(act.Failed, '无法确认'):
            record_ui.stop(lambda: True)
        self.pid.side_effect = [95, None]
        self.assertIn('已停止', record_ui.stop(lambda: True))
        self.menu.assert_called_with(95, 'stop')

    def test_no_assistive_access_confirms_start_and_explains_status_and_stop(self):
        self.menu.return_value = 'no_access'
        self.read.side_effect = [self.bar, None]
        self.assertIn('已开始录屏', record_ui.operate(None, False, False, lambda: True))
        self.read.side_effect = None
        self.read.return_value = self.bar
        with self.assertRaisesRegex(act.Failed, '未确认'):
            record_ui.operate(None, False, False, lambda: True)
        self.read.side_effect = [self.bar, None]
        self.pid.side_effect = [95, None]
        with self.assertRaisesRegex(act.Failed, '未确认'):
            record_ui.operate(None, False, False, lambda: True)
        self.pid.side_effect = None
        self.pid.return_value = 95
        self.read.side_effect = None
        self.read.return_value = None
        self.assertIn('无权限核对', record_ui.status())
        with self.assertRaisesRegex(act.Failed, '没权限点顶部停止按钮'):
            record_ui.stop(lambda: True)


class RecordMenuTest(unittest.TestCase):
    def test_menu_detects_assistive_access_error_without_hiding_other_errors(self):
        denied = subprocess.CompletedProcess(['osascript'], 1, '', 'execution error: “osascript”不允许辅助访问。 (-25211)')
        other = subprocess.CompletedProcess(['osascript'], 1, '', 'execution error: syntax error')
        with patch.object(record_ui.subprocess, 'run', return_value=denied):
            self.assertEqual(record_ui._menu(95), 'no_access')
        with patch.object(record_ui.subprocess, 'run', return_value=other), self.assertRaises(act.Failed):
            record_ui._menu(95)
        with patch.object(record_ui.subprocess, 'run', side_effect=subprocess.TimeoutExpired(['osascript'], 6)), self.assertRaises(act.Failed):
            record_ui._menu(95)

    def test_show_launches_system_screenshot_app(self):
        bar = dict(pid=95, window_id=700, buttons=[])
        with patch.object(act, 'run') as run_cmd, patch.object(record_ui, '_pid', return_value=95), patch.object(record_ui, '_bar', return_value=bar):
            self.assertEqual(record_ui._show(), bar)
        run_cmd.assert_called_once_with('open', '-a', record_ui.SCREENSHOT_APP, sorry=record_ui.SORRY)


if __name__ == '__main__':
    unittest.main()
