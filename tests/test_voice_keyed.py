"""飞书这类只认键盘的搜索框：先切到最前，只在它那一页搜索里打字，不回车。"""
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_voice_mac import LARK
from tests.test_voice_press import Hands, button, field
from tower_plugins.voice.talk.mac import keyed, press

PAGE = dict(role='AXWebArea', label='search-command-bar')


class Keyed(Hands):
    def setUp(self):
        super().setUp()
        self.inside = [button('搜索（⌘＋K）'), field('输入消息', (0, 500), role='AXTextArea')]
        self.stays, self.old, self.page, self.leaves = False, '\u200b', PAGE, False
        for name in ('FRONT_S', 'OPENS_S'):
            self.enterContext(patch.object(keyed, name, .01))
        self.enterContext(patch.object(press, 'WROTE_S', .01))

    def popup(self, text):
        self.inside = [self.page, field('', (191, 146), text, role='AXTextArea', in_web_content=True), button('搜索历史', (0, 300))]

    def run_(self, args, **more):
        name = Path(args[0]).name
        if name == 'open' and args[1] == LARK and not self.stays:
            self.now['front'] = 45
        if name == 'osascript' and args[-1].isdigit():
            self.now['front'] = int(args[-1])
            return subprocess.CompletedProcess(args, 0, 'true', '')
        if name == 'cua-driver' and args[2] == 'hotkey':
            self.done.append(('hotkey', json.loads(args[3])['keys']))
            self.inside[1].update(value='', label='')
            self.now['front'] = 82 if self.leaves else 45
            return subprocess.CompletedProcess(args, 0, '{}', '')
        got = super().run_(args, **more)
        if name == 'cua-driver' and args[2] == 'click':
            self.popup(self.old)
        return got

    def did_(self):
        return [one[0] for one in self.done]

    def test_opens_it_and_types(self):
        self.assertEqual(self.say('搜索 「林小北」在 飞书')['spoken'], '在飞书里搜了林小北')
        self.assertEqual(self.did_(), ['click', 'type_text'], '不回车')
        self.assertEqual((self.now['front'], self.inside[1]['value'].strip('\u200b')), (82, '林小北'), '搜完切回原窗口')

    def test_it_is_already_in_front(self):
        self.now['front'] = 45
        self.windows[3]['z_index'] = 20
        self.assertEqual(self.say('搜索 「林小北」')['spoken'], '在飞书里搜了林小北')
        self.assertEqual(self.now['front'], 45, '原本就在最前就不切走')

    def test_replaces_what_was_searched_before(self):
        self.old = '报关\u200b'
        self.assertTrue(self.say('搜索 「林小北」在 飞书')['ok'])
        self.assertEqual(self.did_(), ['click', 'hotkey', 'type_text'])
        self.popup('报关\u200b')
        self.assertTrue(self.say('搜索 「林小北」在 飞书')['ok'], '小窗还开着就接着用')
        self.assertEqual(self.did_(), ['hotkey', 'type_text'])

    def test_never_types_into_a_chat(self):
        self.page = dict(role='AXWebArea', label='messenger-chat')
        self.assertIn('没打开', self.say('搜索 「林小北」在 飞书')['spoken'])
        self.assertEqual(self.did_(), ['click'])
        self.inside = [field('输入消息', (0, 500), role='AXTextArea')]
        self.assertIn('没看到搜索', self.say('搜索 「林小北」在 飞书')['spoken'])
        self.assertEqual(self.did_(), [])

    def test_two_boxes_on_the_page(self):
        self.popup('\u200b')
        self.inside[2] = field('输入消息', (0, 500), role='AXTextArea')
        self.assertFalse(self.say('搜索 「林小北」在 飞书')['ok'])
        self.assertEqual(self.did_(), [], '分不清哪个是搜索框就不打')

    def test_someone_else_took_over_after_it_opened(self):
        self.say('搜索 「林小北」在 飞书', still=lambda: not self.done)
        self.assertEqual(self.did_(), ['click'])

    def test_never_types_when_it_is_not_in_front(self):
        self.stays = True
        self.assertIn('没切到最前', self.say('搜索 「林小北」在 飞书')['spoken'])
        self.assertEqual(self.did_(), [])
        self.stays, self.leaves, self.old = False, True, '报关'
        self.assertIn('切到别处', self.say('搜索 「林小北」在 飞书')['spoken'])
        self.assertNotIn('type_text', self.did_())

    def test_says_so_when_the_words_did_not_land(self):
        self.dead = True
        self.assertIn('没填对', self.say('搜索 「林小北」在 飞书')['spoken'])
        self.assertEqual(self.now['front'], 82, '搜失败也要把原窗口切回')

    def test_finally_focus_error_never_masks_result(self):
        orig = keyed._in_front
        calls = [0]
        def flaky(app):
            calls[0] += 1
            if calls[0] >= 3:
                raise keyed.act.Failed('look failed')
            return orig(app)
        with patch.object(keyed, '_in_front', side_effect=flaky):
            self.assertEqual(self.say('搜索 「林小北」在 飞书')['spoken'], '在飞书里搜了林小北')

    def test_others_stay_in_the_background(self):
        self.inside = [field('搜索', (0, 50))]
        self.assertTrue(self.say('搜索 「报价单」在 微信')['ok'])
        self.assertEqual(self.did('open'), [])
        self.assertIsNone(self.say('搜索 「林小北」在 飞书', still=lambda: False))
        self.assertEqual(self.did('open'), [], '别处接手了就不切')


