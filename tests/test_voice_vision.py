"""本地视觉识图兜底点击：标准控件树找不到按钮时按截图文字定位，走模型把关与页面指纹防换页误点。"""
import json
import os
import subprocess
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_voice_press import Hands
from tower_plugins.voice.talk import mac
from tower_plugins.voice.talk.mac import act, press, screen, vision


def _page_rows(extra, page='订单A'):
    return [
        dict(text=page, x=100, y=50, w=60, h=20, conf=0.99),
        dict(text='歌曲', x=100, y=90, w=40, h=20, conf=0.99),
        dict(text='专辑', x=160, y=90, w=40, h=20, conf=0.99),
        dict(text='歌手', x=220, y=90, w=40, h=20, conf=0.99),
        dict(text='歌词', x=280, y=90, w=40, h=20, conf=0.99),
        *extra,
    ]


class VisionClickTest(Hands):
    def setUp(self):
        super().setUp()
        self.inside = []
        self.ocr_rows = []
        self.ocr_rc = 0
        self.ocr_raw = None
        self.ocr_timeout = False
        self.last_png = None
        self.fake_bin = self.root/'voice-ocr'
        self.fake_bin.write_text('x', encoding='utf-8')
        self.enterContext(patch.object(vision, '_ensure_bin', return_value=self.fake_bin))
        self.enterContext(patch.object(vision.subprocess, 'run', side_effect=self.run_))
        self.enterContext(patch.object(vision, 'EDIT_VERIFY_S', 0))
        self.after_edit_rows = None

    def run_(self, args, **more):
        name = Path(args[0]).name
        if name == 'voice-ocr':
            if self.ocr_timeout:
                raise subprocess.TimeoutExpired(args, vision.OCR_TIMEOUT_S)
            out = self.ocr_raw if self.ocr_raw is not None else json.dumps(self.ocr_rows)
            return subprocess.CompletedProcess(args, self.ocr_rc, out, 'ocr err' if self.ocr_rc else '')
        if name == 'cua-driver' and args[2] == 'get_window_state' and '--screenshot-out-file' in args:
            self.last_png = Path(args[args.index('--screenshot-out-file')+1])
            self.last_png.write_bytes(b'PNG')
            return subprocess.CompletedProcess(args, 0, '{}', '')
        if name == 'cua-driver' and args[2] in ('click', 'double_click', 'hotkey', 'type_text', 'press_key') and 'element_token' not in json.loads(args[3]):
            ask = json.loads(args[3])
            self.done.append((args[2], ask))
            if args[2] == 'press_key' and ask.get('key') == 'return' and self.after_edit_rows is not None:
                self.ocr_rows = self.after_edit_rows
            return subprocess.CompletedProcess(args, 0, json.dumps(dict(effect='unverifiable')), '')
        return super().run_(args, **more)

    def test_falls_back_to_visual_click_when_ax_missing_and_cleans_png(self):
        self.ocr_rows = _page_rows([dict(text='▶ 播放', x=345, y=313, w=70, h=28, conf=0.98)])
        with patch.object(press, '_pick', return_value=(0, False)):
            got = self.say('点 「播放」在 微信')
        self.assertEqual(got, dict(ok=True, spoken='在微信里点了播放'))
        self.assertEqual(self.done, [('click', {'pid': 82, 'window_id': 2, 'x': 345, 'y': 313, 'session': screen.SESSION, 'post_action_wait': 'none'})])
        self.assertIsNotNone(self.last_png)
        self.assertFalse(self.last_png.exists(), '临时截图用完即删')

    def test_duplicate_visual_hits_ask_nth_and_pick_ordered(self):
        self.ocr_rows = _page_rows([
            dict(text='下载', x=500, y=400, w=40, h=20, conf=0.95),
            dict(text='下载', x=300, y=200, w=40, h=20, conf=0.95),
        ])
        self.assertEqual(self.say('点 「下载」在 微信'), dict(ok=False, spoken='微信里有2个下载，说第几个'))
        self.assertEqual(self.done, [])
        with patch.object(press, '_pick', return_value=(0, False)):
            got = self.say('点 「下载」第1个 在 微信')
        self.assertEqual(got, dict(ok=True, spoken='在微信里点了下载'))
        self.assertEqual(self.done[-1][1]['x'], 300)
        self.assertEqual(self.say('点 「下载」第3个 在 微信'), dict(ok=False, spoken='微信里只有2个下载'))

    def test_non_regex_side_effect_button_follows_model_pick_and_asks(self):
        self.ocr_rows = _page_rows([dict(text='拉黑', x=410, y=520, w=50, h=24, conf=0.99)])
        with patch.object(press, '_pick', return_value=(0, True)):
            got = self.say('点 「拉黑」在 微信')
        self.assertFalse(got['ok'])
        self.assertIn('确认吗', got['spoken'])
        self.assertEqual(self.done, [])

    def test_risky_visual_button_checks_page_fingerprint_expiry_and_window(self):
        self.ocr_rows = [dict(text='删除', x=410, y=520, w=50, h=24, conf=0.99)]
        got = self.say('点 「删除」在 微信')
        self.assertFalse(got['ok'])
        self.assertIn('看不清是哪一页', got['spoken'], '文字太少认不出换页时不挂起')

        self.ocr_rows = _page_rows([dict(text='删除', x=410, y=520, w=50, h=24, conf=0.99)], page='订单A')
        got = self.say('点 「删除」在 微信')
        self.assertFalse(got['ok'])
        self.assertIn('确认吗', got['spoken'])
        item = mac.pending.current()
        self.assertEqual(item['identity'][1], 'vision')
        self.assertEqual(mac.confirmed(item, lambda: True), dict(ok=True, spoken='在微信里点了删除'))

        # 同位置同按钮但换了页面（订单B），指纹拦截拒绝误点
        self.ocr_rows = _page_rows([dict(text='删除', x=410, y=520, w=50, h=24, conf=0.99)], page='订单B')
        with self.assertRaisesRegex(act.Failed, '变了'):
            vision.confirmed(item, lambda: True)

        # 超时拒绝
        expired = dict(item, identity=[*item['identity'][:-1], time.time()-press.YES_S-10])
        with self.assertRaisesRegex(act.Failed, '隔太久'):
            vision.confirmed(expired, lambda: True)

        # 窗口离屏拒绝
        self.windows[1]['z_index'] = None
        with self.assertRaisesRegex(act.Failed, '不在了'):
            vision.confirmed(item, lambda: True)

    def test_hands_off_and_ocr_errors_are_safe(self):
        self.ocr_rows = _page_rows([dict(text='播放', x=100, y=100, w=40, h=20, conf=0.99)])
        for name in ('Tower', '终端', 'Kaku'):
            self.assertIsNone(vision.click_text(screen.Window(94, 1, name), '播放', lambda: True))
        self.ocr_rc = 1
        self.assertEqual(self.say('点 「播放」在 微信'), dict(ok=False, spoken='微信里没找到播放'))
        self.ocr_rc, self.ocr_timeout = 0, True
        self.assertEqual(self.say('点 「播放」在 微信'), dict(ok=False, spoken='微信里没找到播放'))
        self.ocr_timeout, self.ocr_raw = False, '{"bad": 1}'
        self.assertEqual(self.say('点 「播放」在 微信'), dict(ok=False, spoken='微信里没找到播放'))

    def test_read_lines_groups_by_row_and_blocks_hands_off(self):
        self.ocr_rows = [
            dict(text='已用', x=420, y=300, w=30, h=16, conf=0.99),
            dict(text='I240470545', x=180, y=296, w=90, h=16, conf=0.99),
            dict(text='东南亚', x=120, y=100, w=50, h=16, conf=0.99),
        ]
        got = mac.look_screen('微信')
        self.assertTrue(got['ok'])
        self.assertEqual(got['words'], '东南亚\nI240470545 已用')
        with self.assertRaisesRegex(act.Failed, '不直接读'):
            vision.read_lines(screen.Window(94, 1, 'Tower'))

    def test_visual_edit_asks_confirms_verifies_and_blocks_page_change(self):
        self.ocr_rows = _page_rows([dict(text='已用', x=420, y=300, w=30, h=16, conf=0.99)], page='副本表')
        got = self.say('改字 「已用」为 「现舱」在 微信')
        self.assertFalse(got['ok'])
        self.assertIn('改成「现舱」，确认吗', got['spoken'])
        item = mac.pending.current()
        self.assertEqual(item['identity'][1], 'vision_edit')

        # 确认后双击全选清空再输入（type_text 不传 x/y 免清选区）并精确回读核实
        self.after_edit_rows = _page_rows([dict(text='现舱', x=422, y=302, w=30, h=16, conf=0.99)], page='副本表')
        res = mac.confirmed(item, lambda: True)
        self.assertEqual(res, dict(ok=True, spoken='在微信里把「已用」改成了「现舱」'))
        self.assertEqual([op for op, _ in self.done], ['double_click', 'hotkey', 'press_key', 'type_text', 'press_key'])
        typed_ask = next(ask for op, ask in self.done if op == 'type_text')
        self.assertNotIn('x', typed_ask)
        self.assertNotIn('y', typed_ask)

        # 拼成「已用现舱」不算替换成功（禁止子串误判）
        self.ocr_rows = _page_rows([dict(text='已用', x=420, y=300, w=30, h=16, conf=0.99)], page='副本表')
        self.after_edit_rows = _page_rows([dict(text='已用现舱', x=420, y=300, w=50, h=16, conf=0.99)], page='副本表')
        with self.assertRaisesRegex(act.Failed, '没核实到变化'):
            vision.confirmed_edit(item, lambda: True)

        # 纯标点值（如 '-'）精确核对，不因 plain()=='' 恒 True 谎报
        mac.pending.clear()
        self.ocr_rows = _page_rows([dict(text='已用', x=420, y=300, w=30, h=16, conf=0.99)], page='副本表')
        self.say('改字 「已用」为 「-」在 微信')
        dash_item = mac.pending.current()
        self.after_edit_rows = None
        with self.assertRaisesRegex(act.Failed, '没核实到变化'):
            vision.confirmed_edit(dash_item, lambda: True)
        self.after_edit_rows = _page_rows([dict(text='-', x=420, y=300, w=12, h=16, conf=0.99)], page='副本表')
        self.assertIn('改成了「-」', vision.confirmed_edit(dash_item, lambda: True))

        # 换页时拒绝误改
        self.ocr_rows = _page_rows([dict(text='已用', x=420, y=300, w=30, h=16, conf=0.99)], page='线上原表')
        with self.assertRaisesRegex(act.Failed, '变了'):
            vision.confirmed_edit(item, lambda: True)

        # 锁屏拦截与同名多个/nth 定位
        mac.pending.clear()
        self.assertEqual(self.say('改字 「已用」为 「现舱」在 微信', locked=True), dict(ok=False, spoken='手机锁着，先解锁再说一遍'))
        self.ocr_rows = _page_rows([
            dict(text='已用', x=420, y=300, w=30, h=16, conf=0.99),
            dict(text='已用', x=420, y=360, w=30, h=16, conf=0.99),
        ], page='副本表')
        self.assertEqual(self.say('改字 「已用」为 「现舱」在 微信'), dict(ok=False, spoken='微信里有2个已用，说第几个'))
        got2 = self.say('改字 「已用」第2个 为 「现舱」在 微信')
        self.assertIn('第2个「已用」', got2['spoken'])

    def _table(self, *states, numbers=None, step=26):
        cells = []
        for i, (number, state) in enumerate(zip(numbers or range(len(states)), states)):
            cells += [dict(text=text, x=x, y=300+step*i, w=w, h=18 if step > 20 else 14, conf=0.99)
                      for text, x, w in ((f'TEST00{number}', 120, 80), ('海防', 220, 30), ('V100E', 300, 50), (state, 420, 30))]
        return _page_rows(cells, page='副本表')

    def test_visual_edit_does_not_count_the_next_row_as_changed(self):
        """按键全丢、格子没变，隔壁行正好写着「现舱」：不能说改成了。"""
        self.ocr_rows = self._table('已用', '现舱', '已用')
        self.say('改字 「已用」第1个 为 「现舱」在 微信')
        with self.assertRaisesRegex(act.Failed, '没核实到变化'):
            vision.confirmed_edit(mac.pending.current(), lambda: True)
        self.after_edit_rows = self._table('现舱', '现舱', '已用')
        self.assertIn('改成了「现舱」', vision.confirmed_edit(mac.pending.current(), lambda: True))

    def test_visual_edit_finds_the_cell_by_its_row(self):
        self.ocr_rows = self._table('已用', '现舱', '已用')
        got = self.say('改字 「已用」在「TEST002」那行 为 「现舱」在 微信')
        self.assertIn('把TEST002那行的「已用」改成「现舱」，确认吗', got['spoken'])
        self.after_edit_rows = self._table('已用', '现舱', '现舱')
        self.assertEqual(mac.confirmed(mac.pending.current(), lambda: True), dict(ok=True, spoken='在微信里把TEST002那行的「已用」改成了「现舱」'))
        self.assertEqual(next(ask['y'] for op, ask in self.done if op == 'double_click'), 352)

        self.ocr_rows, self.after_edit_rows = self._table('已用', '现舱', '已用'), None
        for order, why in (('「已用」在「TEST001」那行', 'TEST001那行里没看到已用'), ('「已用」在「TEST009」那行', '微信画面里没看到TEST009')):
            mac.pending.clear()
            self.assertEqual(self.say(f'改字 {order} 为 「现舱」在 微信'), dict(ok=False, spoken=why))
        # 编辑栏里也写着这个提单号：那一行没有「已用」，不碍事
        self.ocr_rows += [dict(text='TEST002', x=300, y=200, w=80, h=18, conf=0.99)]
        self.assertIn('确认吗', self.say('改字 「已用」在「TEST002」那行 为 「现舱」在 微信')['spoken'])
        # 同一行里写了两处同号，还是那一行
        mac.pending.clear()
        self.ocr_rows += [dict(text='TEST002', x=600, y=352, w=80, h=18, conf=0.99)]
        self.assertIn('确认吗', self.say('改字 「已用」在「TEST002」那行 为 「现舱」在 微信')['spoken'])
        # 另一行备注里也写着这个号：不猜
        self.ocr_rows = self._table('已用', '现舱')+[dict(text='TEST001', x=600, y=300, w=80, h=18, conf=0.99)]
        mac.pending.clear()
        self.assertIn('分不清是哪一行', self.say('改字 「已用」在「TEST001」那行 为 「现舱」在 微信')['spoken'])
        # 真有两行同号就不猜
        self.ocr_rows = self._table('已用', '现舱', '已用')
        mac.pending.clear()
        self.ocr_rows += [dict(text='TEST002', x=120, y=300, w=80, h=18, conf=0.99)]
        self.assertIn('分不清是哪一行', self.say('改字 「已用」在「TEST002」那行 为 「现舱」在 微信')['spoken'])

    def test_visual_edit_stops_when_rows_move(self):
        ask = '改字 「已用」在「TEST002」那行 为 「现舱」在 微信'
        # 点头前两行对调：字一个没少，位置上已经是别人那一行
        self.ocr_rows = self._table('已用', '现舱', '已用')
        self.say(ask)
        self.ocr_rows = self._table('已用', '现舱', '已用', numbers=(2, 1, 0))
        with self.assertRaisesRegex(act.Failed, '变了'):
            vision.confirmed_edit(mac.pending.current(), lambda: True)
        self.assertEqual(self.done, [])
        # 按键丢了、表格又上移一行：原位置写着新内容，但不是那一行
        mac.pending.clear()
        self.ocr_rows = self._table('已用', '现舱', '已用', '现舱')
        self.say(ask)
        self.after_edit_rows = self._table('现舱', '已用', '现舱', '已用', numbers=(1, 2, 3, 4))
        with self.assertRaisesRegex(act.Failed, '没核实到变化'):
            vision.confirmed_edit(mac.pending.current(), lambda: True)

    def test_visual_edit_works_when_rows_are_close(self):
        self.ocr_rows = self._table('已用', '已用', '已用', step=18)
        self.say('改字 「已用」在「TEST001」那行 为 「现舱」在 微信')
        self.after_edit_rows = self._table('已用', '现舱', '已用', step=18)
        self.assertIn('改成了「现舱」', vision.confirmed_edit(mac.pending.current(), lambda: True))
        self.assertEqual(self.done[0][1]['y'], 318)
        # 没说哪一行，点头前原格已被别人改掉：不拿隔壁行顶替
        mac.pending.clear()
        self.done.clear()
        self.ocr_rows = self._table('已用', '现舱', '已用', '现舱', step=18)
        self.say('改字 「已用」第1个 为 「现舱」在 微信')
        self.ocr_rows = self._table('现舱', '已用', '已用', '现舱', step=18)
        with self.assertRaisesRegex(act.Failed, '变了'):
            vision.confirmed_edit(mac.pending.current(), lambda: True)
        self.assertEqual(self.done, [])

    def test_see_screen_guards_heard_channel_locked_and_blocks_followup_url(self):
        from tower_plugins.voice.talk import voice_dispatch as dispatch
        with patch.object(dispatch.pending, 'heard', return_value=None):
            self.assertFalse(dispatch.see_screen('微信')['ok'])
        with patch.object(dispatch.pending, 'heard', return_value={'expires': 9999999999, 'locked': False}), \
             patch.object(dispatch.front, 'recorded_channel', return_value='phone'):
            self.assertFalse(dispatch.see_screen('微信')['ok'])
        with patch.object(dispatch.pending, 'heard', return_value={'expires': 9999999999, 'locked': True}), \
             patch.object(dispatch.front, 'recorded_channel', return_value='web'):
            res = dispatch.see_screen('微信')
            self.assertFalse(res['ok'])
            self.assertIn('解锁', res['spoken'])
        self.ocr_rows = _page_rows([dict(text='测试内容', x=200, y=200, w=60, h=16, conf=0.99)])
        with patch.object(dispatch.pending, 'heard', return_value={'expires': 9999999999, 'locked': False}), \
             patch.object(dispatch.front, 'recorded_channel', return_value='web'):
            ok = dispatch.see_screen('微信')
            self.assertTrue(ok['ok'])
            blocked = dispatch.move_mac('网址 https://example.com 测试')
            self.assertFalse(blocked['ok'])
            self.assertIn('看过窗口里的字', blocked['spoken'])


