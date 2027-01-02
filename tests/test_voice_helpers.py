"""生活上的事用语音直接找三位管家：开着就发，睡着的先叫醒再发，叫不醒要说没发。"""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/central-hub/scripts'))
from tower_plugins.voice.talk import voice_direct as direct, voice_dispatch as dispatch, voice_held as held

BOOK = dict(pane_id='w1:p1', title='记账管家', id='', personal=True, awaiting='', agent='agy', status='idle')
PANE = dict(pane_id='w1:p1', agent='agy')
WHO = {'s1': ('记账管家', True), 's2': ('健康管家', True), 's3': ('个人管家', True)}


class Helpers(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(held, '_folder', lambda: folder))
        self.live, self.told, self.sent, self.who = [(BOOK, PANE)], [], [], dict(WHO)
        put = lambda name, value: self.enterContext(mock.patch.object(dispatch, name, value))
        put('_sessions', lambda reuse=False: list(self.live))
        put('_send', lambda row, text, pane, still=None: self.sent.append((row['id'], text)) or (200, ''))
        put('_identity', lambda pane: [pane['pane_id'], 't', 'agy', '', 's'])
        put('_sending', mock.Mock(submit=lambda work, *args: self.jobs.append((work, args))))
        self.jobs = []
        self.enterContext(mock.patch.object(held.follow, 'tell', lambda text, keep=0: self.told.append(text)))
        self.enterContext(mock.patch.object(held.follow, 'watch'))
        self.enterContext(mock.patch('tower_app.features.web.chat.mirror_send.prompting', return_value=''))
        self.enterContext(mock.patch.object(dispatch.plugins, 'ask', side_effect=self.ask))
        self.wakes, self.opens = [], True

    def ask(self, name, *args, **more):
        if name == 'voice.helpers':
            return self.who
        if name == 'session.wake':
            self.wakes.append(args[0])
            title = WHO[args[0]][0]
            if self.opens and all(row['title'] != title for row, _ in self.live):
                self.live.append((dict(BOOK, pane_id='w1:p2', title=title), dict(PANE, pane_id='w1:p2')))
            return self.opens
        return more.get('default')

    def run_jobs(self):
        for work, args in self.jobs:
            work(*args)

    def test_talk_about_the_assistant_itself_skips_the_hub(self):
        """说语音助手自己的毛病：直接到「语音助手」会话，睡着也照发；没有这个会话、有两个、点名找总管或别的会话，照旧走总管。"""
        hub, work = (dict(BOOK, pane_id=pane, title=title) for pane, title in (('w1:h1', '个人总管'), ('w1:h2', '工作总管')))
        mine, other = dict(BOOK, pane_id='w1:v1', title='#V 语音助手', id='V'), dict(BOOK, pane_id='w1:v2', title='#W 语音助手配音', id='W')
        for now, target, want in (
                ([mine, other], '语音助手', 'w1:v1'), ([dict(mine, sleeping=True)], '语音助手', 'w1:v1'), ([mine], '#V 语音助手', 'w1:v1'),
                ([other], '语音助手', 'w1:h1'), ([mine, dict(mine, pane_id='w1:v3')], '语音助手', 'w1:h1'),
                ([mine], '个人总管', 'w1:h1'), ([mine], '工作总管', 'w1:h2'), ([mine, other], '语音助手配音', 'w1:h1')):
            with self.subTest(target=target, now=[row['title'] for row in now]):
                self.live = [(row, dict(PANE, pane_id=row['pane_id'])) for row in (hub, work, *now)]
                with mock.patch.object(dispatch, 'order', return_value=(200, dict(ok=True))) as order:
                    dispatch.send_to_hub(target, '唤醒总要叫两遍')
                self.assertEqual(order.call_args[0][0]['pane_id'], want)

    def test_aimed_at_the_hub_but_about_the_assistant(self):
        """听懂是给个人总管的、说的又是语音助手自己：改发那个会话；没有它就还给总管；给工作总管的不看。"""
        hub, work, mine = dict(BOOK, title='个人总管'), dict(BOOK, title='工作总管'), dict(BOOK, title='#V 语音助手', id='V')
        self.who = {}
        for row, rows, want in ((hub, [hub, mine], mine), (hub, [hub], hub), (hub, [hub, mine, mine], hub), (work, [work, mine], work)):
            with mock.patch.object(direct.aim, 'aim', return_value=dict(do='send', row=row, text='唤醒不灵')), \
                    mock.patch.object(direct.judge, 'helper', return_value='语音助手'), mock.patch.object(direct.judge, 'risky', return_value=(False, '')), \
                    mock.patch.object(dispatch, 'awaited', return_value=''), mock.patch('tower_plugins.voice.talk.mac.apps.running', return_value=[]), \
                    mock.patch('tower_plugins.voice.talk.mac.apps.installed', return_value=[]), mock.patch('tower_plugins.voice.talk.mac.choices', return_value=[]):
                self.assertEqual(direct._understand('唤醒不灵', '', rows, [])['row'], want)

    def test_only_missing_ones_that_can_be_woken_are_listed(self):
        self.who['s3'] = '个人管家', False
        self.assertEqual([row['title'] for row in dispatch.asleep([BOOK])], ['健康管家'])

    def test_sleeping_one_is_woken_then_told(self):
        row = dispatch.asleep([BOOK])[0]
        got = dispatch.wake_then_send(row, '补记跑步', '（听写）', (False, ''), lambda: True)
        self.assertTrue(got['ok'])
        self.assertEqual([item['text'] for item in held.rows()], ['补记跑步（听写）'], '应声之前先落盘，服务这时重启也不丢')
        self.run_jobs()
        self.assertEqual((self.sent, self.told, held.rows()), ([('w1:p2', '补记跑步（听写）')], [], []))

    def test_two_in_a_row_both_arrive_in_order(self):
        row = dispatch.asleep([BOOK])[0]
        for text in ('补记跑步', '再补记骑车'):
            dispatch.wake_then_send(row, text, '', (False, ''), lambda: True)
        self.run_jobs()
        self.assertEqual([text for _, text in self.sent], ['补记跑步', '再补记骑车'])

    def test_left_over_after_a_restart_is_sent_by_the_background(self):
        dispatch.wake_then_send(dispatch.asleep([BOOK])[0], '补记跑步', '', (False, ''), lambda: True)
        held.flush()
        self.assertEqual(self.wakes, [], '刚应过声的有人在办，后台不插手')
        with mock.patch.object(held, 'WAKING_S', 0), mock.patch.object(held, 'POLISHING_S', 0):
            held.flush()
        self.assertEqual([text for _, text in self.sent], ['补记跑步'])

    def test_called_off_while_waking(self):
        dispatch.wake_then_send(dispatch.asleep([BOOK])[0], '补记跑步', '', (False, ''), lambda: True)
        self.assertIn('正在叫醒', held.said())
        real, said = self.ask, []
        def ask(name, *args, **more):
            if name == 'session.wake':      # 叫醒到一半，用户说不发了
                said.append(dispatch.unsend('健康助手')['spoken'])
            return real(name, *args, **more)
        with mock.patch.object(dispatch.plugins, 'ask', side_effect=ask), mock.patch.object(dispatch.pending, 'heard', return_value='不发了'), mock.patch.object(dispatch, '_prompts', return_value=[]):
            self.run_jobs()
        self.assertEqual((said, self.sent, held.rows(), self.told), (['好，不发了'], [], [], []))

    def test_not_woken_says_it_was_not_sent(self):
        self.opens = False
        dispatch.wake_then_send(dispatch.asleep([BOOK])[0], '补记跑步', '', (False, ''), lambda: True)
        self.run_jobs()
        self.assertEqual((self.sent, held.rows()), ([], []))
        self.assertIn('没发出去', self.told[0])

    def test_risky_ones_go_the_careful_way(self):
        self.assertIsNone(dispatch.wake_then_send(dispatch.asleep([BOOK])[0], '都删了', '', (True, '会删除'), lambda: True))
        self.assertEqual((self.jobs, held.rows()), ([], []))

    def test_names_people_use(self):
        for said, who in (('记账助手', '记账管家'), ('健康管家', '健康管家'), ('通用助手', '个人管家'), ('管家', '个人管家'), ('语音助手', ''), ('个人总管', '')):
            self.assertEqual(dispatch._helper(said), who, said)

    def front(self, *lines):
        seen = []
        with mock.patch.object(dispatch, '_send_to', lambda find, name, text, kind='': seen.append((name, [row['title'] for row, _ in find()]))):
            for target in lines:
                dispatch.send_to_hub(target, '一句话')
        return seen

    def test_front_sends_to_awake_and_sleeping(self):
        self.assertEqual(self.front('记账助手', '通用助手'), [('记账管家', ['记账管家']), ('个人管家', ['个人管家'])])
        self.assertEqual(self.wakes, ['s3'])

    def test_without_the_plugin_it_goes_to_the_hub_as_before(self):
        self.who = {}
        self.live = [(dict(BOOK, title='个人总管'), PANE)]
        self.assertEqual(dispatch.asleep([]), [])
        self.assertEqual(self.front('记账管家'), [('个人总管', ['个人总管'])])
        with mock.patch.object(direct.judge, 'helper') as asked:
            self.assertEqual(self.heard('记一笔')['title'], '个人总管')
        asked.assert_not_called()

    def heard(self, text, hub='个人总管'):
        """听懂成带话给总管之后，最后落到谁头上。"""
        rows = [row for row, _ in self.live]
        goal = dict(do='send', row=next((row for row in rows if row['title'] == hub), dict(BOOK, title=hub, pane_id='w1:p0')), text=text)
        with mock.patch.object(direct.aim, 'aim', return_value=goal), mock.patch.object(direct.judge, 'risky', return_value=(False, '')) as risky, \
                mock.patch.object(direct.pages, '_rows', return_value=[]), mock.patch.object(dispatch, 'awaited', return_value=''), mock.patch.object(dispatch.habits, 'rows', return_value=[]), \
                mock.patch('tower_plugins.voice.talk.mac.apps.running', return_value=[]), mock.patch('tower_plugins.voice.talk.mac.apps.installed', return_value=[]), mock.patch('tower_plugins.voice.talk.mac.choices', return_value=()):
            got = direct._understand(text, '', rows, [])
        risky.assert_called_once()
        self.assertEqual(got['verdict'], (False, ''), '换了收的人，把关照样算数')
        return got['row']

    def test_daily_life_goes_straight_to_the_helper(self):
        for answer, who in (('记账管家', 'w1:p1'), ('健康管家', ''), ('', 'w1:p0'), (None, 'w1:p0')):
            with self.subTest(answer), mock.patch.object(direct.judge, 'helper', return_value=answer):
                self.assertEqual(self.heard('记一笔')['pane_id'], who)
        with mock.patch.object(direct.judge, 'helper') as asked:
            self.assertEqual(self.heard('改报关规则', '工作总管')['title'], '工作总管')
        asked.assert_not_called()
        self.who['s2'] = '健康管家', False
        with mock.patch.object(direct.judge, 'helper', return_value='健康管家'):
            self.assertEqual(self.heard('补记跑步')['title'], '个人总管', '叫不醒的退回总管')

    def test_reading_the_answer(self):
        for line, want in (('记一笔｜记账管家', '记账管家'), ('改页面｜都不是', ''), ('记账管家', None), ('记一笔｜别人', None)):
            with mock.patch.object(direct.judge, 'quick', lambda what, system, user, read: read(line)):
                self.assertEqual(direct.judge.helper('一句'), want, line)


if __name__ == '__main__':
    unittest.main()
