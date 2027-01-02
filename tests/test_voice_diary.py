import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.parse import quote
from unittest.mock import patch

from tests.test_mirror_server import KEY, srv
from tests import test_voice_web
from tests.test_voice_web import routes
from tower_plugins.voice.talk import voice_diary as diary, voice_phone as phone


class Diary(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))/'voice-talk'
        self.enterContext(patch.dict(os.environ, TOWER_LOG_DIR=str(self.root.parent)))

    def lines(self):
        return [json.loads(line) for path in sorted(self.root.glob('*.jsonl')) for line in path.read_text().splitlines()]

    def test_every_line_is_kept_privately(self):
        for at in range(60):
            diary.add('me', f'第{at}句\n换行', via='手机听写')
        self.assertEqual(len(self.lines()), 60)
        self.assertEqual([item['text'] for item in diary.recent(30)][-1], '第59句\n换行')
        self.assertEqual(len(diary.recent(30)), 30)
        self.assertEqual(len({item['id'] for item in self.lines()}), 60)
        path = next(self.root.glob('*.jsonl'))
        self.assertEqual((path.stat().st_mode & 0o777, self.root.stat().st_mode & 0o777), (0o600, 0o700))

    def test_recent_reaches_into_yesterday(self):
        with patch.object(diary, '_today', return_value='2026-12-22'):
            diary.add('me', '昨天说的')
        with patch.object(diary, '_today', return_value='2026-12-23'):
            diary.add('bot', '今天**答的**')
        self.assertEqual([item['text'] for item in diary.recent(30)], ['昨天说的', '今天答的'])
        self.assertEqual(diary.days(), ['2026-12-23', '2026-12-22'])
        self.assertEqual([item['text'] for item in diary.read('2026-12-22')], ['昨天说的'])

    def test_an_answer_he_talked_past_is_kept_but_not_shown(self):
        """他接着说了新的，前一句的回答才到、也没人来取：只留底；页面又回来等它、或他没再说别的，照常显示。"""
        record = routes.record
        self.enterContext(patch.object(record, '_open', []))
        self.enterContext(patch.object(record, '_answered', []))
        for turn, (talked_past, back, read, shown) in enumerate(((True, False, False, False), (True, True, False, True), (False, False, False, True), (True, False, True, True))):
            with self.subTest(talked_past=talked_past, back=back, read=read):
                ask, reply = f'第{turn}问', f'第{turn}答'
                record.said(ask)
                record.asked(pane_id='w1:p1', after=str(turn), prompt=ask)
                if talked_past:
                    record.said('新的一句', '好')
                if back:
                    record.polled(str(turn), ask)
                record.answered(dict(turn=f't{turn}', text=reply), None, str(turn), ask, read)
                self.assertEqual(reply in [item['text'] for item in diary.recent(30)], shown)
                self.assertIn(reply, [item['text'] for item in self.lines()])
                self.assertEqual(any(reply in line for line in diary.unheard(True)), shown)

    def test_what_he_said_keeps_its_tail_for_the_front(self):
        """他接着说「这两个」，指的那样东西常在上一句后半截：截短了前台就只能猜。"""
        from tower_plugins.voice.ui import mirror_voice_record as record
        said = '你跟个人总管说一下，这几个助手能不能帮忙办一些生活上的事，比如说我想买一样东西，我想让它先上网店查一查价钱。'
        self.assertGreater(len(said), 50)
        record.said(said, '好，转给个人总管')
        self.assertIn('上网店查一查价钱', diary.unheard(False)[-1])
        record.said('开头'+'长'*400+'结尾（别的）', '好')
        line = diary.unheard(False)[-1]
        self.assertLess(len(line), 200)
        self.assertIn('开头', line)
        self.assertIn('结尾', line)
        self.assertNotIn('（', line)

    def test_kept_answer_shows_once_it_is_read_out_after_all(self):
        """代看时只留了底，页面后来又回来念了它：补记一次，不再重复；新的那句没送进去，不算说了别的。"""
        record = routes.record
        self.enterContext(patch.object(record, '_open', []))
        self.enterContext(patch.object(record, '_answered', []))
        record.asked(pane_id='w1:p1', after='1', prompt='问')
        record.said('旁人的话', None)
        for read, shown in ((False, 0), (False, 0), (True, 1), (True, 1), (False, 1)):
            record.answered(dict(turn='t', text='答案'), None, '1', '问', read)
            self.assertEqual([item['text'] for item in diary.recent(30)].count('答案'), shown)
        record.asked(pane_id='w1:p1', after='2', prompt='再问')
        record.said('没送进去', None, sent=False)
        record.answered(dict(turn='u', text='还是要看'), None, '2', '再问', False)
        self.assertIn('还是要看', [item['text'] for item in diary.recent(30)])

    def test_broken_line_or_disk_does_not_stop_the_talk(self):
        diary.add('me', '好的')
        with next(self.root.glob('*.jsonl')).open('a') as out:
            out.write('{坏了\n')
        with next(self.root.glob('*.jsonl')).open('a') as out:
            out.write('{"id":"半')
        diary.add('bot', '在')
        self.assertEqual([item['text'] for item in diary.recent(9)], ['好的', '在'])          # 断电留下半行，后面的还读得出
        with patch.object(diary.json, 'dumps', side_effect=OSError('满了')):
            diary.add('me', '丢了也不能报错')
        self.assertEqual(diary.read('../../etc/passwd'), [])

    def test_what_was_heard_before_fixing(self):
        diary.heard('让论文玩善继续', '让论文完善继续', '手机听写')
        self.assertEqual(diary.source('让论文完善继续'), dict(via='手机听写', raw='让论文玩善继续'))
        diary.heard('你跟论文玩善', '你跟论文完善', '手机听写')               # 分两截说的，拼起来也查得到原样
        diary.heard('说一声', '说一声', '手机听写')
        self.assertEqual(diary.source('你跟论文完善，说一声'), dict(via='手机听写', raw='你跟论文玩善，说一声'))
        self.assertEqual(diary.source('打的字'), dict(via='打字'))
        diary.heard('你好', '你好', '手机听写')                          # 听到但没发的，不能算到打的字头上
        self.assertEqual(diary.source('你好啊，我打的字'), dict(via='打字'))
        self.assertEqual(diary.source('打字的'), dict(via='打字'))
        diary.heard('一样', '一样', '电脑听写')
        self.assertEqual(diary.source('一样'), dict(via='电脑听写'))


