"""语音设提醒：写进 Tower 自己的提醒，时间念清楚；全部写在临时目录。"""
import datetime as dt
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'skills/central-hub/scripts'))
from tower_plugins.voice.talk import voice_dispatch as dispatch, voice_remind as remind
from tower_plugins.remind import mirror_remind_store as store

NIGHT = dt.datetime(2026, 3, 9, 1, 56).timestamp()


class Remind(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.enterContext(mock.patch.dict(os.environ, TOWER_TODO_FILE=str(Path(folder.name)/'todo.md'),
                                          TOWER_REMIND_STATE=str(Path(folder.name)/'state.json'), TOWER_LOG_DIR=folder.name))
        store.clear_cache()
        self.addCleanup(store.clear_cache)

    def test_set_look_and_cancel(self):
        got = remind.add('03-09 09:30', '看开源整理', NIGHT)
        self.assertEqual(got, dict(ok=True, spoken='设好了，今天9点30分提醒你：看开源整理'))
        self.assertEqual([(row['text'], row['at']) for row in store.refresh(NIGHT)], [('看开源整理', dt.datetime(2026, 3, 9, 9, 30).timestamp())])
        self.assertIn('明天9点', remind.add('03-10 09:00', '看装修报价', NIGHT)['spoken'])
        self.assertIn('3月12号', remind.add('03-12 09:00', '交报价', NIGHT)['spoken'])
        self.assertTrue(remind.listed(NIGHT)['words'].startswith('还没到点的提醒 3 条：今天9点30分，看开源整理；'))
        self.assertIn('哪条', remind.drop('报价', NIGHT)['spoken'])
        self.assertFalse(remind.drop('', NIGHT)['ok'])
        self.assertFalse(remind.drop('没有的', NIGHT)['ok'])
        self.assertTrue(remind.drop('开源', NIGHT)['ok'])
        self.assertEqual(len(store.refresh(NIGHT)), 2)

    def test_unclear_or_past_time_is_not_set(self):
        for when, note in (('回头', '看报价'), ('03-08 09:00', '看报价'), ('09:30', ' ')):
            with self.subTest(when=when):
                self.assertFalse(remind.add(when, note, NIGHT)['ok'])
        self.assertEqual(store.refresh(NIGHT), [])

    def test_only_when_he_just_spoke(self):
        with mock.patch.object(dispatch, '_prompts', return_value=[]), mock.patch.object(dispatch.pending, 'heard', return_value=None):
            self.assertFalse(dispatch.remind('30m', '看报价')['ok'])
        with mock.patch.object(dispatch, '_prompts', return_value=[]), \
                mock.patch.object(dispatch.pending, 'heard', return_value=dict(locked=True)):
            self.assertTrue(dispatch.remind('30m', '看报价')['ok'])
            self.assertIn('看报价', dispatch.remind('查看')['words'])
            self.assertTrue(dispatch.remind('取消', '看报价')['ok'])

    def test_command_written_as_an_answer_is_caught(self):
        from tower_plugins.voice.talk.voice_web_audio import TYPED
        self.assertTrue(TYPED.match('remind "03-09 09:30" "看报价"'))


class Now(unittest.TestCase):
    def test_every_sentence_carries_the_time(self):
        with mock.patch.object(dispatch.time, 'localtime', return_value=dt.datetime(2026, 3, 9, 1, 56).timetuple()):
            self.assertEqual(dispatch._now(), '（现在：03-09 周一 01:56）')
            with mock.patch.object(dispatch, 'SINCE', '03-09 01:10'):
                self.assertIn('Tower 上次重启：03-09 01:10，已经起来了', dispatch._now())

    def test_start_time_only_inside_the_web_service(self):
        self.assertEqual(dispatch._since(), '')
        with mock.patch.object(dispatch.sys, 'argv', ['/x/mirror_server.py']):
            self.assertRegex(dispatch._since(), r'^\d\d-\d\d \d\d:\d\d$')
            with mock.patch.object(dispatch.subprocess, 'run', side_effect=OSError):
                self.assertEqual(dispatch._since(), '')


if __name__ == '__main__':
    unittest.main()
