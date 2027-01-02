"""听懂了要办什么之后：给模型备的资料、读它的回答、当场办。模型的回答是写好的，真听得准不准另有考题。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/central-hub/scripts'))
from tower_plugins.voice.talk import mac
from tower_plugins.voice.talk import voice_aim as aim
from tower_plugins.voice.talk import voice_direct as direct
from tower_plugins.voice.talk import voice_dispatch as dispatch


class Direct(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, TOWER_VOICE_CONFIRM_DIR=str(root/'tokens'), TOWER_VOICE_TESTBOX_DIR=str(root), TOWER_VOICE_FOLLOW_DIR=str(root/'follow'),
                                     TOWER_TASKS_FILE=str(root/'tasks.json'), TOWER_BOARD_STATUS_DIR=str(root), TOWER_LOG_DIR=str(root), TOWER_VOICE_PROMPT_OPT='0'))
        self.root = root
        self.rows = [dict(pane_id=f'w1:p{at}', agent='pi', label=label) for at, label in enumerate(
            ('#B 论文完善', '#C 审核网页变深色', '#12 货代规则修复', '#F 灵动岛', '#G 灵动岛', '个人总管', '工作总管'), 1)]
        self.enterContext(patch.object(dispatch, 'panes', return_value=self.rows))
        self.enterContext(patch.object(dispatch, 'hubs', return_value={row['pane_id']: 'work' if row['pane_id'] in ('w1:p3', 'w1:p7') else 'personal' for row in self.rows}))
        self.send = self.enterContext(patch.object(dispatch, '_send', return_value=(202, '已发送')))
        self.enterContext(patch.object(direct, '_last', None))
        self.talk = [dict(id='a', role='me', text='论文写到哪了'), dict(id='b', role='bot', text='第三章')]
        self.enterContext(patch.dict(direct._asked, clear=True))
        self.enterContext(patch.object(direct.diary, 'recent', side_effect=lambda count: self.talk[-count:]))
        self.enterContext(patch.object(mac.apps, 'running', return_value=['微信', '飞书']))
        self.enterContext(patch.object(mac.apps, 'installed', return_value=[(mac.apps.App(name, f'/Applications/{name}.app'), (name,)) for name in ('微信', '飞书', '日历')]))
        self.moved = self.enterContext(patch.object(mac, 'handle', return_value=dict(ok=True, spoken='微信关了')))
        self.answer, self.risk = '想要：闲聊｜不管', (False, '改标题')
        self.enterContext(patch.object(direct.judge, '_ask', side_effect=self.model))
        self.enterContext(patch.object(direct.judge, 'log'))
        self.asked = []
        self.addCleanup(self.sent)       # 后台投递做完再收场，别串到下一条

    def model(self, system, user, most, model):
        """模型：要办什么的问答用 answer，要不要先问的用 risk。"""
        if '这句话要办什么' not in system:
            return f'{self.risk[1]}｜{"问" if self.risk[0] else "不问"}'
        self.asked.append((system, user))
        return self.answer

    def sent(self):
        """等后面那几条投递做完。"""
        both = threading.Barrier(4)         # 四条投递线都空下来，前面的就都做完了
        for one in [dispatch._sending.submit(both.wait, 5) for _ in range(4)]:
            one.result(6)

    def say(self, text, answer=None, **more):
        self.answer = answer or self.answer
        return direct.handle(text, **more)

    def test_the_model_reads_the_rules_and_what_is_at_hand(self):
        self.say('随便说说', at='w1:p1')
        system, user = self.asked[0]
        for name in ('aim', 'mac'):
            self.assertIn(direct.judge.rule(name), system)
        for line in ('B 论文完善', '工作会话（编号 名字）：12 货代规则修复', '；额度：', '现在开着的软件：微信；飞书', '装着没开的软件：日历', '他正在看：会话「论文完善」', '用户：论文写到哪了\n助手：第三章', '用户这句：随便说说'):
            self.assertIn(line, user)

    def test_rules_are_read_afresh(self):
        with patch.object(direct.judge, 'rule', side_effect=lambda name: '# 这句话要办什么 新规矩'):
            self.say('随便说说')
        self.assertIn('新规矩', self.asked[0][0])

    def test_rest_once_is_not_computer_sleep(self):
        result = self.say('休眠', '想要：暂时不参与对话｜助手休眠｜休眠')
        self.assertIs(result['restOnce'], True)
        self.assertNotIn('outputMuted', result)
        self.moved.assert_not_called()

    def test_output_mute_is_not_mac_volume(self):
        for action, muted in [('静音', True), ('取消静音', False)]:
            result = self.say('控制助手声音', '想要：助手声音｜助手播报｜'+action)
            self.assertIs(result['outputMuted'], muted)
        self.assertIsNone(self.say('不明确', '想要：助手声音｜助手播报｜调大'))
        self.moved.assert_not_called()
        self.say('电脑静音', '想要：系统声音｜电脑｜静音')
        self.assertEqual(self.moved.call_args.args[0], '静音')

    def test_opens(self):
        self.assertEqual(self.say('论文那个打开', '想要：看论文｜看会话｜论文完善'), dict(spoken='打开论文完善', open='/s/w1%3Ap1'))
        self.assertEqual(self.say('打开会话地', '想要：看｜看会话｜B 论文完善')['open'], '/s/w1%3Ap1')
        self.assertEqual(self.say('货代那个', '想要：看｜看会话｜货代规则修复')['open'], '/s/w1%3Ap3', '工作会话也能看')
        self.assertEqual(self.say('电脑上打开论文', '想要：看｜看会话｜论文完善｜电脑上'), dict(spoken='打开论文完善', open='/s/w1%3Ap1', far=True))
        self.assertEqual(self.say('看看额度', '想要：看额度｜看页面｜额度')['open'], '/quota')

    def test_never_guesses_a_name(self):
        for answer in ('想要：看｜看会话｜没有这个', '想要：看｜看会话｜灵动岛', '想要：看｜看页面｜没有这页', '想要：说｜带话｜灵动岛', '想要：说｜带话｜没有这个', '想要：说｜带话｜论文完善', '想要：看｜看会话', '看不懂'):
            with self.subTest(answer=answer):
                self.assertIsNone(self.say('那个', answer))
        self.send.assert_not_called()
        self.assertEqual(self.say('那个', '想要：看｜看会话｜G')['open'], '/s/w1%3Ap5', '同名的说编号就分得清')

    def test_passes_words_on(self):
        self.assertEqual(self.say('跟论文说标题改短', '想要：改标题｜带话｜个人总管｜说全了', heard=True), dict(spoken='好，转给个人总管'))
        self.sent()
        self.assertEqual((self.send.call_args.args[0]['id'], self.send.call_args.args[1]), ('w1:p6', '跟论文说标题改短'+direct.HEARD))
        self.assertIn('个人总管', direct.lately())
        self.assertIn('标题改短', dispatch.compose('再跟它说快一点'))
        self.say('论文标题改短', '想要：改｜带话｜个人总管｜说全了')
        self.sent()
        self.assertEqual(self.send.call_args.args[1], '论文标题改短', '打字的不说是听写')

    def test_words_go_to_a_hub_as_he_said_them(self):
        """带话只到两位总管，发的是原话；模型写别的会话、没这位总管，都不发。"""
        for text, hub in (('让论文把标题改短', '个人总管'), ('让会话十二查一下重量', '工作总管')):
            self.assertEqual(self.say(text, f'想要：派活｜带话｜{hub}｜说全了')['spoken'], '好，转给'+hub)
            self.sent()
            self.assertEqual(self.send.call_args.args[1], text)
        self.send.reset_mock()
        for answer in ('论文完善｜说全了', '个人总管｜要补', '个人总管', '论文完善｜把标题改短', '总管', ''):
            self.assertIsNone(self.say('让论文把标题改短', '想要：派活｜带话｜'+answer))
        self.rows[:] = self.rows[:-1]
        self.assertIsNone(self.say('让会话十二查一下重量', '想要：派活｜带话｜工作总管｜说全了'))
        self.send.assert_not_called()

    def test_who_may_be_told_is_decided_in_one_place(self):
        """工作会话能不能带话，由派活那一处说了算，这里不另设一道。"""
        with patch.object(dispatch, 'order', return_value=(202, dict(ok=True, spoken='已发给货代'))) as order:
            self.assertEqual(self.say('让货代继续', '想要：继续｜带话｜工作总管｜说全了')['spoken'], '已发给货代')
        self.assertEqual(order.call_args.args[0]['pane_id'], 'w1:p7')

    def test_risky_words_still_ask_first(self):
        self.risk = True, '删除旧稿'
        got = self.say('让论文把旧稿删掉', '想要：删旧稿｜带话｜个人总管｜说全了', heard=True)
        self.send.assert_not_called()
        self.assertIn('确认吗', got['spoken'])
        self.assertNotIn('听写', got['spoken'])
        dispatch.pending.told(dispatch.pending.current())
        dispatch.confirm(dispatch.pending.current()['id'])
        self.assertEqual(self.send.call_args.args[1], '让论文把旧稿删掉'+direct.HEARD)

    def test_moves_the_computer(self):
        self.assertEqual(self.say('微信飞书都关了', '想要：关两个｜电脑｜关闭 微信；关闭 飞书', locked=True)['spoken'], '微信关了')
        self.assertEqual(self.moved.call_args.args[:2], ('关闭 微信；关闭 飞书', True))

    def test_left_to_the_front(self):
        self.assertIsNone(self.say('今天天气怎么样'))
        self.assertIsNone(self.say('长'*(aim.LONGEST+1), '想要：关｜电脑｜关闭 微信'))
        with patch.object(direct.judge, '_ask', side_effect=OSError('断网')):
            self.assertIsNone(direct.handle('关掉微信'))
        with patch.object(dispatch, '_sessions', side_effect=RuntimeError('查不清')):
            self.assertIsNone(direct.handle('让论文完善继续往下做'))
        self.moved.assert_not_called()

    def test_page_that_lost_its_turn_does_nothing(self):
        for answer in ('想要：继续｜带话｜个人总管｜说全了', '想要：关｜电脑｜关闭 微信', '想要：看｜看会话｜论文完善'):
            self.assertIsNone(self.say('那个论文', answer, still=lambda: False))
        self.send.assert_not_called()
        self.moved.assert_not_called()

    def test_answers_first_and_says_so_if_it_fails(self):
        """先应一声再投递，不让他等；没发成、对方有确认框先存着、投递时出错的，都补一句。"""
        for result, why in (((409, '输入框里有草稿'), '不确定'), ((409, '会话在等确认'), '先存着'), (RuntimeError('断了'), '不确定'), ((403, '不许发'), '收不了'), ((202, '已发送'), '')):
            with self.subTest(why=why), patch.object(dispatch.follow, 'tell') as tell:
                go = threading.Event()
                def slow(*args, **more):
                    go.wait(5)
                    if isinstance(result, Exception):
                        raise result
                    return result
                self.send.side_effect = slow
                self.assertEqual(self.say('让论文继续', '想要：继续｜带话｜个人总管｜说全了')['spoken'], '好，转给个人总管')      # 这时还没投递完
                tell.assert_not_called()
                self.assertTrue(list(dispatch.held._folder().glob('*.*')), '应声前已经落盘，服务重启也不丢')
                go.set()
                self.sent()
                if isinstance(result, Exception):
                    dispatch.held.flush()           # 发到一半断的，后台下一轮会说
                self.assertIn(why, tell.call_args.args[0]) if why else tell.assert_not_called()
                dispatch.held.cancel('w1:p6')

    def test_a_promised_word_survives_restart_and_a_change_of_window(self):
        """应过声、还没投出去服务就重启了：后台接着发，不念第二遍；连着两句按先后发；换到别的窗口也照发。"""
        self.send.side_effect = None
        self.send.return_value = 202, '已发送'
        with patch.object(dispatch._sending, 'submit'), patch.object(dispatch.follow, 'tell') as tell:
            for text in ('让论文改标题', '让论文改摘要'):
                self.answer = '想要：改｜带话｜个人总管｜说全了'
                turns = iter((True, True, True))
                self.assertEqual(direct.handle(text, still=lambda: next(turns, False))['spoken'], '好，转给个人总管')
            self.send.assert_not_called()
            dispatch.held.flush()
            dispatch.held.flush()
            tell.assert_not_called()
        self.assertEqual([call.args[1] for call in self.send.call_args_list], ['让论文改标题', '让论文改摘要'])

    def test_two_blocked_words_are_both_told(self):
        """总管有确认框，连说两句都没走成：两句都说先存着；中途他说不发了的，不会又冒出来。"""
        self.send.side_effect, self.send.return_value = None, (409, '会话在等确认')
        with patch.object(dispatch._sending, 'submit'), patch.object(dispatch.follow, 'tell') as tell:
            for text in ('让论文改标题', '让论文改摘要'):
                self.say(text, '想要：改｜带话｜个人总管｜说全了')
            dispatch.held.deliver('w1:p6')
            self.assertIn('那2句先存着', tell.call_args.args[0])
            dispatch.held.deliver('w1:p6')
            tell.assert_called_once()
            self.send.return_value = 202, '已发送'
            dispatch.held.flush()
            dispatch.held.flush()
            self.assertEqual(tell.call_count, 3, '存过的，发出去各念一声')
            self.say('让论文改结论', '想要：改｜带话｜个人总管｜说全了')
            item, = dispatch.held.rows()
            dispatch.held.cancel('w1:p6')
            self.assertFalse(dispatch.held._stuck('w1:p6', item))
            self.assertEqual(dispatch.held.rows(), [])

    def test_what_the_named_session_waits_for_is_checked(self):
        """话交给总管，把关时看的还得是各会话自己在等什么。"""
        with patch.object(dispatch, '_sessions', side_effect=lambda reuse=False: iter([(dict(id='B', title=title, awaiting=waits), {}) for title, waits in (('论文完善', '你拍 旧稿：删掉合并/先留'), ('灵动岛', ''))])):
            self.assertEqual(dispatch.awaited(dict(title='个人总管', awaiting='')), '会话B 论文完善在等「你拍 旧稿：删掉合并/先留」')
            self.assertEqual(dispatch.awaited(dict(title='灵动岛', awaiting='选颜色')), '选颜色')

    def test_starts_before_he_is_done(self):
        """说完、还在改错字时就开始听懂；等页面把话送来，不再问第二遍。"""
        self.answer = '想要：看论文｜看会话｜论文完善'
        self.assertTrue(direct.quick(direct.ask('打开轮文', 'w1:p1')))
        direct.same('打开轮文', '打开论文')
        self.assertEqual(self.say('打开论文', at='w1:p1')['open'], '/s/w1%3Ap1')
        self.assertEqual({user.rsplit('：', 1)[1] for _, user in self.asked}, {'打开轮文'})
        self.asked.clear()
        self.say('打开论文', at='w1:p1')
        self.assertTrue(self.asked, '办过就不算了，同一句再说得重新听')

    def test_the_line_before_was_just_done(self):
        """上一句还在办就接着说「把它关了」：等上一句办完，得按新的前文重新听，不能沿用提前听懂的。"""
        direct.ask('把它关了', 'w1:p1').result()
        self.assertNotIn('打开微信', self.asked[-1][1])
        self.asked.clear()
        self.talk += [dict(id='c', role='me', text='打开微信'), dict(id='d', role='bot', text='打开微信')]
        self.say('把它关了', at='w1:p1')
        self.assertIn('助手：打开微信', self.asked[0][1])

    def test_trouble_while_understanding_goes_to_the_front(self):
        with patch.object(aim, 'aim', side_effect=KeyError('坏了')), patch.object(direct, 'log') as log:
            self.assertIsNone(self.say('打开论文'))
            self.assertFalse(direct.quick(direct.ask('打开论文')))
        self.assertIn('KeyError', log.call_args.args[0])

    def test_what_he_looks_at_changed_meanwhile(self):
        direct.ask('让它继续', 'w1:p1').result()
        self.asked.clear()
        self.say('让它继续', at='w1:p2')
        self.assertIn('他正在看：会话「审核网页变深色」', self.asked[0][1])


class Settle(Direct):
    """听写定稿：改错字和听懂一起跑。"""
    def setUp(self):
        super().setUp()
        from tower_plugins.voice.ui import mirror_voice_record as record
        self.record, self.polishing, self.fixed = record, threading.Event(), None
        self.enterContext(patch.object(record.polish, 'polish', side_effect=lambda text, *_: self.polishing.wait(3) and self.fixed or text))
        self.enterContext(patch.object(record.diary, 'heard'))

    def test_clear_words_do_not_wait_for_the_polish(self):
        self.answer = '想要：关｜电脑｜关闭 微信'
        self.assertEqual(self.record.settle('关掉微信', '听写'), dict(text='关掉微信'))
        self.assertFalse(self.polishing.is_set())
        self.polishing.set()

    def test_other_words_are_polished(self):
        self.answer, self.fixed = '想要：改｜带话｜个人总管｜说全了', '跟论文说标题改短'
        threading.Timer(.05, self.polishing.set).start()
        self.assertEqual(self.record.settle('跟轮文说标题改短', '听写'), dict(text='跟论文说标题改短'))
        self.asked.clear()
        self.assertEqual(self.say('跟论文说标题改短'), dict(spoken='好，转给个人总管'))
        self.assertEqual(self.asked, [], '改过错字的还认得是那句')

    def test_knows_what_he_is_looking_at(self):
        self.polishing.set()
        self.record.saw('phone', 'w1:p1', '/s/w1%3Ap1')
        self.record.settle('让它继续', '听写', True, 'phone')
        next(iter(direct._asked.values()))[1].result()
        self.assertIn('他正在看：会话「论文完善」', self.asked[0][1])

    def test_waiting_for_a_yes_changes_nothing(self):
        with patch.object(dispatch.pending, 'current', return_value=dict(id='1')):
            self.assertEqual(self.record.settle('确认', '听写'), dict(text='确认'))
        self.assertEqual(self.asked, [])


if __name__ == '__main__':
    unittest.main()
