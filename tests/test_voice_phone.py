import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

from tower_plugins.voice.talk import voice_phone as phone


class Bridge(BaseHTTPRequestHandler):
    """假电话桥：先空等几轮再来电，按剧本交回用户的话。"""
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/mode':
            return self.answer({'wake': False})
        self.server.waits += 1
        ring = self.server.redial or self.server.waits == self.server.ring_at
        self.server.redial = False
        self.answer({'incoming': True} if ring else {'timeout': True})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if self.path == '/converse':
            self.server.said.append(body['text'])
            self.server.redial = self.server.redial or body['text'] == self.server.redial_on
            self.answer(self.server.script.pop(0) if self.server.script else {'ended': True})
        else:
            self.server.hangups += 1
            self.answer({'ok': True})

    def answer(self, data):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())


class Phone(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.server = HTTPServer(('127.0.0.1', 0), Bridge)
        self.server.waits, self.server.ring_at, self.server.hangups = 0, 1, 0
        self.server.redial, self.server.redial_on = False, None
        self.server.said, self.server.script = [], []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.state = self.root/'front.json'
        self.state.write_text('{"channel":"phone"}')
        self.enterContext(patch.dict(os.environ, TOWER_LOG_DIR=str(self.root), TOWER_VOICE_FRONT_STATE=str(self.state),
                                     TOWER_VOICE_CONFIRM_DIR=str(self.root/'confirm'), TOWER_VOICE_FOLLOW_DIR=str(self.root/'follow'),
                                     TOWER_PHONE_BRIDGE_URL='http://127.0.0.1:%d' % self.server.server_port))
        os.environ.pop('TOWER_PREVIEW', None)
        self.enterContext(patch.object(phone.bridge, 'ROOT', self.root))
        self.enterContext(patch.object(phone, 'RETRY_S', 0.01))
        self.enterContext(patch.object(phone, 'POLL_S', 0.01))
        self.pane = dict(pane_id='w1:p2', channel='phone', agent='pi')
        self.enterContext(patch.object(phone.front, 'find_front_pane', side_effect=lambda: self.pane))
        self.send = self.enterContext(patch.object(phone.dispatch, '_send', return_value=(202, '')))
        self.personal = self.enterContext(patch.object(phone.dispatch, '_everyone', return_value=[]))
        self.reply = self.enterContext(patch.object(phone.audio, 'latest_reply', side_effect=self.latest))
        self.addCleanup(self.finish)

    def latest(self, pane, after=None, prompt=None):
        done = dict(turn='t', last_id='x', busy=False, spoken=f'答{prompt}')
        return done

    def finish(self):
        self.state.unlink(missing_ok=True)
        self.until(lambda: not phone.listening())

    def until(self, check):
        deadline = time.monotonic()+20
        while not check():
            self.assertLess(time.monotonic(), deadline, '等待超时')
            time.sleep(0.01)

    def ended(self):
        log = self.root/'voice-assistant.log'
        return log.exists() and '电话结束' in log.read_text()

    def test_redial_during_answer(self):
        # 等模型回答时用户挂断又重拨：不能挂掉新电话，也不能把旧回答和旧确认带进新电话
        self.server.script = [{'user': '第一问'}, {'user': '确认'}, {'ended': True}]
        self.reply.side_effect = lambda pane, after=None, prompt=None: (
            prompt and setattr(self.server, 'redial', True), self.latest(pane, after, prompt))[1]
        clear = self.enterContext(patch.object(phone.dispatch.pending, 'clear'))
        phone.ensure()
        self.until(self.ended)
        self.assertEqual(self.server.said[1], self.server.said[0])
        self.assertEqual(self.server.hangups, 0)
        self.assertGreaterEqual(clear.call_count, 3)       # 开始、换通话、结束各清一次

    def test_old_confirm_never_crosses_calls(self):
        phone.dispatch.pending.create(prompt='旧指令', identity=['w1:p9'], name='B', text='部署')
        self.server.script = [{'user': '确认'}, {'ended': True}]
        with patch.object(phone.dispatch, 'confirm') as confirm:
            phone.ensure()
            self.until(self.ended)
        confirm.assert_not_called()

    def test_first_words_of_new_call_cannot_release_old_order(self):
        # 旧通话里挂起一条，收听时用户重拨，新电话第一句就是「确认」
        def script(pane, after=None, prompt=None):
            if prompt:
                phone.dispatch.pending.create(prompt='旧指令，确认执行吗？', identity=['w1:p9'], name='B', text='部署')
            return self.latest(pane, after, prompt)

        self.reply.side_effect = script
        self.server.redial_on = '旧指令，确认执行吗？'
        self.server.script = [{'user': '派个活'}, {'user': '确认'}, {'ended': True}]
        with patch.object(phone.dispatch, 'confirm') as confirm:
            phone.ensure()
            self.until(self.ended)
        self.assertEqual(self.server.said[1], '旧指令，确认执行吗？')
        confirm.assert_not_called()

    def test_error_then_normal_end_does_not_hang_up(self):
        self.server.script = [{'ok': False, 'error': 'x'}, {'ended': True}]
        phone.ensure()
        self.until(self.ended)
        self.assertEqual(self.server.hangups, 0)

    def test_unknown_call_state_drops_old_order(self):
        # 查不清是否换了通话时按换了处理：宁可让用户重说，也不放行旧指令
        create = lambda say: phone.dispatch.pending.create(prompt='旧', identity=['w1:p9'], name='B', text='部署')
        heard = iter([{'user': '确认', 'ok': True}, {'ended': True, 'ok': True}])
        with patch.object(phone.bridge, 'converse', side_effect=lambda say: (create(say), next(heard))[1]), \
                patch.object(phone.bridge, 'new_call', return_value=None), \
                patch.object(phone.dispatch, 'confirm') as confirm:
            phone._talk()
        confirm.assert_not_called()
        self.assertEqual(self.send.call_args.args[1], '确认')

    def test_redial_during_errors_is_answered_not_hung_up(self):
        error = {'ok': False, 'error': 'x'}
        self.server.script = [error, error, error, {'user': '新问题'}, {'ended': True}]
        original = phone.bridge.converse
        def converse(say):
            if len(self.server.said) == 2:
                self.server.redial = True
            return original(say)

        with patch.object(phone.bridge, 'converse', side_effect=converse):
            phone.ensure()
            self.until(self.ended)
        self.assertEqual(self.server.hangups, 0)
        self.assertEqual(self.server.said[3], self.server.said[0])
        self.assertEqual(self.server.said[4], '答新问题')

    def test_errors_with_unknown_call_state_never_hang_up(self):
        error = {'ok': False, 'error': 'x'}
        heard = iter([error]*6+[{'ended': True, 'ok': True}])
        with patch.object(phone.bridge, 'converse', side_effect=lambda say: next(heard)), \
                patch.object(phone.bridge, 'new_call', return_value=None):
            phone._talk()
        self.assertEqual(self.server.hangups, 0)
        self.assertIsNone(next(heard, None))      # 一直重试到电话桥恢复并说明通话已结束

    def test_crashed_front_stops_listener(self):
        self.pane = None
        phone.ensure()
        self.until(lambda: not any(t.name == 'voice-phone' for t in threading.enumerate()))
        self.assertFalse(phone.listening())
        self.pane = dict(pane_id='w1:p2', channel='phone', agent='pi')
        self.server.ring_at = -1
        phone.ensure()
        self.until(phone.listening)

    def test_answers_after_long_idle(self):
        self.server.ring_at = 65        # 跨过两轮以上等待，模拟长时间没人打
        self.server.script = [{'user': '第一问'}, {'timeout': True}, {'user': '第二问'}, {'ended': True}]
        phone.ensure()
        self.until(self.ended)
        self.assertEqual(self.server.said[1:], ['答第一问', '', '答第二问'])
        self.assertTrue(self.server.said[0])
        self.assertTrue(phone.listening())     # 挂断后继续等下一通
        self.assertNotIn('第一问', (self.root/'voice-assistant.log').read_text())

    def test_single_listener_and_stop(self):
        self.server.ring_at = -1
        for _ in range(5):
            phone.ensure()
        self.until(phone.listening)
        self.assertEqual(sum(t.name == 'voice-phone' for t in threading.enumerate()), 1)
        self.state.write_text('{"channel":"web"}')
        self.until(lambda: not any(t.name == 'voice-phone' for t in threading.enumerate()))
        self.assertFalse(phone.listening())
        phone.ensure()
        self.assertFalse(any(t.name == 'voice-phone' for t in threading.enumerate()))

    def test_preview_never_listens(self):
        with patch.dict(os.environ, TOWER_PREVIEW='1'):
            phone.ensure()
        self.assertFalse(phone.listening())
        self.assertEqual(self.server.waits, 0)

    def test_offline_bridge_recovers(self):
        with patch.dict(os.environ, TOWER_PHONE_BRIDGE_URL='http://127.0.0.1:1'):
            phone.ensure()
            time.sleep(0.1)
            self.assertFalse(phone.listening())
        self.until(phone.listening)

    def test_confirm_is_handled_before_front(self):
        self.server.script = [{'user': '确认'}, {'ended': True}]
        with patch.object(phone.dispatch, 'decide', return_value='已发给测试线') as decide:
            phone.ensure()
            self.until(self.ended)
        decide.assert_called_once_with('确认', cut=False, hush=False)
        self.assertEqual(self.server.said[1], '已发给测试线')
        self.send.assert_not_called()

    def test_pending_prompt_is_spoken(self):
        self.server.script = [{'user': '给测试线发部署'}, {'ended': True}]
        with patch.object(phone.dispatch.pending, 'current', return_value={'prompt': '确认执行吗？'}), patch.object(phone.dispatch.pending, 'told') as told, \
                patch.object(phone.dispatch, 'decide', return_value=None):
            phone.ensure()
            self.until(self.ended)
        self.assertEqual(self.server.said[1], '确认执行吗？')
        told.assert_called_once()                      # 念出去了，接着说的「确认」才算数

    def test_results_not_spoken_until_asked(self):
        phone.dispatch.follow.set_scope('ask')
        with patch.object(phone.dispatch, 'news', return_value=dict(ids=['a'*32], text='论文完善：图改好了')) as news:
            self.assertIsNone(phone._news())
            news.assert_not_called()

    def test_asked_result_is_returned_when_unheard(self):
        item = dict(ids=['a'], text='论文完善：图改好了')
        for script, changed, spoken in (([{'ended': True}], False, True), ([{'timeout': True}, {'ended': True}], True, False)):
            self.server.said.clear()
            self.server.script = [{'user': '做完了吗'}, *script]
            with self.subTest(changed=changed), patch.object(phone.dispatch, 'asked', side_effect=[item]), \
                    patch.object(phone, '_switched', return_value=changed), patch.object(phone, '_news', return_value=None), \
                    patch.object(phone.dispatch.follow, 'back') as back:
                with patch.object(phone, '_wanted', return_value=True):
                    phone._talk()
                self.assertEqual(item['text'] in self.server.said, spoken)
                back.assert_called_once_with(['a'])                  # 刚开口就挂断、或换了一通电话：还回去

    def test_interrupted_result_is_completed_by_front(self):
        self.server.script = [{'user': '做完了吗', 'interrupted': True, 'unplayed': '图改好了'}, {'ended': True}]
        with patch.object(phone.dispatch, 'asked') as asked, patch.object(phone, '_ask', return_value='补上了') as ask, \
                patch.object(phone, '_switched', return_value=False), patch.object(phone, '_wanted', return_value=True):
            phone._talk()
        asked.assert_not_called()                  # 上一条没播完：交给前台连没播完的一起答，不拿新结果顶掉
        self.assertIn('没播完的是：图改好了', ask.call_args.args[0])

    def test_asked_result_heard_once(self):
        self.server.script = [{'user': '做完了吗'}, {'timeout': True}, {'ended': True}]
        with patch.object(phone.dispatch, 'asked', side_effect=[dict(ids=['a'], text='论文完善：图改好了')]), \
                patch.object(phone, '_switched', return_value=False), patch.object(phone, '_news', return_value=None), \
                patch.object(phone, '_wanted', return_value=True), patch.object(phone.dispatch.follow, 'back') as back:
            phone._talk()
        self.assertEqual(self.server.said.count('论文完善：图改好了'), 1)
        back.assert_not_called()

    def test_words_not_for_it_stay_silent(self):
        self.server.script = [{'user': '妈我等会儿下来'}, {'user': '进度'}, {'ended': True}]
        self.reply.side_effect = lambda pane, after=None, prompt=None: dict(self.latest(pane, after, prompt), spoken='。' if prompt and '妈' in prompt else '在跑')
        phone.ensure()
        self.until(self.ended)
        self.assertEqual(self.server.said[1:3], ['', '在跑'])

    def test_failures_are_spoken_and_bounded(self):
        self.send.return_value = 409, '会话在等确认'
        self.server.script = [{'user': '问'}, *[{'ok': False, 'error': 'x'}]*3]
        phone.ensure()
        self.until(self.ended)
        self.assertIn('会话在等确认', self.server.said[1])
        self.assertEqual(len(self.server.said), 4)
        self.assertEqual(self.server.hangups, 1)     # 连续出错才由我们挂断，不让用户对着空电话说话

    def test_result_is_told_between_questions(self):
        self.server.script = [{'user': '第一问'}, {'timeout': True}, {'ended': True}]
        news = [dict(ids=['a'], text='论文完善：图改好了'), None]
        with patch.object(phone.dispatch, 'news', side_effect=lambda: news.pop(0) if news else None), \
                patch.object(phone.dispatch.follow, 'take', return_value=True) as take:
            phone.ensure()
            self.until(self.ended)
        self.assertEqual(self.server.said[1:3], ['答第一问', '论文完善：图改好了'])   # 先答用户，再插播
        take.assert_called_once_with(['a'])

    def test_unheard_result_is_returned(self):
        news = [dict(ids=['a'], text='论文完善：图改好了')]
        self.server.script = [{'timeout': True}, {'ended': True}]
        with patch.object(phone.dispatch, 'news', side_effect=lambda: news.pop(0) if news else None), \
                patch.object(phone.dispatch.follow, 'take', return_value=True), patch.object(phone.dispatch.follow, 'back') as back:
            phone.ensure()
            self.until(self.ended)                 # 刚要念就断线
        back.assert_called_once_with(['a'])

    def test_user_words_are_recorded(self):
        self.server.script = [{'user': '让论文继续', 'unplayed': '半句'}, {'ended': True}]
        with patch.object(phone.dispatch, 'hear') as hear:
            phone.ensure()
            self.until(self.ended)
        self.assertEqual(hear.call_args.args[0], '让论文继续')
        self.assertEqual(hear.call_args.args[1], self.send.call_args.args[1])

    def test_names_and_status_on_the_phone(self):
        self.enterContext(patch.object(phone.dispatch, '_now', return_value='（现在）'))
        self.personal.return_value = [dict(personal=True, title='管家界面完善', awaiting='', last_line='', status='idle', busy=False)]
        with patch.object(phone, '_ask', return_value='好') as ask, patch.object(phone.dispatch, 'hear') as hear:
            phone._answer(dict(user='管家见面完善继续', unplayed='半句'))
        full = '用户说：「管家界面完善继续（你上一句没播完的是：半句，请一并简短补上）」（会话现状：'+phone.dispatch.LEGEND+'个人会话1个。停着1个：管家界面完善）'+'（现在）'+phone.dispatch.REMIND
        ask.assert_called_once_with(full)
        hear.assert_called_once_with('管家界面完善继续', full)

    def test_cut_in_is_not_an_agreement(self):
        """电话里插着嘴说的「可以」：记下是插的话，不算答应了前台刚问的；插一句「嗯」和网页一样先问清。"""
        diary = phone.diary
        diary.add('bot', '要不要我让它部署？')
        self.server.script = [{'user': '嗯。', 'interrupted': True, 'unplayed': '让它部署？'}, {'ended': True}]
        with patch.object(phone.dispatch, 'decide', return_value='要发就说「确认」') as decide, patch.object(diary, 'add', wraps=diary.add) as add:
            phone._talk()
        decide.assert_called_once_with('嗯。', cut=True, hush=True)
        self.assertTrue(next(call for call in add.call_args_list if call.args[0] == 'me').kwargs['cut'])

    def test_unplayed_is_carried(self):
        self.server.script = [{'user': '等等', 'interrupted': True, 'unplayed': '后半句'}, {'ended': True}]
        phone.ensure()
        self.until(self.ended)
        self.assertIn('等等', self.send.call_args.args[1])
        self.assertIn('后半句', self.send.call_args.args[1])
