"""对着手机说，让电脑翻页：翻哪一页、送不到时怎么说。听懂了没由模型定，这里写好答案。"""
import json
import unittest
from unittest.mock import patch

from tower_plugins.voice.ui import mirror_voice_far as far
from tests.test_voice_web import VoiceWeb as Web, routes

OPENED = dict(spoken='打开论文完善', open='/s/w1:p1', far=True)


class Far(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        far._desks.clear()
        far._order = None
        self.enterContext(patch.object(far.time, 'monotonic', side_effect=lambda: self.now))
        self.enterContext(patch.object(far, 'log'))

    def test_opens_on_the_computer(self):
        far.seen('desk', 0)
        self.assertEqual(far.place(OPENED, 'phone'), dict(spoken='电脑上打开论文完善'), '不带 open：手机不翻')
        self.assertEqual(far.take('desk'), '/s/w1:p1')
        self.assertIsNone(far.take('desk'), '只翻一次')
        self.assertEqual(far.place(dict(spoken='打开论文完善', open='/s/w1:p1'), 'phone')['open'], '/s/w1:p1', '没说电脑，翻说话的这台')
        self.assertEqual(far.place(dict(spoken='已发给论文完善'), 'phone'), dict(spoken='已发给论文完善'))
        self.assertIsNone(far.take('desk'))

    def test_goes_to_the_page_in_use(self):
        far.seen('old', 40)
        far.seen('used', 3)
        self.assertTrue(far.send('/quota'))
        self.assertIsNone(far.take('old'))
        self.assertEqual(far.take('used'), '/quota')
        far.send('/quota')
        self.now += 11
        self.assertIsNone(far.take('used'), '过后才来取的不算')

    def test_no_computer_page_on_screen(self):
        self.assertEqual(far.place(OPENED, 'phone'), dict(spoken=far.AWAY))
        far.seen('desk', 0)
        self.now += 9
        self.assertEqual(far.place(OPENED, 'phone'), dict(spoken=far.AWAY))

    def test_a_page_that_left_is_not_turned(self):
        far.seen('gone', 0)
        far.seen('next', 5)
        far.seen('gone', None)
        self.assertTrue(far.send('/quota'))
        self.assertEqual(far.take('next'), '/quota')
        far.seen('next', None)
        self.assertFalse(far.send('/quota'))

    def test_said_to_the_computer_itself(self):
        far.seen('desk', 0)
        self.assertEqual(far.place(OPENED, 'desk'), dict(spoken='打开论文完善', open='/s/w1:p1'))

    def test_front_understood_it(self):
        reply = dict(spoken='电脑上打开论文完善', turn='t', busy=False, open='/s/w1:p1', far=True)
        self.assertEqual(far.settle(reply, 'phone'), dict(spoken=far.AWAY, turn='t', busy=False))
        self.assertEqual(far.settle(reply, 'phone', '要发给论文吗？')['spoken'], far.AWAY+'。要发给论文吗？', '一起念的确认语不能丢')
        far.seen('desk', 0)
        self.assertEqual(far.settle(dict(reply, busy=True), 'phone'), dict(spoken='电脑上打开论文完善', turn='t', busy=True))
        self.assertIsNone(far.take('desk'), '还没答完不翻')
        self.assertEqual(far.settle(reply, 'phone'), dict(spoken='电脑上打开论文完善', turn='t', busy=False))
        self.assertEqual(far.take('desk'), '/s/w1:p1')
        self.assertEqual(far.settle(reply, 'desk')['open'], '/s/w1:p1')
        self.assertEqual(far.settle(dict(reply, far=False), 'phone')['open'], '/s/w1:p1')
        self.assertIsNone(far.take('desk'))


class FarWeb(Web):
    """整条路：电脑页面报到，手机说一句，电脑来取。"""
    def test_phone_turns_the_computer(self):
        far._desks.clear()
        pane = dict(pane_id='w1:p1', channel='web', agent='pi', was='w1:p0')
        look = lambda page, tail: json.loads(self.ask('/voice/m?mini=1'+tail, page))
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.front, 'panes', return_value=[]), patch.object(routes.front, 'renew_later'), \
             patch.object(routes, '_active', 'phone'), patch.object(routes, '_news', return_value=None), patch.object(routes.audio.windows, 'resume'), patch.object(routes.record, 'left'), \
             patch.object(routes.direct, 'handle', return_value=OPENED), patch.object(routes.mirror_send, 'send') as send:
            self.assertNotIn('near', look('phone', ''))
            self.assertEqual(look('desk', '&far=1&desk=0'), dict(go=None, near=True, desk=True, desk_muted=None, desk_wake=None))
            self.assertEqual(self.post('talk', json.dumps(dict(text='在电脑上打开论文完善', pane_id='w1:p1')), **{'X-Voice-Page': 'phone'}), 200)
            got = json.loads(self.payload)
            self.assertEqual((got['spoken'], got.get('open')), ('电脑上打开论文完善', None))
            self.assertEqual(look('desk', '&far=1&desk=3'), dict(go='/s/w1:p1', near=True, desk=True, desk_muted=None, desk_wake=None))
            self.assertEqual(look('desk', '&far=1&desk=3')['go'], None)
            look('desk', '&far=1&desk=gone')
            self.assertEqual(self.post('talk', json.dumps(dict(text='在电脑上打开论文完善', pane_id='w1:p1')), **{'X-Voice-Page': 'phone'}), 200)
            self.assertEqual(json.loads(self.payload)['spoken'], far.AWAY)
            send.assert_not_called()

    def test_the_ball_outside_tower_is_on_the_computer(self):
        """桌面上悬浮的那颗就在电脑上：不登记成页面，「在电脑上打开」和「打开」一样由它自己带去主窗口，也不必催主窗口每秒来问。"""
        reply = dict(open='/quota', far=True, spoken='打开额度', turn=1)
        with patch.object(far, 'log'):
            self.assertEqual(far.settle(reply, 'float_x')['open'], '/quota')
        self.assertFalse(far.near('float_x'))
        self.assertFalse(far._desks)

    def ask(self, path, page):
        import http.client
        conn = http.client.HTTPConnection(self.host, timeout=5)
        conn.request('GET', path, headers={'X-Voice-Page': page})
        body = conn.getresponse().read()
        conn.close()
        return body


del Web


if __name__ == '__main__':
    unittest.main()
