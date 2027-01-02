"""会话有确认框时，用户的话先存着，框没了按先后补发；读框里问什么只读不点。"""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/central-hub/scripts'))
from tests import voice_judge_fake
from tower_app.features.sessions import session_wake
from tower_app.features.web.chat import mirror_send
from tower_app.features.web.core import mirror_approve
from tower_plugins.voice.talk import voice_dispatch as dispatch, voice_follow as follow, voice_held as held

BLOCKED = 409, '会话在等确认，请先处理确认框再发送'
SENT = 202, '已发送'


class Held(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, TOWER_VOICE_CONFIRM_DIR=str(root/'tokens'), TOWER_VOICE_TESTBOX_DIR=str(root), TOWER_VOICE_FOLLOW_DIR=str(root/'follow'),
                                     TOWER_TASKS_FILE=str(root/'tasks.json'), TOWER_BOARD_STATUS_DIR=str(root), TOWER_LOG_DIR=str(root)))
        self.rows = [dict(pane_id='w1:p1', agent='pi', label='#B 测试一', terminal_id='t1', agent_session={'value': 's1'}),
                     dict(pane_id='w1:p2', agent='pi', label='#C 测试二', terminal_id='t2', agent_session={'value': 's2'})]
        self.enterContext(patch.object(dispatch, 'panes', side_effect=lambda: self.rows))
        self.enterContext(patch.object(dispatch, 'hubs', side_effect=lambda: {row['pane_id']: 'personal' for row in self.rows}))
        self.prompts = [('greet', '你是语音前台')]
        self.enterContext(patch.object(dispatch, '_prompts', side_effect=lambda: list(self.prompts)))
        self.replies = {}
        self.send = self.enterContext(patch.object(dispatch, '_send', side_effect=lambda pane, *_: self.replies.get(pane['id'], SENT)))
        self.typed = self.enterContext(patch.object(mirror_send, 'draft', return_value=''))
        self.box = self.enterContext(patch.object(mirror_send, 'prompting', return_value=False))
        self.enterContext(patch.dict(held._drafts, clear=True))
        voice_judge_fake.install(self)
        dispatch.hear('跟测试一说')
        self.prompts.append(('1', '跟测试一说'))

    def sent(self):
        return [call.args[1] for call in self.send.call_args_list]

    def news(self):
        got = dispatch.news()
        if got:
            follow.take(got['ids'], asked=True)
        return got and got['text']

    def hold(self, *texts, target='B', pane='w1:p1'):
        self.replies[pane] = BLOCKED
        got = [dispatch.send_to_session(target, text)[1] for text in texts]
        self.send.reset_mock()
        return got

    def test_blocked_words_wait_and_go_out_in_order(self):
        first, second = self.hold('收尾太慢了', '是不是怕我停顿')
        self.assertTrue(first['ok'] and first['held'] and second['held'])
        self.assertIn('先存着', first['spoken'])
        self.assertNotIn('已发给', first['spoken'])
        self.assertIn('还存着', dispatch.compose('发了没'))
        held.flush()
        self.assertEqual(self.sent(), ['收尾太慢了'], '框还在：只试最早那句')
        self.assertIsNone(self.news())
        self.replies.clear()
        self.send.reset_mock()
        held.flush()
        held.flush()
        held.flush()
        self.assertEqual(self.sent(), ['收尾太慢了', '是不是怕我停顿'], '各发一次，不重发')
        self.assertIn('已经发给测试一', self.news())
        self.assertNotIn('还存着', dispatch.compose('发了没'))

    def test_new_words_do_not_jump_the_queue(self):
        self.hold('先说的')
        self.replies.clear()
        self.assertTrue(dispatch.send_to_session('B', '后说的')[1]['held'])
        self.send.assert_not_called()
        self.assertEqual(dispatch.send_to_session('C', '别的会话')[1]['spoken'], '已发给测试二')

    def test_someone_else_in_that_window_never_gets_it(self):
        for change in (dict(agent_session={'value': 'new'}), dict(terminal_id='t9'), None):
            with self.subTest(change=change):
                was = self.rows
                self.hold('机密的事')
                self.rows = [dict(was[0], **change), was[1]] if change else [was[1]]
                self.replies.clear()
                held.flush()
                self.send.assert_not_called()
                self.assertIn('没发出去', self.news())
                self.assertEqual(held.rows(), [])
                self.rows = was

    def test_renamed_is_still_the_same_session(self):
        self.hold('继续')
        self.rows = [dict(self.rows[0], label='#B 新名字'), self.rows[1]]
        self.replies.clear()
        held.flush()
        self.assertEqual(self.sent(), ['继续'])

    def test_too_old_is_told_not_sent(self):
        self.hold('继续')
        self.replies.clear()
        now = time.time()
        with patch.object(held.time, 'time', return_value=now+held.KEEP_S+1):
            held.flush()
            self.send.assert_not_called()
            self.assertIn('要发就再说一遍', self.news())

    def test_woken_in_the_wrong_place_says_not_sent_and_never_retries(self):
        """叫醒了却没回到原来的隔离工作区：确定没发，照实说；也不自动再发进去。"""
        self.hold('改代码')
        self.replies['w1:p1'] = 409, session_wake.STRAYED+'它已经不在了。这条没发出去'
        held.flush()
        self.replies.clear()
        held.flush()
        self.assertEqual(self.sent(), ['改代码'])
        news = self.news()
        self.assertIn('没发出去', news)
        self.assertNotIn('不确定', news)

    def test_unsure_is_never_sent_twice(self):
        self.hold('继续')
        self.replies['w1:p1'] = 504, '结果未确认'
        held.flush()
        held.flush()
        self.assertEqual(self.sent(), ['继续'])
        self.assertIn('不确定', self.news())
        self.hold('再继续')                      # 发到一半服务重启
        path = next(held._folder().glob('*.json'))
        path.rename(path.with_suffix('.taken'))
        self.replies.clear()
        held.flush()
        self.send.assert_not_called()
        self.assertIn('不确定', self.news())

    def test_enter_that_did_not_take_is_not_typed_again(self):
        """字已经打进去、回车像是没按进去：说不准到底发没发，不再发第二遍。"""
        for words in ('回车没按进去，这条没发出，终端输入框已清空', mirror_send.LEFT_IN_BOX, mirror_send.LEFT_MULTILINE):
            with self.subTest(words):
                self.hold('继续')
                self.replies['w1:p1'] = 409, words
                held.flush()
                held.flush()
                self.assertEqual(self.sent(), ['继续'])
                self.assertIn('给测试一存着的那句，不确定', self.news())
                self.assertEqual(held.rows(), [])
                self.replies.clear()

    def test_nothing_moves_while_the_box_is_open(self):
        """框开着时不碰存着的那份：这时重启，话还在。"""
        self.hold('继续')
        self.box.return_value = True
        self.replies.clear()
        held.flush()
        self.send.assert_not_called()
        self.assertEqual([item['text'] for item in held.rows()], ['继续'])
        self.assertEqual(list(held._folder().glob('*.taken')), [])

    def test_words_said_while_one_is_going_out_come_after_it(self):
        self.hold('先说的')
        self.replies.clear()
        going, go, order = threading.Event(), threading.Event(), []

        def slow(pane, text, *_):
            if text == '先说的':
                going.set()
                go.wait(5)
            order.append(text)
            return SENT
        self.send.side_effect = slow
        first = threading.Thread(target=held.flush)
        first.start()
        self.assertTrue(going.wait(5))
        second = threading.Thread(target=dispatch.send_to_session, args=('B', '后说的'))
        second.start()
        time.sleep(.2)
        self.assertEqual(order, [], '前一句还在路上，后一句等着')
        go.set()
        first.join(5)
        second.join(5)
        self.assertEqual(order, ['先说的', '后说的'])

    def test_renamed_session_keeps_the_order(self):
        self.hold('先说的')
        self.rows = [dict(self.rows[0], label='#B 新名字'), self.rows[1]]
        self.replies.clear()
        self.assertTrue(dispatch.send_to_session('B', '后说的')[1]['held'])
        self.send.assert_not_called()

    def test_told_even_when_only_asked_news_is_wanted(self):
        """选了「问了才念」，自己的话有没有送到也要说；别的结果照旧不念。"""
        follow.set_scope('ask')
        self.assertTrue(follow.hushed())
        self.hold('继续')
        self.replies.clear()
        held.flush()
        self.assertFalse(follow.hushed())
        got = dispatch.news()
        self.assertTrue(got['say'] and follow.take(got['ids']))
        self.assertTrue(follow.hushed())

    def test_bad_news_waits_for_him(self):
        """没发出去的隔很久才来领也照念，不念成「那个会话已经关了」；发成了的隔久了就不念。"""
        now = time.time()
        self.hold('继续')
        self.replies['w1:p1'] = 504, '结果未确认'
        held.flush()
        self.hold('再来', target='C', pane='w1:p2')
        self.replies.pop('w1:p2')
        held.flush()
        with patch.object(follow.time, 'time', return_value=now+follow.SAY_S+60):
            words = self.news()
            self.assertIn('不确定', words)
            self.assertNotIn('已经', words)
            self.assertNotIn('已经', self.news() or '', '会话自己的结果照常念')

    def test_one_broken_session_does_not_hold_the_rest(self):
        self.hold('继续')
        self.hold('再来', target='C', pane='w1:p2')
        self.replies.clear()
        self.send.side_effect = lambda pane, *_: 1/0 if pane['id'] == 'w1:p1' else SENT
        held.flush()
        self.assertEqual([call.args[0]['id'] for call in self.send.call_args_list], ['w1:p1', 'w1:p2'])
        held.flush()
        self.assertIn('不确定', self.news())
        self.assertEqual(self.send.call_count, 2)

    def test_refused_is_not_called_unsure(self):
        self.hold('继续')
        self.replies['w1:p1'] = 403, '这个会话不能发'
        held.flush()
        self.assertIn('收不了', self.news())

    def test_his_own_typing_is_not_wiped(self):
        self.hold('继续')
        self.replies.clear()
        self.typed.return_value = '我正在打'
        now = time.time()
        with patch.object(held.time, 'time', side_effect=lambda: now):
            held.flush()
            now += held.DRAFT_S-1
            held.flush()
            self.typed.return_value = '我正在打字'
            now += 5
            held.flush()
            self.send.assert_not_called()
            now += held.DRAFT_S+1
            held.flush()
        self.assertEqual(self.sent(), ['继续'], '很久没动的旧稿不挡')

    def test_can_be_called_off(self):
        self.hold('继续', '再快点')
        self.assertEqual(dispatch.unsend('B')['spoken'], '好，不发了')
        self.replies.clear()
        held.flush()
        self.send.assert_not_called()
        self.assertIn('没有存着', dispatch.unsend('B')['spoken'])

    def test_other_failures_are_still_said(self):
        self.replies['w1:p1'] = 409, '读不到终端输入框，暂未发送'
        self.assertFalse(dispatch.send_to_session('B', '继续')[1]['ok'])
        self.assertEqual(held.rows(), [])

    def test_what_the_box_asks_is_only_read(self):
        card = dict(q='要运行这条命令吗？', opts=[dict(n=1, t='是'), dict(n=2, t='不')])
        with patch.object(mirror_send, 'prompting', return_value=True), patch.object(mirror_approve, 'card', return_value=card), patch.object(mirror_approve, 'choose') as choose:
            got = dispatch.box_of('B')
        self.assertEqual((got['问什么'], got['选项']), ('要运行这条命令吗？', ['是', '不']))
        choose.assert_not_called()
        with patch.object(mirror_send, 'prompting', return_value=False):
            self.assertIn('没有确认框', dispatch.box_of('B')['words'])
        self.prompts.append(('2', '别处来的'))
        self.assertFalse(dispatch.box_of('B')['ok'], '不是他刚问的不读')

    def test_preview_never_sends(self):
        with patch.object(held.mirror_preview, 'starts_background_workers', return_value=False), patch.object(held.threading, 'Thread') as thread:
            held.ensure()
        thread.assert_not_called()


if __name__ == '__main__':
    unittest.main()
