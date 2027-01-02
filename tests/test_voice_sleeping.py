"""休眠的会话：助手退了、窗口还在，语音照样找得到、打得开、查得了进度，带话时先叫醒。"""
import json
import os
import unittest
from unittest.mock import patch

from tests import test_voice_dispatch as base
from tower_app.features.sessions import session_gate
from tower_plugins.voice.talk import voice_direct as direct, voice_dispatch as dispatch, voice_held as held, voice_quiet as quiet


class Sleeping(unittest.TestCase):
    hear, prompt = base.Dispatch.hear, base.Dispatch.prompt      # 借它的假环境

    def setUp(self):
        base.Dispatch.setUp(self)
        self.enterContext(patch.dict(os.environ, TOWER_SLEEP_DIR=str(self.root/'sleep')))
        self.nap('w1:p5', '#S 两种声线训练', 'sid-s')

    def nap(self, pane, name, sid, hub='personal', **more):
        folder = self.root/'sleep/panes'
        folder.mkdir(parents=True, exist_ok=True)
        (folder/f'{pane.replace(":", "_")}.json').write_text(json.dumps(dict(pane_id=pane, name=name, runtime='claude', sid=sid, **more)))
        self.rows.append(dict(pane_id=pane, agent=None, agent_status='unknown', label=name, terminal_id='t'+pane))
        self.hubs[pane] = hub

    def wake(self, pane='w1:p5', sid='sid-s'):
        (self.root/'sleep/panes'/f'{pane.replace(":", "_")}.json').unlink()
        next(row for row in self.rows if row['pane_id'] == pane).update(agent='claude', agent_status='idle', agent_session={'value': sid} if sid else None)

    def test_found_by_name_sound_and_number(self):
        for target in ('两种声线训练', '两种生线训练', 'S', '会话S'):
            with self.subTest(target):
                self.assertEqual([row['pane_id'] for row, _ in dispatch._hits(dispatch.names.spoken(target).removeprefix('会话'))], ['w1:p5'])

    def test_listed_as_asleep_after_the_rest(self):
        (self.root/'sid-s.json').write_text(json.dumps(dict(awaiting='你拍 选哪种声线', state='blocked')))
        told = dispatch.compose('都怎么样了')
        self.assertIn('休眠1个：两种声线训练', told)
        self.assertIn('选哪种声线', told)
        self.assertNotIn('等用户1个：两种声线训练', told)
        self.assertTrue(dispatch.summary()['spoken'].endswith('，另有1个休眠'))
        self.assertNotIn('两种声线训练', dispatch.summary()['spoken'])

    def test_opens_and_says_it_is_asleep(self):
        self.hear('打开两种声线训练')
        with patch.object(dispatch.front, 'recorded_channel', return_value='web'):
            got = dispatch.open_session('两种声线训练')
        self.assertTrue(got['ok'])
        self.assertIn('在休眠', got['spoken'])
        row = next(row for row, _ in dispatch._sessions() if row['pane_id'] == 'w1:p1')
        self.assertNotIn('休眠', direct._opened(row)['spoken'])

    def test_awake_one_wins_over_a_sleeping_namesake(self):
        self.nap('w1:p6', '#B 测试一', 'old')
        self.assertEqual([row['pane_id'] for row, _ in dispatch._hits('测试一')], ['w1:p1'])
        self.assertEqual([row['pane_id'] for row, _ in dispatch._sessions() if row['title'] == '#B 测试一'], ['w1:p1'])

    def test_plain_shells_and_gone_windows_stay_out(self):
        self.rows.append(dict(pane_id='w1:p7', agent=None, label='命令行'))
        folder = self.root/'sleep/panes'
        (folder/'w1_p8.json').write_text(json.dumps(dict(pane_id='w1:p8', name='关掉的', runtime='claude', sid='x')))
        self.assertEqual({row['pane_id'] for row, _ in dispatch._sessions()}, {'w1:p1', 'w1:p2', 'w1:p3', 'w1:p5'})

    def test_sending_goes_on_after_it_wakes(self):
        """送话时先叫醒：醒来后还是那个会话才算，换了别的会话就不送。"""
        for sid, good in (('sid-s', True), ('', True), ('other', False)):
            with self.subTest(sid=sid):
                row, pane = dispatch._hits('S')[0]
                self.assertTrue(dispatch._current(pane))
                self.wake(sid=sid)
                self.assertEqual(dispatch._current(pane), good)
                self.rows.pop()
                self.nap('w1:p5', '#S 两种声线训练', 'sid-s')

    def test_pi_reports_a_file_once_awake(self):
        """pi 休眠记的是 id，醒来报的是会话文件：是同一个，存着的、等确认的都还算数。"""
        row, pane = dispatch._hits('S')[0]
        before = dispatch._identity(pane)
        self.wake(sid='/x/2027-01-01T00-00-00_sid-s.jsonl')
        self.assertTrue(dispatch._current(pane))
        now = next(pane for row, pane in dispatch._sessions() if row['pane_id'] == 'w1:p5')
        self.assertTrue(held._same(before, dispatch._identity(now)))

    def test_the_reply_is_read_out_after_it_wakes(self):
        """派给休眠会话的话，醒来做完了照样念；pi 休眠时记 id、醒来报文件，也得接得上。"""
        for pane_id, runtime, awake in (('w1:p6', 'claude', 'long-id'), ('w1:p7', 'pi', '/x/2027-01-01T00-00-00_long-id.jsonl')):
            with self.subTest(runtime):
                self.nap(pane_id, '试念'+runtime, 'long-id', **(dict(session_path=awake) if runtime == 'pi' else {}))
                note = self.root/'sleep/panes'/f'{pane_id.replace(":", "_")}.json'
                note.write_text(json.dumps(dict(json.loads(note.read_text()), runtime=runtime)))
                row, pane = dispatch._hits('试念'+runtime)[0]
                self.assertTrue(dispatch._deliver(row, pane, '接着练')[1]['ok'])
                self.wake(pane_id, awake)
                self.rows[-1]['agent'] = runtime
                now = next(dict(row, session=dispatch.sid(pane)) for row, pane in dispatch._sessions() if row['pane_id'] == pane_id)
                with patch.object(dispatch.follow, '_stopped', return_value=True), patch.object(dispatch.follow.voice_replies, 'recent', return_value=[{'回复': '练完了一轮'}]):
                    got = dispatch.follow.news([dict(now, updated=9e12)], asked=True)
                self.assertIn('练完了一轮', (got or {}).get('text', ''))
                dispatch.follow.take(got['ids'], asked=True)

    def test_done_and_asleep_again_is_not_called_closed(self):
        row, pane = dispatch._hits('S')[0]
        dispatch.follow.watch('w1:p5', row['title'], dispatch.sid(pane))
        with patch.object(dispatch.follow, '_stopped', return_value=True), patch.object(dispatch.follow.voice_replies, 'recent', return_value=[{'回复': '练完了一轮'}]):
            text = dispatch.news(asked=True)['text']
        self.assertIn('练完了一轮', text)
        self.assertNotIn('关了', text)

    def test_kept_words_reach_it_and_a_failed_wake_is_said_plainly(self):
        for reply, told in (((202, '已发送'), None), ((502, '自动唤醒失败：超时'), '没叫醒，刚才那句没发出去')):
            with self.subTest(reply=reply), patch.object(dispatch.follow, 'tell') as tell:
                self.send.return_value = reply
                row, pane = dispatch._hits('S')[0]
                held.put(dispatch._identity(pane), row['title'], '接着练', promised=True)
                held.deliver('w1:p5')
                self.assertEqual(self.send.call_args[0][1], '接着练')
                self.assertEqual(held.rows(), [])
                self.assertIn(told, tell.call_args[0][0]) if told else tell.assert_not_called()

    def test_confirmed_words_reach_it_even_if_it_woke_meanwhile(self):
        for up in (False, True):
            with self.subTest(up=up):
                self.hear('让它部署')
                self.risky.return_value = (True, '部署')
                code, data = dispatch.send_to_session('S', '部署')
                self.assertTrue(data['needs_confirm'])
                if up:
                    self.wake()
                self.assertTrue(dispatch.confirm(dispatch.pending.current()['id'])[1]['ok'])

    def test_what_it_waits_for_still_guards_the_hub(self):
        """它睡着也在等用户定：替它答话时，把关的要看得到它在等什么。"""
        (self.root/'sid-s.json').write_text(json.dumps(dict(awaiting='你拍 要不要部署', state='blocked')))
        self.assertIn('要不要部署', dispatch.awaited(dict(title='个人总管', awaiting='')))

    def test_a_window_without_a_label_uses_the_kept_name(self):
        self.nap('w1:p6', '没贴名字的', 'n')
        self.rows[-1]['label'] = None
        self.assertEqual([row['pane_id'] for row, _ in dispatch._hits('没贴名字的')], ['w1:p6'])

    def test_a_sleeping_hub_still_gets_the_words(self):
        self.nap('w1:p6', '个人总管', 'hub')
        self.hear('帮我问问进度')
        code, data = dispatch.send_to_hub('个人总管', '帮我问问进度')
        self.assertEqual((code, data['ok'], self.send.call_args[0][0]['id'], self.send.call_args[0][0]['agent']), (202, True, 'w1:p6', 'claude'))

    def test_words_for_a_sleeping_one_go_to_its_hub(self):
        self.rows.append(dict(pane_id='w1:p4', agent='pi', label='个人总管'))
        self.hubs['w1:p4'] = 'personal'
        self.hear('让它接着训练')
        code, data = dispatch.send_to_hub('两种声线训练', '让它接着训练')
        self.assertEqual((code, self.send.call_args[0][0]['id']), (202, 'w1:p4'))
        self.assertIn('说给两种声线训练的', self.send.call_args[0][1])

    def test_rouse(self):
        self.hear('把两种声线训练叫醒')
        with patch.object(session_gate, 'ensure_awake', return_value=(True, '', 'w1:p5')) as up:
            self.assertEqual(dispatch.rouse('两种声线训练')['spoken'], '两种声线训练醒了')
            self.assertEqual(up.call_args[0][0], 'w1:p5')
            self.assertIn('本来就醒着', dispatch.rouse('测试四')['spoken'])
            self.assertEqual(up.call_count, 1)
        with patch.object(session_gate, 'ensure_awake', return_value=(False, '自动唤醒失败：超时', 'w1:p5')):
            self.assertFalse(dispatch.rouse('两种声线训练')['ok'])

    def test_no_news_from_it_and_not_waited_for(self):
        with patch.object(dispatch.follow, 'scope', return_value='all'), patch.object(dispatch.follow, 'notice') as notice:
            dispatch.news()
        self.assertNotIn('w1:p5', [row['pane_id'] for row in notice.call_args[0][0]])
        rows = [row for row, _ in dispatch._sessions()]
        self.assertEqual(quiet.ties(rows, {'w1:p5': 'w1:p1'}, dispatch._session_state, dispatch._called), {})

