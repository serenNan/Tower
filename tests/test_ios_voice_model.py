import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_plugins.ios_build import ios_voice_model as model


class SendModel(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for kind in ('qwen', 'xasr'):
            (Path(folder.name)/kind).mkdir()
        self.calls, self.files, self.broken = [], '', None
        for one in (patch.dict('os.environ', TOWER_PHONE_MODELS=folder.name), patch.object(model.subprocess, 'run', self.run_)):
            one.start()
            self.addCleanup(one.stop)

    def run_(self, cmd, **how):
        self.calls.append(cmd)
        if self.broken and self.broken in ' '.join(cmd):
            return subprocess.CompletedProcess(cmd, 1, '', '断开了')
        return subprocess.CompletedProcess(cmd, 0, self.files, '')

    def sent(self):
        return [cmd[cmd.index('--destination')+1] for cmd in self.calls if 'copy' in cmd]

    def test_each_phone_gets_what_it_can_run(self):
        for product, kind in (('iPhone18,3', 'qwen'), ('iPhone13,3', 'xasr'), ('iPhone17,1', 'xasr')):
            self.calls.clear()
            self.assertEqual(model.send('u', product), (True, '听写模型送好了'))
            self.assertEqual(self.sent(), [f'{model.WHERE}/{kind}', f'{model.WHERE}/{kind}/ready'])      # 写完了才放标记
        self.calls.clear()
        self.assertTrue(model.send('u', 'iPad14,1')[0])
        self.assertEqual(self.calls, [])

    def test_already_there(self):
        self.files = f'{model.WHERE}/qwen/ready   1 bytes'
        self.assertEqual(model.send('u', 'iPhone18,3')[1], '听写模型已经在手机里')
        self.assertEqual(self.sent(), [])

    def test_half_way_leaves_no_mark(self):
        self.broken = '--source'
        ok, why = model.send('u', 'iPhone18,3')
        self.assertFalse(ok)
        self.assertIn('断开了', why)
        self.assertEqual(len(self.sent()), 1)

    def test_nothing_to_send(self):
        with patch.dict('os.environ', TOWER_PHONE_MODELS='/没有'):
            self.assertFalse(model.send('u', 'iPhone18,3')[0])


if __name__ == '__main__':
    unittest.main()
