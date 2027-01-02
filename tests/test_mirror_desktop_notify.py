import json
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_plugins.notify import mirror_desktop_notify as desktop


class DesktopNotify(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.object(Path, 'home', return_value=home))
        self.enterContext(mock.patch.object(desktop.docs, 'main_repo', return_value=home))
        self.log = home / '.local/desktop-notify.log'
        contents = home / 'Applications/Tower.app/Contents'
        binary = contents / 'MacOS/Tower'
        binary.parent.mkdir(parents=True)
        binary.touch(mode=0o755)
        self.plist = contents / 'Info.plist'
        self.info = {'CFBundleIdentifier': 'com.serennan.towermirror', 'TowerReminderNotifyVersion': 1}
        self.run = self.enterContext(mock.patch.object(subprocess, 'run'))

    def send(self):
        self.plist.write_bytes(plistlib.dumps(self.info))
        return desktop.send('w1:p1', 'private-title', 'private-body')

    def test_old_app_is_not_started(self):
        self.assertFalse(self.send())
        self.run.assert_not_called()

    def test_notify_schedules_without_waiting(self):
        with mock.patch.object(desktop.threading, 'Thread') as worker:
            desktop.notify('w1:p1', 'title', 'body')
            worker.return_value.start.assert_called_once_with()
            self.assertTrue(worker.call_args.kwargs['daemon'])
            self.assertIs(worker.call_args.kwargs['target'], desktop.send)
            self.run.assert_not_called()

    def test_receipt_and_privacy(self):
        self.info['TowerSessionNotifyVersion'] = 1
        for code, receipt, expected in [(0, '', False), (3, '', False), (0, 'tower-session-posted:w1:p1', True)]:
            self.run.return_value = subprocess.CompletedProcess([], code, receipt, '')
            self.assertEqual(self.send(), expected)
        args = self.run.call_args.args[0]
        self.assertEqual(args[1], '--session-notify')
        self.assertEqual(json.loads(args[2]), dict(pane='w1:p1', title='private-title', body='private-body'))
        for error in (OSError(), subprocess.TimeoutExpired('Tower', 10)):
            self.run.side_effect = error
            self.assertFalse(self.send())
        self.assertNotIn('private', self.log.read_text())
        self.assertIn('w1:p1', self.log.read_text())
