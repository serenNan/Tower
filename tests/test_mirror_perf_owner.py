"""父进程已退出的进程，能不能对回还开着的会话。"""
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))

from tower_plugins.machine import mirror_perf_owner as owner

CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
CODE = '/Applications/Visual Studio Code.app/Contents/MacOS/Code'


class AdoptTests(unittest.TestCase):
    def adopt(self, commands, panes, sessions=(20,), parents=None):
        """commands：{pid: 命令}；panes：{pid: 继承的窗格编号}。"""
        tree = {pid: ((parents or {}).get(pid, 1), 100 + pid) for pid in commands}

        def run(cmd, **kwargs):
            pids = [int(pid) for pid in cmd[-1].split(',')]
            if '-E' not in cmd:
                return mock.Mock(returncode=0, stdout='\n'.join(f'{pid} {commands[pid]}' for pid in pids), stderr='')
            self.asked = pids
            env = ' SECRET=abc PATH=/Library/Frameworks/Python.framework/bin:/x/ms-playwright/bin'
            lines = [f'{pid} {commands[pid]}{env}' + (f' HERDR_PANE_ID={panes[pid]}' if pid in panes else '') for pid in pids]
            return mock.Mock(returncode=0, stdout='\n'.join(lines), stderr='')

        with mock.patch.object(owner.subprocess, 'run', side_effect=run):
            return {pid: row for pid, row in owner.adopt(tree, commands, sessions).items() if row != tree[pid]}

    def test_orphan_of_a_live_session_is_hung_back_under_it(self):
        commands = {20: 'claude', 30: 'rg x', 31: 'rg y', 32: 'rg z'}
        self.assertEqual(self.adopt(commands, {20: 'w1:p1', 30: 'w1:p1', 31: 'w1:gone'}), {30: (20, 130)})

    def test_installed_apps_opened_from_a_session_stay_the_users(self):
        agent = CHROME + ' --user-data-dir=/tmp/x --remote-debugging-port=9222'
        commands = {20: 'claude', 30: CODE, 31: CHROME, 32: agent, 33: '/System/Library/a', 34: '/usr/libexec/b',
                    35: str(Path.home() / 'Applications/Demo.app/Contents/MacOS/Demo'), 36: str(Path.home() / 'Library/Input Methods/Ime.app/Contents/MacOS/Ime')}
        self.assertEqual(self.adopt(commands, dict.fromkeys(commands, 'w1:p1')), {32: (20, 132)})
        self.assertNotIn(33, self.asked)  # 系统自带的不必问

    def test_interpreters_inside_app_or_library_folders_are_not_user_software(self):
        tail = 'Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/Python'
        commands = {20: 'claude', 30: '/Library/Frameworks/Python.framework/Versions/3.12/Resources/Python.app/Contents/MacOS/Python -m pytest',
                    31: '/Applications/Xcode.app/Contents/Developer/Library/Frameworks/' + tail, 32: '/Library/Developer/CommandLineTools/Library/Frameworks/' + tail}
        self.assertEqual(sorted(self.adopt(commands, dict.fromkeys(commands, 'w1:p1'))), [30, 31, 32])

    def test_browser_is_judged_by_its_arguments_even_if_only_the_path_is_known(self):
        agent = CHROME + ' --user-data-dir=/tmp/x --remote-debugging-port=9222'
        full = {20: 'claude', 30: agent, 31: CHROME}

        def run(cmd, **kwargs):
            mark = ' HERDR_PANE_ID=w1:p1' if '-E' in cmd else ''
            return mock.Mock(returncode=0, stdout='\n'.join(f'{pid} {full[int(pid)]}{mark}' for pid in cmd[-1].split(',')), stderr='')

        with mock.patch.object(owner.subprocess, 'run', side_effect=run):
            got = owner.adopt({20: (5, 1), 30: (1, 1), 31: (1, 1)}, {20: 'claude', 30: CHROME, 31: CHROME}, [20])
        self.assertEqual((got[30][0], got[31][0]), (20, 1))

    def test_only_orphans_are_asked_and_nothing_runs_without_sessions(self):
        self.adopt({20: 'claude', 30: 'rg x', 31: 'zsh'}, {}, parents={31: 20})
        self.assertEqual(sorted(self.asked), [20, 30])
        with mock.patch.object(owner.subprocess, 'run') as run:
            self.assertEqual(owner.adopt({30: (1, 5)}, {30: 'rg x'}, []), {30: (1, 5)})
        run.assert_not_called()

    def test_failure_does_not_leak_the_environment(self):
        bad = mock.Mock(returncode=1, stdout='30 rg SECRET=abc', stderr='ps: boom')
        with mock.patch.object(owner.subprocess, 'run', return_value=bad), self.assertRaises(OSError) as caught:
            owner.adopt({20: (1, 5), 30: (1, 5)}, {20: 'claude', 30: 'rg'}, [20])
        self.assertNotIn('abc', str(caught.exception))

    def test_real_orphan_is_recognised(self):
        """真起一个父进程马上退出的进程，靠继承的编号认回来。"""
        env = {**os.environ, 'HERDR_PANE_ID': 'test:pane'}
        fake = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], env=env)
        out = subprocess.run([sys.executable, '-c', 'import subprocess, sys; print(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid)'],
                             env=env, capture_output=True, text=True, check=True).stdout
        orphan = int(out)
        self.addCleanup(fake.wait)
        self.addCleanup(fake.kill)
        self.addCleanup(os.kill, orphan, 9)
        time.sleep(0.2)
        got = owner.adopt({fake.pid: (os.getpid(), 1), orphan: (1, 2)}, {fake.pid: 'claude', orphan: 'python'}, [fake.pid])
        self.assertEqual(got[orphan], (fake.pid, 2))


if __name__ == '__main__':
    unittest.main()