class QQMusicSearch(Hands):
    def setUp(self):
        super().setUp()
        self.qq = '/Applications/QQMusic.app'
        self.now['running'].append([91, self.qq])
        self.windows.append(dict(pid=91, window_id=9, z_index=3, x=200, y=100, width=1249, height=923))
        self.stays, self.leaves, self.confirm_type, self.fail_dbl, self.leave_after_dbl = False, False, True, False, False
        self.shot_bounds = dict(x=200, y=100, width=1249, height=923)
        self.tracks = [dict(playing=True, title='Old Song', artist='Someone'), dict(playing=True, title='发如雪', artist='周杰伦')]
        self.track_idx = 0
        for name in ('FRONT_S', 'OPENS_S', 'QQ_LOAD_S', 'QQ_PLAY_S'):
            if hasattr(keyed, name):
                self.enterContext(patch.object(keyed, name, 0))
        self.enterContext(patch.object(keyed.time, 'sleep'))

    def run_(self, args, **more):
        name = Path(args[0]).name
        if name == 'open' and args[1] == self.qq and not self.stays:
            self.now['front'] = 91
        if name == 'osascript' and args[-1].isdigit():
            self.now['front'] = int(args[-1])
            return subprocess.CompletedProcess(args, 0, 'true', '')
        if name == 'osascript' and getattr(keyed, 'TRACK', None) in args:
            cur = self.tracks[min(self.track_idx, len(self.tracks)-1)]
            return subprocess.CompletedProcess(args, 0, json.dumps(cur), '')
        if name == 'cua-driver':
            tool, ask = args[2], json.loads(args[3])
            if tool == 'get_window_state' and ask.get('include_screenshot'):
                return subprocess.CompletedProcess(args, 0, json.dumps(dict(
                    screenshot_width=1365, screenshot_height=1009,
                    window_bounds=self.shot_bounds,
                )), '')
            if tool in ('click', 'hotkey', 'type_text', 'press_key', 'double_click'):
                self.done.append((tool, ask))
                if tool == 'hotkey' and self.leaves:
                    self.now['front'] = 82
                if tool == 'double_click':
                    if self.fail_dbl:
                        return subprocess.CompletedProcess(args, 0, json.dumps(dict(effect='refused')), '')
                    if self.leave_after_dbl:
                        self.now['front'] = 82
                    self.track_idx += 1
                effect = 'confirmed' if tool == 'type_text' and self.confirm_type else 'unverifiable'
                return subprocess.CompletedProcess(args, 0, json.dumps(dict(effect=effect)), '')
        return super().run_(args, **more)

    def did_(self):
        return [one[0] for one in self.done]

    def test_searches_and_plays_first_song(self):
        got = self.say('搜索 「周杰伦」在 QQ音乐')
        self.assertEqual(got, dict(ok=True, spoken='在QQ音乐里搜了周杰伦，正在播放发如雪'))
        self.assertEqual(self.did_(), ['click', 'hotkey', 'type_text', 'press_key', 'double_click'])
        self.assertEqual(self.now['front'], 82, '搜完切回原窗口')

    def test_searches_without_claiming_play_when_track_unchanged(self):
        self.tracks = [dict(playing=True, title='Old Song', artist='Someone')]
        got = self.say('搜索 「不存在的歌」在 QQ音乐')
        self.assertEqual(got, dict(ok=True, spoken='在QQ音乐里搜了不存在的歌'))
        self.assertEqual(self.did_().count('double_click'), 2, '两档行位都试过未切歌就只报已搜索')

    def test_aborts_when_type_not_confirmed_or_focus_lost(self):
        self.confirm_type = False
        got = self.say('搜索 「周杰伦」在 QQ音乐')
        self.assertFalse(got['ok'])
        self.assertIn('没填上', got['spoken'])
        self.assertNotIn('press_key', self.did_())
        self.assertEqual(self.now['front'], 82)
        self.confirm_type, self.leaves = True, True
        got = self.say('搜索 「周杰伦」在 QQ音乐')
        self.assertFalse(got['ok'])
        self.assertIn('切到别处', got['spoken'])
        self.assertNotIn('type_text', self.did_())

    def test_play_failure_or_focus_loss_never_breaks_search_and_small_window_rejected(self):
        self.fail_dbl = True
        self.assertEqual(self.say('搜索 「周杰伦」在 QQ音乐'), dict(ok=True, spoken='在QQ音乐里搜了周杰伦'))
        self.fail_dbl, self.leave_after_dbl = False, True
        self.tracks = [dict(playing=True, title='Old Song', artist='Someone')]
        self.assertEqual(self.say('搜索 「周杰伦」在 QQ音乐'), dict(ok=True, spoken='在QQ音乐里搜了周杰伦'))
        self.assertEqual(self.did_().count('double_click'), 1, '切走窗口后不发第二次双击')
        self.leave_after_dbl = False
        self.shot_bounds = dict(x=200, y=100, width=400, height=400)
        got = self.say('搜索 「周杰伦」在 QQ音乐')
        self.assertFalse(got['ok'])
        self.assertIn('窗口太小', got['spoken'])


if __name__ == '__main__':
    unittest.main()
