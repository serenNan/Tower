"""点名「每次回复都念」的会话：页面一直开着、连着回几句、中间又派了活，回复都要念到，一句不重不漏。"""
import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from tower_plugins.voice.talk import voice_follow as follow, voice_replies as replies

NOON = int(time.time())      # 念过的按文件时刻清理，要和真钟对得上


class AlwaysTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder)/'chat.jsonl'
        self.path.touch()
        self.now, self.busy, self.updated, self.agent, self.last = NOON, False, NOON, 'agy', ''
        self.enterContext(patch.dict('os.environ', TOWER_VOICE_FOLLOW_DIR=folder+'/follow'))
        self.enterContext(patch.object(follow.time, 'time', lambda: self.now))
        self.enterContext(patch.object(replies.transcript, 'transcript_path', return_value=self.path))
        self.enterContext(patch.object(follow.judge, 'worth', return_value=True))
        follow.set_scope('all')
        follow.keep_telling('调度台', True)

    def line(self, obj):
        with self.path.open('a') as file:
            file.write(json.dumps(obj, ensure_ascii=False)+'\n')

    def says(self, text, mine=False, **more):
        """会话记录里添一句。mine：用户说的。"""
        at = datetime.fromtimestamp(self.now).astimezone().isoformat()
        if self.agent == 'agy':
            kind = dict(source='USER_EXPLICIT', type='USER_INPUT') if mine else dict(source='MODEL', type='PLANNER_RESPONSE')
            self.line(dict(kind, status='DONE', created_at=at, step_index=0, content=text, **more))
        else:
            role = 'user' if mine else 'assistant'
            self.line(dict(type=role, timestamp=at, message=dict(role=role, content=[dict(type='text', text=text)], **more)))

    def look(self):
        """页面来问一次有没有要念的，有就领走。"""
        got = self.news()
        if got:
            self.assertTrue(follow.take(got['ids']))
        return got and got['text']

    def news(self):
        row = dict(pane_id='w1:p1', title='#T 调度台', id='T', personal=True, busy=self.busy, updated=0 if self.busy else self.updated, awaiting='', last_line=self.last, agent=self.agent, session='s')
        follow.notice([row])
        return follow.news([row])

    def start(self, at, text='', spoken=True):
        self.now = NOON+at
        if text:
            self.says(text, mine=True)
        if spoken:
            follow.watch('w1:p1', '#T 调度台', 's')
        self.busy = True
        return self.look()

    def finish(self, at, text, seen=True):
        """回完一句停下；seen：会话页正开着，立刻算看过。"""
        self.now = NOON+at
        self.says(text)
        self.busy, self.updated, self.last = False, self.now, text
        if seen:
            self.now += 1
            follow.read('w1:p1')

    def after(self, at):
        self.now = NOON+at
        return self.look()

    def test_open_page_does_not_swallow_it(self):
        """会话页一直开着，每回一句都立刻算看过：点过名的照样念，没点名的照旧不念。"""
        self.start(0, '查一下额度能不能分')
        self.finish(15, '能分。底子都在')
        self.assertEqual(self.after(25), '调度台：能分')
        self.assertIsNone(self.after(28), '只念一遍')
        self.start(60, spoken=False)                 # 别的会话报上来，它自己又回了一句
        self.finish(70, '查完了，没有现成的')
        self.assertEqual(self.after(80), '调度台：查完了，没有现成的')
        follow.keep_telling('调度台', False)
        self.start(100, '再看看')
        self.finish(110, '看过了')
        self.assertIsNone(self.after(120))

    def test_quick_replies_are_all_told(self):
        """还没来得及念又派了一句、它自己又接着回了一句：前面的不丢，按先后一起念。"""
        self.start(0, '查一下额度')
        self.finish(15, '已经派人去查')
        self.assertIsNone(self.start(17, '把窗口改大'), '正忙着，先不念')
        self.finish(25, '改好了。还顺手对齐了')
        self.start(26, spoken=False)
        self.finish(40, '额度查完了')
        self.assertEqual(self.after(50), '调度台：已经派人去查。改好了。额度查完了')
        self.assertIsNone(self.after(60))

    def test_reply_faster_than_a_look(self):
        """一两秒就答完，查的时候没见它忙过：照样念；状态只是又存了一遍、没说新的，不念。"""
        self.look()
        self.finish(20, '放心，查完就告诉你')
        self.assertIsNone(self.after(22), '刚停下几秒，可能接着干')
        self.assertEqual(self.after(26), '调度台：放心，查完就告诉你')
        self.updated = NOON+40
        self.assertIsNone(self.after(50))
        self.assertFalse(follow.watching())
        self.finish(60, '查完了')
        self.assertEqual(self.after(70), '调度台：查完了')

    def test_given_back(self):
        """领走了没念成：还回来时它已经在干下一件、或下一句都念过了，没念的那句照样念到，念过的不重。"""
        for told in (False, True):
            with self.subTest(told=told):
                self.setUp()
                self.start(0, '查一下额度')
                self.finish(15, '已经派人去查')
                self.now = NOON+25
                ids = self.news()['ids']
                self.assertTrue(follow.take(ids))
                self.start(27, '把窗口改大')
                if not told:
                    follow.back(ids)
                self.finish(40, '改好了')
                self.assertEqual(self.after(50), '调度台：改好了' if told else '调度台：已经派人去查。改好了')
                if told:
                    follow.back(ids)
                    self.assertEqual(self.after(60), '调度台：已经派人去查')
                self.assertIsNone(self.after(70))

    def test_busy_again_with_nothing_new(self):
        """又忙了一下、没说新的：不把上一句再念一遍。"""
        self.start(0, '查一下额度')
        self.finish(15, '能分')
        self.assertEqual(self.after(25), '调度台：能分')
        self.start(30, spoken=False)
        self.busy, self.updated = False, NOON+40
        self.assertIsNone(self.after(50))
        self.assertFalse(follow.watching())

    def test_quiet_for_hours_then_a_quick_reply(self):
        """闲了大半天，一两秒答完一句：照样念；点名之前的旧话不翻出来。"""
        self.says('昨天的旧话')
        self.now += 1
        self.look()
        self.updated = self.now = NOON+2
        self.assertIsNone(self.after(10), '状态又存了一遍')
        self.finish(7*3600, '在的')
        self.assertEqual(self.after(7*3600+10), '调度台：在的')

    def test_two_pages_at_once(self):
        """一个页面刚查完、它又回了一句：那个页面领不走旧的那份，两句都念到。"""
        self.start(0, '查一下额度')
        self.finish(15, '已经派人去查')
        self.now = NOON+25
        old = self.news()['ids']
        self.finish(26, '查完了')
        self.now = NOON+35
        new = self.news()
        self.assertFalse(follow.take(old))
        self.assertEqual(new['text'], '调度台：已经派人去查。查完了')
        self.assertTrue(follow.take(new['ids']))

    def test_second_reply_right_before_taking(self):
        """查到第一句、还没领走，它又秒回一句：领走之后第二句接着念。"""
        self.start(0, '查一下额度')
        self.finish(15, '已经派人去查')
        self.now = NOON+25
        old = self.news()['ids']
        self.finish(26, '查完了')
        self.now = NOON+28
        self.assertIsNone(self.news())
        self.assertTrue(follow.take(old))
        self.assertEqual(self.after(35), '调度台：查完了')

    def test_no_record_to_read(self):
        """读不到会话记录的：停下后念状态里的那句，只念一遍。"""
        with patch.object(replies.transcript, 'transcript_path', return_value=None):
            self.start(0)
            self.busy, self.updated, self.last = False, NOON+15, '做好了'
            self.assertEqual(self.after(25), '调度台：做好了')
            self.updated = NOON+30
            self.assertIsNone(self.after(40))

    def test_words_between_steps_are_not_replies(self):
        """动手途中顺口说的不算一次回复。"""
        for self.agent, key, going, done in ('claude', 'stop_reason', 'tool_use', 'end_turn'), ('pi', 'stopReason', 'toolUse', 'stop'):
            with self.subTest(agent=self.agent):
                self.path.write_text('')
                self.start(0, '改一下')
                self.now += 5
                self.says('先看看代码', **{key: going})
                self.line(dict(type='attachment', timestamp=datetime.fromtimestamp(self.now).astimezone().isoformat(), attachment=dict(type='file', filename='src/a.py')))
                self.now += 5
                self.says('改好了', **{key: done})
                self.assertEqual([one['回复'] for one in replies.recent(self.agent, 's', NOON, every=True)], ['改好了'])

    def test_another_session_in_the_same_window(self):
        """窗口里换了一段对话：旧的那段不并进来。"""
        self.start(0, '查一下额度')
        self.finish(15, '已经派人去查')
        other = dict(pane_id='w1:p1', title='#T 调度台', id='T', personal=True, busy=False, updated=self.now, awaiting='', last_line='', agent='agy', session='other')
        self.now += 10
        follow.notice([other])
        self.assertIsNone(follow.news([other]))


if __name__ == '__main__':
    unittest.main()