class Recorded(test_voice_web.VoiceWeb):
    """网页和电话的每一问一答都落到记录里。"""
    def setUp(self):
        super().setUp()
        self.root = Path(os.environ['TOWER_LOG_DIR'])/'voice-talk'
        self.enterContext(patch.multiple(routes.record, _open=[], _answered=[], _told={}))

    lines = Diary.lines

    def said(self):
        return [(item['role'], item['text']) for item in self.lines()]

    def test_question_and_answer(self):
        head = {'X-Board-Token': srv.csrf(KEY)}
        pane = dict(pane_id='w1:p1', channel='web', agent='pi')
        busy, done = dict(turn='t', busy=True, text='想', spoken='想'), dict(turn='t', busy=False, text='三个在跑。细节在这', spoken='三个在跑')
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.mirror_send, 'send', return_value=(202, '已发送')), \
             patch.object(routes.dispatch, 'fix_names', side_effect=lambda text: text.replace('玩善', '完善')), \
             patch.object(routes.dispatch.pending, 'current', return_value=None), \
             patch.object(routes.audio, 'latest_reply', side_effect=[dict(turn=None, busy=False), busy, done, done]):
            self.assertEqual(self.post('heard', '{"text":"论文玩善做到哪了"}'), 200)
            self.assertEqual(self.post('talk', '{"text":"论文完善做到哪了","pane_id":"w1:p1"}'), 202)
            for _ in range(3):
                self.req('GET', '/voice/reply?pane_id=w1:p1&prompt='+quote('论文完善做到哪了'), **head)
        self.assertEqual(self.said(), [('me', '论文完善做到哪了'), ('bot', '三个在跑。细节在这')])          # 反复来问只记一次
        me, bot = self.lines()
        self.assertEqual((me['via'], me['raw'], bot['how']), ('手机听写', '论文玩善做到哪了', '前台'))
        self.assertGreaterEqual(bot['took'], 0)

    def test_words_not_meant_for_it(self):
        with patch.object(routes.front, 'find_front_pane', return_value=dict(pane_id='w1:p1', channel='web', agent='pi')), \
             patch.object(routes.dispatch.pending, 'current', return_value=None), \
             patch.object(routes.audio, 'latest_reply', return_value=dict(turn='q', busy=False, text='。', spoken='。')):
            self.req('GET', '/voice/reply?pane_id=w1:p1&prompt=x', **{'X-Board-Token': srv.csrf(KEY)})
        self.assertEqual([item.get('ignored') for item in self.lines()], [True])
        routes.diary.add('me', '今天吃什么')
        routes.diary.add('bot', '', ignored=True)
        self.assertEqual([(turn['role'], turn.get('ignored')) for turn in routes.diary.recent()], [('me', True)])       # 页面上标在用户那句，不多出一行空的

    def test_done_at_once_and_confirmed(self):
        with patch.object(routes.front, 'find_front_pane', return_value=dict(pane_id='w1:p1', channel='web', agent='pi')), \
             patch.object(routes.dispatch.pending, 'current', return_value=None), \
             patch.object(routes.direct, 'handle', return_value=dict(spoken='已发给论文')):
            self.assertEqual(self.post('talk', '{"text":"让论文继续","pane_id":"w1:p1"}'), 200)
        with patch.object(routes.dispatch, 'confirm', return_value=(200, dict(ok=True, spoken='已发给论文'))):
            self.assertEqual(self.post('confirm', '{"id":"a","accept":true}'), 200)
        self.assertEqual(self.said(), [('me', '让论文继续'), ('bot', '已发给论文'), ('me', '（点了确认）'), ('bot', '已发给论文')])
        self.assertEqual(self.lines()[1]['how'], '当场')

    def test_cut_in(self):
        pane = dict(pane_id='w1:p1', channel='web', agent='pi')
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.mirror_send, 'send', return_value=(202, '已发送')) as send, \
             patch.object(routes.audio, 'latest_reply', return_value=dict(turn='t', busy=False)), patch.object(routes.dispatch, '_everyone', return_value=[dict(personal=True, title='论文', awaiting='', last_line='', status='idle', busy=False)]):
            self.assertEqual(self.post('talk', json.dumps(dict(text='第三件是什么', pane_id='w1:p1', cut='还有三件事要你定'))), 202)
            self.assertIn('没念到的是：还有三件事要你定', send.call_args[0][1])
            self.assertEqual(routes.audio.said(send.call_args[0][1]), '第三件是什么')
            for words in ('停', '好了，别说了。', '知道了', '嗯'*40+'知道了'):          # 连着「嗯」也不能卡住
                self.assertEqual(self.post('talk', json.dumps(dict(text=words, pane_id='w1:p1', cut='还有'))), 200, words)
                self.assertEqual(json.loads(self.payload)['spoken'], '')
            self.assertEqual(self.post('talk', '{"text":"知道了","pane_id":"w1:p1"}'), 202)          # 没在念的时候说，照常交给前台
            self.assertEqual(self.post('talk', '{"text":"停","pane_id":"w1:p1","cut":5}'), 400)
        self.assertEqual([item.get('cut') for item in self.lines() if item['role'] == 'me'], [True]*5+[None])

    def test_answer_nobody_waited_for(self):
        pane, done = dict(pane_id='w1:p1', channel='web', agent='pi'), dict(turn='t', busy=False, text='三个在跑', spoken='三个在跑')
        with patch.object(routes.front, 'find_front_pane', return_value=pane), patch.object(routes.front, 'panes', return_value=[]), patch.object(routes.front, 'renew_later'), \
             patch.object(routes.mirror_send, 'send', return_value=(202, '已发送')), patch.object(routes.audio, 'latest_reply', return_value=done), patch.object(routes.bridge, 'status', return_value={}):
            self.assertEqual(self.post('talk', '{"text":"进度","pane_id":"w1:p1"}'), 202)
            self.req('GET', '/voice/m')
            self.assertEqual(len(self.lines()), 1)                    # 页面正等着，由它来取
            with patch.object(routes.record, 'LEFT_S', 0):
                self.req('GET', '/voice/m')
                self.req('GET', '/voice/m')
        self.assertEqual(self.said(), [('me', '进度'), ('bot', '三个在跑')])        # 说完就锁屏，答案也要记下

    def test_results_read_out(self):
        item = dict(ids=['a'*32], text='论文完善：图改好了')
        with patch.object(routes.dispatch, 'news', return_value=item), patch.object(routes.dispatch.follow, 'take', return_value=True), \
             patch.object(routes.front, 'panes', return_value=[]), patch.object(routes.front, 'find_front_pane', return_value=dict(pane_id='w1:p1', channel='web')), \
             patch.object(routes.front, 'renew_later'), patch.object(routes.bridge, 'status', return_value={}):
            self.req('GET', '/voice/m')
            for back in ({}, dict(back=True), {}):          # 领了没念成还回去、再领，只记一次
                self.assertEqual(self.post('told', json.dumps(dict(ids=item['ids'], **back))), 200)
                self.req('GET', '/voice/m')
            data = json.loads(self.req('GET', '/voice/m')[1])
        self.assertEqual(self.said(), [('news', '论文完善：图改好了')])
        self.assertEqual([(line['role'], line['text']) for line in data['log']], self.said())       # 语音页显示的就是这份记录，刷新、换前台都在

    def test_phone_talk(self):
        heard = [dict(ok=True, user='谁在等我'), dict(ok=True, ended=True)]
        with patch.object(phone, '_wanted', return_value=True), patch.object(phone, '_switched', return_value=False), patch.object(phone, '_news', return_value=None), \
             patch.object(phone, '_asked', return_value=None), patch.object(phone, '_answer', return_value='论文在等你'), patch.object(phone.bridge, 'converse', side_effect=heard):
            phone._talk()
        self.assertEqual(self.said(), [('me', '谁在等我'), ('bot', '论文在等你')])
        self.assertEqual(self.lines()[0]['via'], '电话')

    def test_phone_reads_results(self):
        item, heard = dict(ids=['a'*32], text='论文好了'), [dict(ok=True), dict(ok=True, user='论文好了没'), dict(ok=True), dict(ok=True, ended=True)]
        with patch.object(phone, '_wanted', return_value=True), patch.object(phone, '_switched', return_value=False), patch.object(phone, '_news', side_effect=[item, None, None]), \
             patch.object(phone, '_asked', return_value=item), patch.object(phone.bridge, 'converse', side_effect=[dict(ok=True), *heard]):
            phone._talk()
        self.assertEqual(self.said(), [('news', '论文好了'), ('me', '论文好了没'), ('news', '论文好了')])

    def test_two_questions_in_a_row(self):
        answers = {'第一问': dict(turn=None, busy=False), '第二问': dict(turn='b', busy=False, text='第二答')}
        with patch.object(routes.front, 'find_front_pane', return_value=dict(pane_id='w1:p1', channel='web', agent='pi')), patch.object(routes.front, 'panes', return_value=[]), \
             patch.object(routes.front, 'renew_later'), patch.object(routes.bridge, 'status', return_value={}), patch.object(routes.mirror_send, 'send', return_value=(202, '已发送')) as send, \
             patch.object(routes.audio, 'latest_reply', side_effect=lambda pane, after=None, prompt=None: answers.get(prompt, dict(turn=None, last_id='x'))) as look, patch.object(routes.record, 'LEFT_S', 0):
            for text in answers:
                self.assertEqual(self.post('talk', json.dumps(dict(text=text, pane_id='w1:p1'))), 202)
            self.req('GET', '/voice/m')
            answers['第一问'] = dict(turn='a', busy=False, text='第一答')
            self.req('GET', '/voice/m')
            self.assertEqual(self.said(), [('me', '第一问'), ('me', '第二问'), ('bot', '第二答'), ('bot', '第一答')])
            self.assertEqual([line.get('took') for line in self.lines()], [None]*4)             # 锁屏回来才取到的，不算等了多久
            send.return_value = (409, '没送到')
            self.assertEqual(self.post('talk', '{"text":"第三问","pane_id":"w1:p1"}'), 409)
            looked = look.call_count
            self.req('GET', '/voice/m')
            self.assertEqual(look.call_count, looked)                                            # 没发出去就不用等回答
        self.assertTrue(self.lines()[-1]['failed'])

    def test_a_nod_cut_in_is_asked_not_dropped(self):
        """问到一半他插一句「嗯」：以前当成叫它别念、那条就作废了；现在问清，那条还在。没有在等的，才是叫它别念。"""
        with patch.object(routes.front, 'find_front_pane', return_value=dict(pane_id='w1:p1', channel='web', agent='pi')), \
             patch.object(routes.dispatch, 'decide', return_value='要发就说「确认」，不发就说「取消」') as decide:
            self.assertEqual(self.post('talk', '{"text":"嗯。","pane_id":"w1:p1","cut":"确认吗"}'), 200)
            self.assertEqual(json.loads(self.payload)['spoken'], '要发就说「确认」，不发就说「取消」')
            self.assertTrue(decide.call_args.args[-1])
            decide.return_value = None
            self.post('talk', '{"text":"行了","pane_id":"w1:p1","cut":"后面还有"}')
        self.assertEqual(json.loads(self.payload)['spoken'], '')

    def test_what_he_is_answering(self):
        """他接着答的是哪句问话：插着嘴说的、中间念过进展的、隔久了的都不算。"""
        ask, yes = ('bot', '要不要我把这几条发给语音助手？'), ('me', '可以')
        for lines, good in (([ask, yes], True), ([ask], False), ([ask, ('news', '论文在等你'), yes], False), ([yes, yes], False)):
            for old in diary._folder().glob('*.jsonl'):
                old.unlink()
            for role, text in lines:
                diary.add(role, text)
            self.assertEqual(diary.offered(), ask[1] if good else '', lines)
        for more in (dict(cut=True), dict(failed=True)):
            diary.add(*ask)
            diary.add(*yes, **more)
            self.assertEqual(diary.offered(), '')
        diary.add(*ask)
        diary.add(*yes)
        with patch.object(diary.time, 'time', return_value=diary.time.time()+diary.OFFER_S+5):
            self.assertEqual(diary.offered(), '')

    def test_diary_keeps_questions_with_replies_and_flags_review(self):
        diary.add('me', '旧问题', raw='旧问提')
        diary.add('bot', '旧回答', how='前台')
        diary.add('news', '进展消息')
        diary.add('me', '新问题')
        diary.add('bot', '', ignored=True)
        diary.add('me', '没送到', failed=True)
        body = self.req('GET', '/voice/log')[1]
        self.assertIn('语音对话日记', body)
        self.assertEqual(body.count('data-review="1"'), 3)
        self.assertLess(body.index('新问题'), body.index('进展消息'))
        self.assertLess(body.index('旧问题'), body.index('旧回答'))
        self.assertIn('旧问提', body)
        self.assertIn('未处理', body)

    def test_diary_interleaved_turns_show_a_timeline_not_guessed_pairs(self):
        for role, text in [('me', '第一问'), ('news', '插播'), ('me', '第二问'),
                           ('bot', '迟到的回答'), ('bot', '另一个回答')]:
            diary.add(role, text)
        body = self.req('GET', '/voice/log')[1]
        self.assertIn('按发生顺序显示', body)
        points = [body.index(s) for s in ('第一问', '插播', '第二问', '迟到的回答', '另一个回答')]
        self.assertEqual(points, sorted(points))

    def test_page_to_look_back(self):
        with patch.object(diary, '_today', return_value='2026-12-22'):
            diary.add('me', '<b>昨天</b>', via='手机听写', raw='昨填')
        diary.add('bot', '今天')
        code, body = self.req('GET', '/voice/log')[:2]
        self.assertEqual(code, 200)
        self.assertIn('今天', body)
        self.assertIn('day=2026-12-22', body)
        body = self.req('GET', '/voice/log?day=2026-12-22')[1]
        self.assertIn('&lt;b&gt;昨天&lt;/b&gt;', body)
        self.assertIn('昨填', body)
        self.assertEqual(self.req('GET', '/voice/log?day=../x')[0], 200)
        self.assertNotIn('它记住的', body)
        routes.dispatch.habits.add('以后<先>说结论')
        self.assertIn('<li>以后&lt;先&gt;说结论</li>', self.req('GET', '/voice/log')[1])

    def test_duplicate_pending_confirm_is_recorded_once(self):
        """同一待确认项经 /voice/reply 先由 confirm-id 触发、再由真实 turn 回来时，日记只记一次。"""
        item = {'id': 'p-dup-1', 'prompt': '给部署台发「确认」，确认吗？', 'name': '部署台', 'text': '确认'}
        with patch.object(routes.front, 'find_front_pane', return_value=dict(pane_id='w1:p1', channel='web', agent='pi')), \
             patch.object(routes.dispatch.pending, 'current', return_value=item), \
             patch.object(routes.dispatch.pending, 'older', return_value=False), \
             patch.object(routes.dispatch.pending, 'told'), \
             patch.object(routes.audio, 'latest_reply', side_effect=[
                 {'busy': True, 'turn': None, 'spoken': ''},
                 {'busy': False, 'turn': 't-real-1', 'spoken': item['prompt']},
             ]):
            head = {'X-Board-Token': srv.csrf(KEY)}
            self.assertEqual(self.req('GET', '/voice/reply?pane_id=w1:p1&after=0&prompt=q', **head)[0], 200)
            self.assertEqual(self.req('GET', '/voice/reply?pane_id=w1:p1&after=0&prompt=q', **head)[0], 200)
        rows = [r for r in diary.read(diary._today()) if r.get('text') == item['prompt']]
        self.assertEqual(len(rows), 1)


for name in [name for name in dir(test_voice_web.VoiceWeb) if name.startswith('test_')]:
    setattr(Recorded, name, None)          # 只借它的服务，不重跑它的测试


if __name__ == '__main__':
    unittest.main()