class VisionBuildTest(unittest.TestCase):
    def test_ensure_bin_builds_atomically_and_cleans_tmp_on_timeout(self):
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            target = Path(root)/'voice-ocr'
            tmp = target.with_suffix('.tmp')
            with patch.dict(os.environ, TOWER_VOICE_OCR_BIN=str(target)):
                def fake_fail(args, **more):
                    tmp.write_text('partial', encoding='utf-8')
                    raise subprocess.TimeoutExpired(args, 30)
                with patch.object(vision.subprocess, 'run', side_effect=fake_fail), self.assertRaises(act.Failed):
                    vision._ensure_bin()
                self.assertFalse(tmp.exists(), '编译超时应清理 .tmp')

                with patch.object(vision.subprocess, 'run', return_value=subprocess.CompletedProcess(['swiftc'], 0, '', '')), self.assertRaises(act.Failed):
                    vision._ensure_bin()

                def fake_ok(args, **more):
                    tmp.write_text('bin', encoding='utf-8')
                    return subprocess.CompletedProcess(args, 0, '', '')
                with patch.object(vision.subprocess, 'run', side_effect=fake_ok) as mocked:
                    self.assertEqual(vision._ensure_bin(), target)
                    self.assertEqual(vision._ensure_bin(), target)
                    self.assertEqual(mocked.call_count, 1, '已编译且哈希一致时不重复编译')


if __name__ == '__main__':
    unittest.main()
