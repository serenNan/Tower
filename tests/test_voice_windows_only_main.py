"""worktree 里的副本不许去连正式那台 Windows：多起一份念字、听写会占满显存，用户说话十来秒没人应。"""
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_app import local_config
from tower_plugins.voice import talk as voice
from tower_plugins.voice.talk import voice_hear, voice_windows


class OnlyMain(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        for key in ('TOWER_VOICE_WINDOWS', 'TOWER_VOICE_HEAR_WINDOWS'):
            os.environ.pop(key, None)
        self.enterContext(patch.object(local_config, 'get', return_value='pc run.exe serve.py'))

    def test_a_copy_never_starts_another(self):
        with patch.object(voice, 'ROOT', Path('/x/Tower/.claude/worktrees/B-one')), patch.object(voice_windows, '_start') as start, patch.object(voice_hear, '_start') as line:
            self.assertFalse(voice_windows.warm('shanxin'))
            self.assertFalse(voice_hear.warm())
            start.assert_not_called()
            line.assert_not_called()

    def test_the_real_one_does(self):
        with patch.object(voice, 'ROOT', Path('/x/Tower')), patch.object(voice_windows, '_ask', return_value=None), patch.object(voice_windows, '_start') as start:
            voice_windows.warm('shanxin')
            start.assert_called_once_with('shanxin')


if __name__ == '__main__':
    unittest.main()
