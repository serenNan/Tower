"""打开浏览器收藏：名字对得上直接开，听走样的让模型认，认不出就照实说。全程不碰真浏览器。"""
import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from tests.test_voice_mac import Fake
from tower_plugins.voice.talk.mac import marks

marks_pick = marks._pick


def link(name, url):
    return dict(type='url', name=name, url=url)


class Marks(Fake):
    def setUp(self):
        super().setUp()
        self.chrome = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(marks, 'CHROME', self.chrome))
        self.pick = self.enterContext(patch.object(marks, '_pick', return_value=-1))
        self.save([link('装修直播', 'https://live.example.com/1'), dict(type='folder', name='夹', children=[link('做菜一', 'https://a.example.com'), link('做菜二', 'https://b.example.com')]),
                   link('小脚本', 'javascript:alert(1)')])

    def save(self, rows, who='Profile 2'):
        (self.chrome/who).mkdir(exist_ok=True)
        (self.chrome/'Local State').write_text(json.dumps(dict(profile=dict(last_used=who))))
        (self.chrome/who/'Bookmarks').write_text(json.dumps(dict(roots=dict(bookmark_bar=dict(type='folder', children=rows), sync='x'))))

    def test_named_opens_at_once(self):
        for said in ('装修直播', '「装修」'):
            self.assertEqual(self.say('打开收藏 '+said), dict(ok=True, spoken='打开收藏的装修直播'))
            self.assertEqual(self.did('open'), [['-a', 'Google Chrome', 'https://live.example.com/1']])
        self.pick.assert_not_called()

    def test_misheard_is_left_to_the_model(self):
        self.pick.return_value = 0
        self.assertEqual(self.say('打开收藏 「庄秀直播间」')['spoken'], '打开收藏的装修直播')
        self.assertEqual(self.pick.call_args.args[1][0], '装修直播', '最像的排最前')

    def test_pinyin_in_the_name_still_matches(self):
        self.save([link('Zhuangxiu直播', 'https://live.example.com/1'), link('天气', 'https://c.example.com')])
        self.pick.return_value = 0
        self.assertTrue(self.say('打开收藏 装修直播间')['ok'])
        self.assertEqual(self.pick.call_args.args[1], ['Zhuangxiu直播'])

    def test_not_sure_opens_nothing(self):
        for said, words in (('做菜', '有2个收藏带做菜：做菜一、做菜二，要哪个'), ('钓鱼', '收藏里没找到钓鱼')):
            self.assertEqual(self.say('打开收藏 '+said), dict(ok=False, spoken=words))
            self.assertEqual(self.did('open'), [])
        self.pick.return_value = None
        self.assertIn('没来得及', self.say('打开收藏 庄秀直播间')['spoken'])
        (self.chrome/'Local State').unlink()
        self.assertEqual(self.say('打开收藏 装修直播'), dict(ok=False, spoken='没读到浏览器的收藏'))

    def test_locked_phone_does_not_open(self):
        self.assertIn('先解锁', self.say('打开收藏 装修直播', locked=True)['spoken'])
        self.assertEqual(self.did('open'), [])

    def test_reads_the_answer(self):
        self.enterContext(patch.object(marks, '_pick', marks_pick))
        for line, want in {'装修｜1': 0, '没有｜没有': -1, '装修｜9': None, '不知道': None}.items():
            with patch.object(marks.judge, 'quick', side_effect=lambda what, rule, asked, read: read(line)):
                self.assertEqual(marks._pick('装修', ['装修直播', '做菜']), want, line)


del Fake      # 不把别处的用例再跑一遍
