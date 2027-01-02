"""定时查语音对话：没说话不叫人、只叫对得上的那一个、消息不带原文、没送到就推手机并留到下次。"""
import json
import os
import plistlib
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tower_plugins.voice.talk import voice_diary, voice_review as vr

ROOT = Path(__file__).resolve().parents[1]


class Review(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_LOG_DIR': str(self.home), vr.KEY: '语音助手'}))
        self.titles('#B 语音助手', '#L 语音助手声音优化')
        from tower_plugins.messages import say as _say
        self.deliver = self.enterContext(mock.patch.object(_say, 'deliver', return_value=(True, '')))
        self.phone = self.enterContext(mock.patch.object(vr, 'to_phone', return_value=True))

    def titles(self, *names):
        agents = [dict(pane_id=f'w1:p{at}', terminal_title_stripped=name) for at, name in enumerate(names)]
        out = SimpleNamespace(returncode=0, stdout=json.dumps(dict(result=dict(agents=agents))))
        self.enterContext(mock.patch.object(vr.subprocess, 'run', return_value=out))

    def test_wakes_the_right_session_without_the_words(self):
        voice_diary.add('me', '帮我看看晚饭')
        voice_diary.add('bot', '好')
        vr.main()
        (pane, _, _, text), _ = self.deliver.call_args
        self.assertEqual(pane, 'w1:p0')
        self.assertIn('说了 1 句', text)
        self.assertNotIn('晚饭', text)

    def test_silent_when_nothing_new_was_said(self):
        voice_diary.add('news', '念了进展')
        vr.main()
        self.deliver.assert_not_called()
        voice_diary.add('me', '在吗')
        vr.main()
        vr.main()
        self.deliver.assert_called_once()

    def test_off_when_no_session_is_set(self):
        voice_diary.add('me', '在吗')
        with mock.patch.dict(os.environ, {vr.KEY: ''}):
            vr.main()
        self.deliver.assert_not_called()

    def test_undelivered_goes_to_phone_and_is_checked_again(self):
        voice_diary.add('me', '在吗')
        self.deliver.return_value = (False, '离线')
        vr.main()
        self.phone.assert_called_once()
        self.deliver.return_value = (True, '')
        vr.main()
        self.assertIn('说了 1 句', self.deliver.call_args[0][3])

    def test_first_failure_does_not_lose_that_stretch(self):
        voice_diary.add('me', '在吗')
        self.deliver.return_value = (False, '离线')
        vr.main()
        self.deliver.return_value = (True, '')
        with mock.patch.object(vr.time, 'time', return_value=time.time()+6*3600+60):
            vr.main()
        self.assertEqual(self.deliver.call_count, 2)
        self.assertIn('说了 1 句', self.deliver.call_args[0][3])

    def test_missing_or_double_name_is_not_guessed(self):
        voice_diary.add('me', '在吗')
        for names in (('别的',), ('#B 语音助手', '#C 语音助手')):
            self.titles(*names)
            vr.main()
        self.deliver.assert_not_called()
        self.assertEqual(self.phone.call_count, 2)

    def test_counts_across_midnight(self):
        folder = self.home/'voice-talk'
        folder.mkdir()
        for day, at in (('2026-01-01', '20:00:00'), ('2026-01-01', '23:59:00'), ('2026-01-02', '00:01:00'), ('2026-01-02', '04:00:00')):
            with (folder/f'{day}.jsonl').open('a') as out:
                out.write(json.dumps(dict(at=at, role='me', text='在吗'))+'\n')
        self.assertEqual(vr.spoken('2026-01-01 21:00:00', '2026-01-02 03:00:00'), 2)

    def test_broken_record_falls_back_to_last_hours(self):
        (self.home/'voice-review.json').write_text('{"until": "坏了"}')
        now = time.time()
        self.assertEqual(vr._since(now), time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now-vr.FIRST_S)))


class PlistTest(unittest.TestCase):
    def test_runs_this_module_every_six_hours(self):
        d = plistlib.loads((ROOT/'skills/central-hub/launchd/com.tower.voice-review.plist').read_bytes())
        self.assertEqual(d['ProgramArguments'][1:], ['-m', vr.__name__])
        hours = [one['Hour'] for one in d['StartCalendarInterval']]
        self.assertEqual({(after-before) % 24 for before, after in zip(hours, hours[1:]+hours[:1])}, {6})
        self.assertIn('HERDR_SOCKET_PATH', d['EnvironmentVariables'])


if __name__ == '__main__':
    unittest.main()
