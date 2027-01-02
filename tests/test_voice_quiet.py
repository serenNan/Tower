"""问「谁卡住了、谁在等谁」：会话多久没动静、是不是报错停下、上级在等哪个下级。"""
import json
import os
import time
from unittest.mock import patch

from tests import test_voice_dispatch as base
from tower_plugins.voice.talk import voice_quiet as quiet

dispatch = base.dispatch


class Quiet(base.Dispatch):
    """借派话那套假会话；那边的考题不在这里再跑一遍。"""

    def setUp(self):
        super().setUp()
        self.parents = {}
        self.enterContext(patch.object(dispatch, '_pane_parents', side_effect=lambda: self.parents))
        quiet._errors.clear()
        for number, row in enumerate(self.rows[:3], 1):
            row['agent_session'] = {'value': f's{number}'}

    def state(self, number, minutes=0, busy=True, last=None, **more):
        """第几个会话：多久前有过新记录、在不在跑、最后一条是什么。"""
        path, at = self.root/f's{number}.jsonl', time.time()-minutes*60
        path.write_text(json.dumps(dict(type='assistant', message=dict(role='assistant', content=[dict(type='text', text=last or '在改')])))+'\n')
        os.utime(path, (at, at))
        (self.root/f's{number}.json').write_text(json.dumps(dict(transcript=str(path), **more)))
        self.rows[number-1]['agent_status'] = 'working' if busy else 'idle'
        return path

    def test_says_who_is_stuck_and_for_how_long(self):
        self.state(1, 25), self.state(2, 3), self.state(3, 200, busy=False)
        words = dispatch.compose('谁卡住了')
        self.assertIn('没动静1个：测试一〔B号〕：超过 20 分钟没动静', words)
        self.assertIn('在跑1个：', words)
        self.assertIn('停着1个：', words)                                  # 停着的再久也不算卡住
        self.assertLess(words.index('没动静1个'), words.index('在跑1个'))

    def test_error_comes_first(self):
        self.state(1, 25), self.state(3, 5, busy=False, last='API Error: 500 坏了'), self.state(2, busy=False, awaiting='你拍 选哪个')
        words = dispatch.compose('都怎么样了')
        at = [words.index(one) for one in ('出错停了1个', '没动静1个', '等用户1个')]
        self.assertEqual(at, sorted(at))
        self.assertNotIn('API Error', words)
        spoken = dispatch.summary()['spoken']
        self.assertLess(spoken.index('1个出错停了：其它'), spoken.index('1个没动静：测试一'))
        self.state(3, 0, busy=False, last='接着做完了')
        self.assertNotIn('出错停了', dispatch.compose('现在呢'))              # 又有了新回复就不算

    def test_helpers_count_as_moving(self):
        path = self.state(1, 60)
        for inner in ('subagents', 'subagents/workflows/wf_1'):
            with self.subTest(inner):
                one = path.with_suffix('')/inner/'a.jsonl'
                one.parent.mkdir(parents=True, exist_ok=True)
                one.write_text('{}')
                self.assertNotIn('没动静', dispatch.compose('谁卡住了'))
                one.unlink()
                self.assertIn('没动静', dispatch.compose('谁卡住了'))

    def test_ten_minutes_is_the_line(self):
        self.state(1, 9)
        self.assertNotIn('没动静', dispatch.compose('谁卡住了'))
        self.state(1, 11)
        self.assertIn('超过 10 分钟没动静', dispatch.compose('谁卡住了'))

    def test_unchanged_record_is_read_once(self):
        self.state(1, busy=False)
        with patch.object(quiet, 'stuck', return_value='') as read:
            dispatch.compose('一'), dispatch.compose('二')
            self.assertEqual(read.call_count, 1)

    def test_old_question_does_not_hide_it(self):
        self.state(1, 45, awaiting='你拍 上一轮问的')
        self.assertIn('没动静1个：测试一', dispatch.compose('谁卡住了'))
        self.assertNotIn('在等你：', dispatch.summary()['spoken'])

    def test_unknown_is_not_guessed(self):
        self.rows[0]['agent_status'] = 'working'
        self.assertNotIn('没动静', dispatch.compose('谁卡住了'))
        (self.root/'s1.json').write_text(json.dumps(dict(transcript='', updated='2020-01-01T00:00:00')))      # 没有会话记录，状态还是上一轮写的
        self.assertNotIn('没动静', dispatch.compose('谁卡住了'))

    def test_does_not_repeat_every_minute(self):
        pane = dict(pane_id='w1:p8', agent_session={'value': 'front'})
        self.state(1, 21)
        dispatch.compose('谁卡住了', pane=pane)
        dispatch.knows(pane)
        self.state(1, 24)
        self.assertNotIn('有变化的', dispatch.compose('嗯', pane=pane))
        self.state(1, 31)
        self.assertIn('超过 30 分钟', dispatch.compose('嗯', pane=pane))

    def test_says_who_waits_for_whom(self):
        self.parents = {'w1:p3': 'w1:p1'}
        for child, want in ((dict(), '其它还在跑'), (dict(minutes=40), '其它一直没动静'), (dict(busy=False, last='API Error: 断了'), '其它出错停了，等不到'),
                            (dict(busy=False, awaiting='你拍 甲还是乙'), '其它在等用户')):
            with self.subTest(want=want):
                self.state(1, busy=False), self.state(3, **child)
                self.assertIn('在等下级：'+want, dispatch.compose('谁在等谁'))
        self.state(1), self.state(3, busy=False)
        self.assertNotIn('在等下级', dispatch.compose('谁在等谁'))              # 下级停下了、窗口还没关，不算在等
        self.state(3), self.state(1, busy=False, awaiting='你拍 选哪个')
        self.assertNotIn('在等下级', dispatch.compose('谁在等谁'))              # 它自己就在等用户
        self.parents = {'w1:p7': 'w1:p1', 'w1:p2': 'w1:p6', 'w1:p1': 'w1:p1'}
        self.state(1, busy=False)
        self.assertNotIn('在等下级', dispatch.compose('谁在等谁'))              # 关掉了的、指向自己的不算

    def test_list_and_progress_say_it_too(self):
        self.state(1, 130), self.state(2)
        self.hear('谁卡住了')
        self.assertIn('超过 2 小时没动静', dispatch.look_at('会话列表')['words'])
        self.assertIn('没动静：超过 2 小时没动静', dispatch.tasks_of('测试一')['进度'])


for name in [name for name in dir(base.Dispatch) if name.startswith('test')]:
    if name not in vars(Quiet):
        setattr(Quiet, name, None)
del base
