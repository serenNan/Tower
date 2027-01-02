"""「看一下我手机屏幕」：真锁着不看、连不上再试、图不留、读不出来照实说。"""
import io
import json
import os
import struct
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tower_plugins.voice.talk import voice_dispatch as dispatch, voice_phone_app as app, voice_phone_screen as phone


def bmp(level, bits=24):
    head = bytearray(54)
    head[10:14], head[28:30] = struct.pack('<I', 54), struct.pack('<H', bits)
    return bytes(head)+(bytes([level]*3+[255]) if bits == 32 else bytes([level]*3))*64


class Phone(unittest.TestCase):
    def setUp(self):
        self.shut, self.level, self.bits, self.fail, self.ran, self.folders = False, 200, 24, [], [], set()
        self.enterContext(patch.dict('os.environ', TOWER_VOICE_PHONE='测试手机'))
        self.enterContext(patch.object(phone.subprocess, 'run', side_effect=self.run_it))
        self.enterContext(patch.object(phone.time, 'sleep'))
        self.log = self.enterContext(patch.object(phone, 'log'))
        self.ask = self.enterContext(patch.object(phone.plugins, 'ask', return_value=None))
        self.read = self.enterContext(patch.object(phone, 'read', return_value='京东商品页，到手价 1387.6 元'))

    def run_it(self, args, **_):
        step = 'lock' if 'lockState' in args else 'shot' if 'screenshot' in args else 'dark' if 'bmp' in args else 'small'
        self.ran.append(step)
        if step in self.fail:
            self.fail.remove(step)
            return SimpleNamespace(returncode=1, stderr='Failed to allocate RSD device')
        out = Path(args[-1])
        self.folders.add(out.parent)
        out.write_bytes(json.dumps(dict(result=self.shut if isinstance(self.shut, dict) else dict(passcodeRequired=self.shut))).encode() if step == 'lock'
                        else bmp(self.level, self.bits) if step == 'dark' else b'picture')
        return SimpleNamespace(returncode=0, stderr='')

    def test_looks_and_keeps_no_picture(self):
        got = phone.look('多少钱')
        self.assertEqual((got['ok'], got['words']), (True, '京东商品页，到手价 1387.6 元'))
        self.assertEqual(self.read.call_args[0][:2], (b'picture', '多少钱'))
        self.assertEqual(self.ran, ['lock', 'shot', 'lock', 'small', 'dark'])
        self.assertTrue(self.folders)
        self.assertFalse([one for one in self.folders if one.exists()])

    def test_really_locked_or_unsure_is_never_shot(self):
        for shut in (True, {}, dict(passcodeRequired=None)):
            with self.subTest(shut=shut):
                self.shut, self.ran = shut, []
                self.assertFalse(phone.look()['ok'])
                self.assertNotIn('shot', self.ran)
        self.read.assert_not_called()

    def test_locked_while_shooting_is_thrown_away(self):
        for later in (True, {}):
            with self.subTest(later=later):
                self.shut, self.ran, run = False, [], self.run_it
                def lock_after(args, **more):
                    done = run(args, **more)
                    if 'screenshot' in args:
                        self.shut = later
                    return done
                self.fail = ['shot', 'shot']
                with patch.object(phone.subprocess, 'run', side_effect=lock_after):
                    self.assertFalse(phone.look()['ok'])
                self.assertIn('shot', self.ran)
        self.read.assert_not_called()

    def test_clears_what_a_killed_run_left(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        old, new = root/'tower-phone-old', root/'tower-phone-new'
        old.mkdir(), new.mkdir()
        os.utime(old, (time.time()-3600,)*2)
        with patch.object(phone.tempfile, 'gettempdir', return_value=str(root)):
            phone._tidy()
        self.assertEqual((old.exists(), new.exists()), (False, True))

    def test_dark_screen_is_not_sent_out(self):
        for self.bits in (24, 32):
            self.level = 0
            self.assertIn('没亮', phone.look()['spoken'])
        self.read.assert_not_called()

    def test_tries_again_when_the_phone_was_asleep(self):
        self.fail = ['lock', 'shot', 'shot']
        self.assertTrue(phone.look()['ok'])
        self.assertEqual(self.ran.count('shot'), 3)

    def test_gives_up_in_time_and_says_why(self):
        now = iter(range(0, 10_000, 4))
        self.fail = ['lock']*100
        with patch.object(phone.time, 'monotonic', side_effect=lambda: next(now)):
            self.assertIn('没连上手机', phone.look()['spoken'])
        self.assertLess(len(self.ran), 10)
        self.assertIn('RSD', str(self.log.call_args_list))

    def test_watching_uses_the_picture_at_hand(self):
        self.ask.return_value = (b'latest', 2.0)
        with patch.dict('os.environ', TOWER_VOICE_PHONE=''):
            self.assertTrue(phone.look('多少钱')['ok'])
        self.assertEqual(self.read.call_args[0][:2], (b'latest', '多少钱'))
        self.assertEqual(self.ran, [])

    def test_start_and_stop_watching(self):
        self.assertFalse(phone.watch(True)['ok'])                          # 没装那个插件
        self.assertIn('回到 Tower', phone.watch(True, away=True)['spoken'])
        self.assertNotIn('phone.screen_watch', str(self.ask.call_args))    # 在别的软件里弹不出框，就不叫它弹
        self.ask.return_value = dict(ok=True, was=False)
        self.assertIn('点一下开始', phone.watch(True)['spoken'])
        self.assertIn('没在', phone.watch(False)['spoken'])
        self.ask.return_value = dict(ok=True, was=True)
        self.assertIn('已经在看', phone.watch(True, away=True)['spoken'])
        self.assertEqual(phone.watch(False)['spoken'], '不看了')
        self.ask.return_value = dict(ok=True, was=True, old=True)
        self.assertIn('手机上点停止', phone.watch(False)['spoken'])

    def test_not_set_up(self):
        with patch.dict('os.environ', TOWER_VOICE_PHONE=''):
            self.assertFalse(phone.look()['ok'])
        self.assertEqual(self.ran, [])


class Read(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(phone.polish, '_provider', return_value=dict(baseUrl='http://x/v1', apiKey='k')))
        self.log = self.enterContext(patch.object(phone, 'log'))

    def test_sends_picture_question_and_rules(self):
        reply = io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=' 到手价 99 '))])).encode())
        with patch.object(phone.polish._direct, 'open', side_effect=[OSError('断了'), reply]) as sent:
            self.assertEqual(phone.read(b'jpg', '多少\n钱', time.monotonic()+30), '到手价 99')
        system, user = json.loads(sent.call_args[0][0].data)['messages']
        self.assertEqual(system['content'], phone.judge.rule('phone'))
        self.assertEqual(user['content'][0]['text'], '他想知道：多少 钱')
        self.assertTrue(user['content'][1]['image_url']['url'].startswith('data:image/jpeg;base64,'))
        self.assertNotIn('到手价', str(self.log.call_args_list))      # 画面内容不进日志

    def test_says_so_when_it_cannot_read(self):
        with patch.object(phone.polish._direct, 'open', side_effect=OSError('断了')), self.assertRaises(phone.Failed):
            phone.read(b'jpg', '', time.monotonic()+30)

    def test_broken_settings_and_no_time_left_are_said_plainly(self):
        for error in (KeyError('wb-local'), ValueError('坏了')):
            with patch.object(phone.polish, '_provider', side_effect=error), self.assertRaises(phone.Failed):
                phone.read(b'jpg', '', time.monotonic()+30)
        with patch.object(phone.polish._direct, 'open') as sent, self.assertRaises(phone.Failed):
            phone.read(b'jpg', '', time.monotonic())
        sent.assert_not_called()


