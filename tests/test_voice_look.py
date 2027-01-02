"""前台看得到页面上写着什么、哪些会话置顶、各是几号。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from tests.feature_file import needs
from unittest.mock import patch

from tests import test_voice_dispatch as base
from tower_plugins.task_list import goal_store as goals
from tower_plugins.voice.talk import voice_dispatch as dispatch, voice_look as look

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LIFE = json.dumps(dict(html='<div id="health-summary"><p>近 7 天</p><p>日均睡眠 6.5 小时</p><button>同步</button></div><div id="asset-summary" data-locked="1"><p>总资产 ••••</p></div><script>x("睡眠")</script>'))
SLEEP = '<nav>设置</nav><main class="sp"><h1>睡眠详情</h1><p>总睡眠时长 6 小时&nbsp;12 分</p></main><div>外观 通知</div>'


class Look(unittest.TestCase):
    @needs('steward')
    def test_reads_only_what_the_page_says(self):
        for path, page, want, source in (('/steward?view=health', LIFE, '近 7 天；日均睡眠 6.5 小时', '/steward/life/m'), ('/steward?view=finance', LIFE, '总资产 ••••', '/steward/life/m'),
                                         ('/steward/life/sleep', SLEEP, '睡眠详情；总睡眠时长 6 小时 12 分', '/steward/life/sleep/m'), ('/todo', json.dumps(dict(html='<li>买票</li>')), '买票', '/todo/m'), ('/quota#use', json.dumps(dict(html='<p>今天用了</p>')), '今天用了', '/quota/m?t=use')):
            with self.subTest(path=path), patch.object(look, '_get', side_effect=lambda at: '{"detail":1}' if at.endswith('sleep/m') else page) as got:
                self.assertEqual(look.read(path), want)
                if path != '/steward/life/sleep':
                    got.assert_called_once_with(source)
        with patch.object(look, '_get', return_value='<main>'+'字'*5000+'</main>'):
            self.assertLess(len(look.read('/creator')), look.MOST+20)

    def test_sessions_and_other_sites_are_not_read(self):
        with patch.object(look, '_get') as got:
            for path in ('/s/w1%3Ap1', '/s', '//evil.com', 'http://evil.com', '', None):
                self.assertEqual(look.read(path), '', path)
            got.assert_not_called()

    def test_a_broken_page_does_not_block_him(self):
        for error in (OSError('连不上'), TimeoutError()):
            with patch.object(look, '_get', side_effect=error), patch.object(look, 'log'):
                self.assertEqual(look.read('/todo'), '')


class Seen(base.Dispatch):
    """借派活那组的假会话；它自己的用例不重跑。"""
    def setUp(self):
        super().setUp()
        self.read = self.enterContext(patch.object(dispatch.look, 'read', return_value='日均睡眠 6.5 小时'))
        self.pins = self.enterContext(patch('tower_app.features.web.home.mirror_pins.load', return_value=['w1:p2']))
        self.pane = dict(self.rows[0], pane_id='w1:p8', agent_session={'value': 'front'})

    def conversation(self, *messages):
        path = self.root/'dialog.jsonl'
        with path.open('w') as stream:
            for second, role, phase, text in messages:
                payload = dict(type='message', role=role, phase=phase,
                               content=[dict(type='input_text' if role == 'user' else 'output_text', text=text)])
                print(json.dumps(dict(type='response_item', payload=payload,
                                      timestamp=f'1970-01-01T00:16:{second:02d}Z')), file=stream)
            print('{', file=stream)
        return self.enterContext(patch('tower_app.features.web.core.mirror_transcript.transcript_path', return_value=str(path)))

    def test_recent_replies_locked(self):
        read = self.conversation((31, 'user', None, '你能帮我解锁吗'), (35, 'assistant', 'final_answer', '不能。需要本人解锁。'),
                                 (41, 'user', None, '能不能帮我接收？'), (42, 'assistant', 'commentary', '中途的猜测'),
                                 (43, 'assistant', 'final_answer', '你指解锁还是接收？'), (44, 'user', None, '我不在旁边'))
        self.assertFalse(dispatch.tasks_of('4')['ok'])
        read.assert_not_called()
        dispatch.hear('测试四回复什么', '测试四回复什么', locked=True)
        self.prompt('测试四回复什么')
        with patch.object(dispatch.judge, '_ask', return_value='查询'):
            reply = dispatch.tasks_of('4')
        self.assertIn('需要本人解锁', str(reply['最近问答']))
        self.assertIn('你指解锁还是接收', str(reply['最近问答']))
        self.assertNotIn('中途的猜测', str(reply))
        self.assertEqual(reply['最近问答'][-1], {'提问': '我不在旁边'})
        self.read.assert_not_called()
        self.send.assert_not_called()

    def test_news_uses_current_final_only(self):
        self.conversation((35, 'assistant', 'final_answer', '旧回答'), (41, 'user', None, '降噪什么时候加的'),
                          (42, 'assistant', 'final_answer', '**手机端12月23日开启降噪。**'), (43, 'assistant', 'commentary', '过程'))
        with patch('time.time', return_value=1000):
            dispatch.follow.watch('w1:p2', '测试四', 'sid')
        with patch('time.time', return_value=1030):
            self.assertIn('12月23日开启降噪', dispatch.news()['text'])
        self.conversation((35, 'assistant', 'final_answer', '旧回答'), (41, 'user', None, '降噪什么时候加的'))
        with patch('time.time', return_value=1030):
            self.assertNotIn('旧回答', dispatch.news()['text'])

    def test_question_must_authorize_selected_conversation(self):
        read = self.conversation((42, 'assistant', 'final_answer', '别的会话的内容'))
        self.hear('测试一回复了什么')
        with patch.object(dispatch.judge, '_ask', return_value='不查'):
            self.assertFalse(dispatch.tasks_of('4').get('最近问答'))
        read.assert_not_called()

    def test_explicit_readonly_query_fast_passes_without_judge(self):
        """本句明确点名且纯只读查询直接放行，省去快模型耗时；代问/派活/短名/编号越界/同音编号均走快模型把关。"""
        from tower_plugins.voice.talk import voice_replies as replies
        self.conversation((10, 'user', None, 'q1'), (11, 'assistant', 'final_answer', 'a1'),
                          (20, 'user', None, 'q2'), (21, 'assistant', 'final_answer', 'a2'),
                          (30, 'user', None, 'q3'), (31, 'assistant', 'final_answer', 'a3'),
                          (40, 'user', None, 'q4'), (42, 'assistant', 'final_answer', '已经修完并重启'))
        self.hear('看一下测试四现在什么状态')
        with patch.object(dispatch.judge, 'quick', side_effect=AssertionError('不应再调快模型')):
            reply = dispatch.tasks_of('4')
        self.assertEqual(len(reply['最近问答']), 6, '默认返回最近 6 条问答')
        self.assertIn('已经修完并重启', str(reply['最近问答']))
        for bad in ('发给测试四问一下状态', '你问测试四降噪做得怎么样', '问一下测试四进度', '看一下14号什么状态', '看一下十四号什么状态'):
            self.hear(bad)
            with patch.object(dispatch.judge, 'quick', return_value=False) as asked:
                self.assertFalse(dispatch.tasks_of('4').get('最近问答'), bad)
                asked.assert_called_once()
        # 短名（<3字）与易同音编号（1/E/I）均退回快模型
        for title, num, text in (('AI', '', '看一下AI助手什么状态'), ('测试', '', '看一下测试四什么状态'), ('语音助手', 'E', '看一下会话E什么状态'), ('微信', '1', '看一下1号什么状态')):
            with patch.object(dispatch.judge, 'quick', return_value=False) as asked:
                self.assertFalse(replies.authorized([(1, f'用户说：「{text}」')], title, num), text)
                asked.assert_called_once()

    def test_what_he_sent_by_voice_is_read_without_asking(self):
        """刚用语音派过话的，问「回了没」直接读，不再等模型判断；没判断出来的，不能说成对方没回。"""
        self.conversation((41, 'user', None, '来源有什么区别'), (42, 'assistant', 'final_answer', '区别在于谁把关'))
        self.hear('他回复了没啊')
        with patch.object(dispatch.judge, 'quick', return_value=None):
            reply = dispatch.tasks_of('4')
            self.assertFalse(reply['最近问答'])
            self.assertIn('不等于对方没回', reply['提醒'])
            dispatch.follow.watch('w1:p2', '测试四', 'other')                  # 换过会话的不算
            self.assertIn('提醒', dispatch.tasks_of('4'))
        dispatch.follow.watch('w1:p2', '测试四', 'sid')
        for taken in (False, True):
            if taken:
                self.assertTrue(dispatch.follow.take([item['id'] for item in dispatch.follow._items()]))
            with patch.object(dispatch.judge, 'quick', side_effect=AssertionError('不该再问模型')):
                reply = dispatch.tasks_of('4')
            self.assertIn('谁把关', str(reply['最近问答']))
            self.assertNotIn('提醒', reply)

    def test_unbound_watch_never_reads_new_session(self):
        read = self.conversation((42, 'assistant', 'final_answer', '别的会话的内容'))
        (self.root/'sid.json').write_text(json.dumps(dict(awaiting='你做：别的会话的待办')))
        with patch('time.time', return_value=1000):
            dispatch.follow.watch('w1:p2', '测试四')
        with patch('time.time', return_value=1030):
            self.assertNotIn('别的会话', dispatch.news()['text'])
        read.assert_not_called()

    def test_missing_current_answer_does_not_replay_snapshot(self):
        self.conversation((35, 'assistant', 'final_answer', '旧回答'), (41, 'user', None, '新问题'))
        (self.root/'sid.json').write_text(json.dumps(dict(last_line='旧回答')))
        with patch('time.time', return_value=1000):
            dispatch.follow.watch('w1:p2', '测试四', 'sid')
        with patch('time.time', return_value=1030):
            self.assertNotIn('旧回答', dispatch.news()['text'])

    def test_news_does_not_follow_a_reused_pane(self):
        read = self.conversation((42, 'assistant', 'final_answer', '另一场对话'))
        with patch('time.time', return_value=1000):
            self.hear()
            dispatch.send_to_session('4', '继续')
        self.rows[1]['agent_session'] = {'value': 'replacement'}
        with patch('time.time', return_value=1030):
            self.assertIsNone(dispatch.news())
        read.assert_not_called()

    def test_multiple_results_keep_actual_replies(self):
        self.conversation((42, 'assistant', 'final_answer', '已查到降噪日期。'))
        with patch('time.time', return_value=1000):
            dispatch.follow.watch('w1:p2', '测试四', 'sid')
            dispatch.follow.watch('w1:p3', '其它')
        with patch('time.time', return_value=1030):
            news = dispatch.news()
        self.assertIn('已查到降噪日期', news['text'])
        self.assertIn('其它', news['text'])

    def test_progress_never_reads_current_page(self):
        for locked in (True, False):
            sent = dispatch.compose('测试四进度怎么样', pane=self.pane, on='/steward?view=health', locked=locked)
            self.assertIn('用户正在看：健康页', sent)
            self.assertNotIn('日均睡眠', sent)
        self.read.assert_not_called()
        self.hear('这页写着什么')
        self.assertIn('日均睡眠', dispatch.look_at('健康')['words'])

    def test_progress_without_goals_on_locked_phone(self):
        text = '会话四现在进度怎么样'
        dispatch.hear(text, text, locked=True)
        self.prompt(text)
        with patch.dict(os.environ, TOWER_GOALS_DIR=str(self.root/'empty')):
            (self.root/'sid.json').write_text(json.dumps(dict(state='blocked', awaiting='你拍：选哪张图', last_line='已画两张图')))
            result = dispatch.tasks_of('4')
            self.assertTrue(result['ok'])
            for word in ('等用户', '选哪张图', '已画两张图'):
                self.assertIn(word, result['进度'])
            self.rows.append(dict(pane_id='w1:p6', label='测试四', agent='pi'))
            self.hubs['w1:p6'] = 'work'
            self.assertFalse(dispatch.tasks_of('测试四')['ok'])
            self.assertIn('停着', dispatch.tasks_of('工作·测试四')['进度'])
        self.read.assert_not_called()
        self.send.assert_not_called()

    def test_knows_which_are_pinned_and_their_numbers(self):
        """「想看置顶的那几个会话在干嘛，却分不出来」「跟会话四说一下」。"""
        sent = dispatch.compose('置顶的那几个在干嘛', pane=self.pane)
        self.assertIn('测试四〔4号，置顶〕', sent)
        self.assertIn('测试一〔B号〕', sent)
        for target in ('测试四〔4号，置顶〕', '4', '测试四'):
            self.hear()
            self.assertEqual(dispatch.send_to_session(target, '看下进度')[0], 202, target)
            self.assertIn('w1:p2', str(self.send.call_args))

    def test_session_list_uses_ledger_even_when_locked(self):
        self.assertFalse(dispatch.look_at('会话列表')['ok'])
        self.hubs['w1:p3'] = 'work'
        self.rows[2]['agent_status'] = 'running'
        for locked in (False, True):
            text = '停着的是哪几个'
            dispatch.hear(text, text, locked=locked)
            self.prompt(text)
            words = dispatch.look_at('会话列表')['words']
            self.assertIn('停着1个：测试一', words)
            self.assertIn('等用户1个：测试四', words)
            self.assertIn('在跑1个：工作·其它', words)
            self.assertNotIn('另名', words)
            self.assertNotIn('：等你', words)
        self.assertFalse(dispatch.look_at('会话列表：睡眠')['ok'])
        self.rows.clear()
        self.assertFalse(dispatch.look_at('会话列表')['ok'])
        self.read.assert_not_called()

    def test_look_at_a_page(self):
        self.hear('昨晚睡得怎么样')
        self.assertEqual(dispatch.look_at('睡眠'), dict(ok=True, page='睡眠页', words='日均睡眠 6.5 小时'))
        self.read.return_value = ''
        self.assertEqual(dispatch.look_at('睡眠')['spoken'], '这一页我读不到')
        self.read.reset_mock()
        dispatch.hear('昨晚睡得怎么样', '昨晚睡得怎么样', locked=True)
        self.prompt('昨晚睡得怎么样')
        self.assertEqual(dispatch.look_at('睡眠'), dict(ok=False, spoken='手机锁着，隐私页面暂不读，解锁后就能看'))
        self.read.assert_not_called()
        self.read.return_value = 'Gemini 剩余 80%'
        self.assertEqual(dispatch.look_at('额度'), dict(ok=True, page='额度页', words='Gemini 剩余 80%'))
        self.assertEqual(dispatch.look_at('花费'), dict(ok=True, page='花费页', words='Gemini 剩余 80%'))
        self.assertEqual(dispatch.look_at('理财'), dict(ok=False, spoken='手机锁着，隐私页面暂不读，解锁后就能看'))

    def test_locked_preview_only_for_lark_on_web(self):
        from tower_plugins.voice.talk import mac
        app = mac.apps.App('飞书', '/Applications/Lark.app')
        with patch.object(mac.screen, 'listed', return_value=('飞书', '列表项 项目更新')) as read, \
                patch.object(mac.screen, 'badge', return_value='3') as badge, \
                patch.object(dispatch.front, 'recorded_channel', return_value='web') as channel:
            self.assertFalse(dispatch.see_mac('飞书')['ok'])
            self.assertFalse(dispatch.tasks_of('测试四')['ok'])
            dispatch.hear('看飞书消息', '看飞书消息', locked=True)
            self.prompt('看飞书消息')
            for name in ('', '微信', '飞书助手'):
                self.assertFalse(dispatch.see_mac(name)['ok'])
            channel.return_value = 'phone'
            self.assertFalse(dispatch.see_mac('飞书')['ok'])
            read.assert_not_called()
            channel.return_value = 'web'
            self.assertEqual(dispatch.see_mac('飞书')['words'], '未读红点：3条；列表项 项目更新')
            read.assert_called_once_with(app)
            read.side_effect = mac.act.Failed('飞书没开着窗口')
            self.assertEqual(dispatch.see_mac('Lark')['words'], '未读红点：3条（飞书没开着窗口）')
            badge.return_value = None
            self.assertEqual(dispatch.see_mac('Lark')['spoken'], '飞书没开着窗口')

    def test_reads_the_task_list_of_a_session(self):
        """「你看一下会话 B 的任务列表」，以前只会把它打开。"""
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, TOWER_GOALS_DIR=folder):
            self.hear('看一下测试四的任务列表')
            self.assertEqual(dispatch.tasks_of('测试四')['words'], '测试四还没列任务')
            key = goals.key_for('w1:p2', dispatch.sid(next(pane for pane in dispatch.panes() if pane['pane_id'] == 'w1:p2')))[0]
            goals.add(key, '1. 改首页'), goals.add(key, '2. 等素材'), goals.add(key, '3. 上线'), goals.add(key, '4. 查慢')
            goals.set_main(key, '切换页面时保留对话')
            self.assertIn('切换页面时保留对话', dispatch.tasks_of('4')['进度'])
            goals.done(key, 1), goals.waiting(key, 2, '等用户给图'), goals.doing(key, 3)
            want = '一共 4 件，还剩 3 件没做完：2. 等素材（在等用户：等用户给图）；3. 上线（正在做）；4. 查慢（还没开始）；1. 改首页（做完了）'
            for name in ('测试四', '4', '测试四〔4号，置顶〕'):
                self.assertEqual(dispatch.tasks_of(name)['words'], want, name)
            self.assertFalse(dispatch.tasks_of('没有这个')['ok'])
            dispatch.hear('看一下任务', '看一下任务', locked=True)
            self.prompt('看一下任务')
            self.assertEqual(dispatch.tasks_of('测试四')['words'], want)


for name in [name for name in dir(base.Dispatch) if name.startswith('test_') and name not in vars(Seen)]:
    setattr(Seen, name, None)

class RealCommand(unittest.TestCase):
    def test_command_line_can_load_what_it_needs(self):
        """前台是用命令行读的：那边没有网页那套路径，得自己补上，不能一读就崩。"""
        code = ("from unittest.mock import patch\nimport runpy, sys\n"
                "from tower_plugins.voice.talk import voice_confirm as pending, voice_dispatch as d, voice_look as look, voice_web_audio as audio\n"
                "sys.argv = ['x', 'look', '睡眠']\n"
                "with patch.object(audio, 'prompts', return_value=[]), patch.object(d.front, 'find_front_pane', return_value={}), patch.object(pending, 'heard', return_value=dict(locked=False)), "
                "patch.object(look, '_get', return_value='<main>睡了七小时</main>'):\n    runpy.run_module(d.__name__, run_name='__main__')")
        env = {key: value for key, value in os.environ.items() if key != 'PYTHONPATH'}
        done = subprocess.run([sys.executable, '-c', code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
        self.assertIn('睡了七小时', done.stdout, done.stderr[-300:])


if __name__ == '__main__':
    unittest.main()