class Asked(unittest.TestCase):
    def ask(self, heard, channel='web'):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.peek = Path(folder)/'.peeked'
        with patch.object(dispatch, '_prompts', return_value=[]), patch.object(dispatch.pending, 'heard', return_value=heard), \
                patch.object(dispatch.front, 'recorded_channel', return_value=channel), patch.object(dispatch, '_peek', return_value=self.peek), \
                patch.object(phone, 'look', return_value=dict(ok=True, words='页面')) as look:
            return dispatch.see_phone('多少钱'), look

    def test_switched_to_another_app_still_looks_and_then_opens_no_site(self):
        got, look = self.ask(dict(expires=12.5, locked=True))
        self.assertTrue(got['ok'])
        look.assert_called_once_with('多少钱')
        self.assertEqual(self.peek.read_text(encoding='utf-8'), '12.5')

    def test_only_when_he_just_spoke_on_the_web(self):
        for heard, channel in ((None, 'web'), (dict(expires=1, locked=False), 'phone')):
            got, look = self.ask(heard, channel)
            self.assertFalse(got['ok'])
            look.assert_not_called()


class OpenApp(unittest.TestCase):
    def setUp(self):
        self.apps, self.stderr, self.ran = [dict(name='JD', bundleIdentifier='x.jd'), dict(name='Camera', bundleIdentifier='x.cam'), dict(name=None)], '', []
        self.enterContext(patch.dict('os.environ', TOWER_VOICE_PHONE='测试手机'))
        self.enterContext(patch.object(phone.subprocess, 'run', side_effect=self.run_it))
        self.enterContext(patch.object(phone.time, 'sleep'))
        self.enterContext(patch.object(phone, 'log'))
        self.quick = self.enterContext(patch.object(app.judge, 'quick', side_effect=lambda what, system, user, read: read(self.says)))

    def run_it(self, args, **_):
        if 'launch' in args:
            self.ran.append(args[-1])
            return SimpleNamespace(returncode=int(bool(self.stderr)), stderr=self.stderr)
        Path(args[-1]).write_text(json.dumps(dict(result=dict(apps=self.apps))))
        return SimpleNamespace(returncode=0, stderr='')

    def test_finds_it_by_the_name_he_uses(self):
        self.says = 'JD'
        self.assertEqual((app.launch('京东')['ok'], self.ran), (True, ['x.jd']))
        self.assertTrue(app.launch('camera')['ok'])
        self.quick.assert_called_once()               # 名字一样的不用问模型

    def test_never_opens_something_not_on_the_list(self):
        for self.says, words in (('都不是', '没找到'), ('淘宝', '没听准')):
            self.assertIn(words, app.launch('淘宝')['spoken'])
        self.assertEqual(self.ran, [])

    def test_two_with_one_name_are_not_guessed(self):
        self.apps = [dict(name='Mail', bundleIdentifier='a'), dict(name='Mail', bundleIdentifier='b'), dict(name='mail', bundleIdentifier='c')]
        self.says = 'Mail'
        self.assertIn('分不清', app.launch('Mail')['spoken'])
        self.assertEqual(self.ran, [])

    def test_refused_for_another_reason_is_tried_once(self):
        self.says, self.stderr = 'JD', 'The application failed to launch: RequestDenied'
        self.assertIn('没打开成', app.launch('京东')['spoken'])
        self.assertEqual(len(self.ran), 1)

    def test_list_that_cannot_be_read(self):
        self.apps = ['坏的']
        self.assertIn('没读到', app.launch('京东')['spoken'])

    def test_phone_out_of_reach(self):
        now = iter(range(0, 10_000, 4))
        with patch.object(phone.time, 'monotonic', side_effect=lambda: next(now)), patch.object(phone.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stderr='断了')):
            self.assertIn('没连上手机', app.launch('京东')['spoken'])

    def test_locked_phone_says_so_without_trying_again(self):
        self.says, self.stderr = 'JD', 'BSErrorCodeDescription = Locked'
        self.assertIn('锁着', app.launch('京东')['spoken'])
        self.assertEqual(len(self.ran), 1)

    def test_only_when_he_just_spoke_on_the_web(self):
        with patch.object(dispatch, '_prompts', return_value=[]), patch.object(dispatch.pending, 'heard', return_value=None), patch.object(app, 'launch') as launch:
            self.assertFalse(dispatch.open_phone_app('京东')['ok'])
        launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
