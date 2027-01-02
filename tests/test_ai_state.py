"""自动识别 AI 工具：装没装、登没登、开着几条会话；一家查不出不连累别家，也不外传账号和令牌。"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tower_app.features.sessions import ai, ai_state
from tower_app.features.web.core import mirror_plugins as plugins, mirror_ui_ai_tools as ui

ALL = {'herdr', 'claude', 'codex', 'agy', 'opencode', 'pi'}


class State(unittest.TestCase):
    def setUp(self):
        self.here, self.agents, self.answers = set(ALL), [], {}
        self.asked = []
        self.enterContext(mock.patch.dict(ai_state._seen, clear=True))
        self.enterContext(mock.patch.object(plugins, '_trouble', {}))
        self.enterContext(mock.patch.object(plugins.fail_log, 'note'))
        self.enterContext(mock.patch.object(ai_state, 'program', lambda name: '/bin/' + name if name in self.here else None))
        self.enterContext(mock.patch.object(ai_state.herdr_cli, '_list', lambda *a: {} if self.agents is None else {'agents': self.agents}))
        self.enterContext(mock.patch.object(ai_state, 'run', self.run_))
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, HOME=self.home, CODEX_HOME=self.home + '/cx', PI_CODING_AGENT_DIR=self.home + '/pi', TOWER_OPENCODE_DATA=self.home + '/oc', TOWER_AGY_HOME=self.home + '/agy'))

    def run_(self, name, *args):
        self.asked.append(name)
        got = self.answers.get(name, (0, ''))
        if isinstance(got, Exception):
            raise got
        return got

    def rows(self):
        data = ai_state.state(True)
        return data['herdr'], {one['key']: one for one in data['tools']}

    def test_counts_and_logins(self):
        self.agents = [{'agent': 'claude'}, {'agent': 'claude'}, {'agent': 'pi'}, {'agent': None}]
        self.answers = {'claude': (0, '{"loggedIn": true, "email": "someone@example.com"}'), 'codex': (1, 'Not logged in'), 'security': (44, '')}
        for name in ('pi', 'oc'):
            Path(self.home, name).mkdir()
            Path(self.home, name, 'auth.json').write_text('{"x": {"key": "sk-secret"}}')
        herdr, rows = self.rows()
        self.assertEqual(herdr, 'on')
        self.assertEqual({key: one['count'] for key, one in rows.items()}, {'claude': 2, 'codex': 0, 'agy': 0, 'opencode': 0, 'pi': 1})
        with mock.patch('sys.platform', 'darwin'):
            herdr, rows = self.rows()
        self.assertEqual({key: one['login'] for key, one in rows.items()}, {'claude': True, 'codex': False, 'agy': False, 'opencode': True, 'pi': True})
        said = ui.listing()
        self.assertNotIn('example.com', said)
        self.assertNotIn('sk-secret', said)

    def test_unknown_is_not_called_signed_out(self):
        self.answers = {'claude': (0, 'garbage'), 'codex': (None, ''), 'security': (36, '')}
        self.assertEqual({one['login'] for one in self.rows()[1].values()}, {None})

    def test_codex_errors_and_own_api_are_not_signed_out(self):
        self.answers = {'codex': (127, 'env: node: No such file or directory')}
        self.assertIsNone(self.rows()[1]['codex']['login'])
        self.answers = {'codex': (1, 'Not logged in')}
        self.assertIs(self.rows()[1]['codex']['login'], False)
        Path(self.home, 'cx').mkdir()
        Path(self.home, 'cx/config.toml').write_text('model_provider = "mine"\n')
        self.assertIsNone(self.rows()[1]['codex']['login'])

    def test_check_again_forgets_old_errors(self):
        plugins._trouble['ai_pi'] = '旧错'
        self.assertEqual(self.rows()[1]['pi']['trouble'], '')

    def test_broken_builtin_points_to_ai_tools(self):
        with mock.patch.object(ai, '_broken', {'tower_plugins.ai_codex.tool': ImportError('坏了')}):
            for said in (ai.no_stop('codex'), ai.no_sid('codex')):
                self.assertIn('设置 → AI 工具', said)
                self.assertNotIn('插件', said)
            with self.assertRaisesRegex(RuntimeError, '设置 → AI 工具'):
                ai.need('codex', 'start_args')

    def test_missing_tools_are_not_asked_and_go_last(self):
        self.here = {'herdr', 'codex'}
        rows = self.rows()[1]
        self.assertEqual(self.asked, ['codex'])
        self.assertEqual(list(rows)[0], 'codex')
        self.assertFalse(rows['claude']['installed'])

    def test_one_failure_stays_its_own(self):
        self.answers = {'codex': RuntimeError('炸了')}
        rows = self.rows()[1]
        self.assertIn('炸了', rows['codex']['trouble'])
        self.assertEqual(rows['claude']['trouble'], '')

    def test_herdr_off_or_missing(self):
        self.agents = None
        self.assertEqual(self.rows()[0], 'off')
        self.here = {'claude'}
        self.assertEqual(self.rows()[0], 'missing')

    def test_reopening_soon_does_not_ask_again(self):
        ai_state.state()
        asked = len(self.asked)
        ai_state.state()
        self.assertEqual(len(self.asked), asked)
        ai_state.state(True)
        self.assertGreater(len(self.asked), asked)

    def test_new_session_lists_only_what_is_installed(self):
        import tower_app.features.sessions.launch.mirror_new_session as new
        self.here = {'herdr', 'pi'}
        with mock.patch.object(new, '_inventory', return_value=([], [])):
            self.assertEqual([one['key'] for one in json.loads(new.options()[1])['tools']], ['pi'])

    def test_plugin_without_program_is_not_hidden(self):
        with mock.patch.object(ai, 'fact', return_value=None):
            self.assertTrue(ai_state.installed('hello'))


class Program(unittest.TestCase):
    def test_finds_it_when_the_service_path_is_short(self):
        with tempfile.TemporaryDirectory() as home:
            one = Path(home, '.local/bin/some-ai')
            one.parent.mkdir(parents=True)
            one.write_text('#!/bin/sh\n')
            one.chmod(0o755)
            with mock.patch.dict(os.environ, HOME=home, PATH='/usr/bin'), mock.patch.object(ai_state, '_shell_path', return_value=''):
                self.assertEqual(ai_state.program('some-ai'), str(one))
                self.assertIsNone(ai_state.program('not-there-ai'))

    def test_asks_the_terminal_when_it_is_somewhere_else(self):
        with tempfile.TemporaryDirectory() as home:
            odd = Path(home, 'odd')
            odd.mkdir()
            (odd / 'some-ai').write_text('#!/bin/sh\nhelper-ai\n')
            (odd / 'helper-ai').write_text('#!/bin/sh\necho hi\n')
            shell = Path(home, 'sh')
            shell.write_text(f'#!/bin/sh\necho welcome\nPATH={odd}:/usr/bin:/bin\neval "$2"\n')
            for one in (odd / 'some-ai', odd / 'helper-ai', shell):
                one.chmod(0o755)
            with mock.patch.dict(os.environ, HOME=home, PATH='/usr/bin:/bin', SHELL=str(shell)), mock.patch.dict(ai_state._shell, clear=True):
                self.assertEqual(ai_state.program('some-ai'), str(odd / 'some-ai'))
                self.assertEqual(ai_state.run('some-ai'), (0, 'hi\n'))

    def test_slow_terminal_is_cut_off_with_everything_it_started(self):
        with tempfile.TemporaryDirectory() as home:
            shell = Path(home, 'sh')
            shell.write_text(f'#!/bin/sh\nsleep 60 &\necho $! > {home}/child\neval "$2"\nwait\n')
            shell.chmod(0o755)
            wait = ai_state.subprocess.Popen.wait
            with mock.patch.dict(os.environ, SHELL=str(shell), PATH='/usr/bin:/bin'), mock.patch.object(ai_state.fail_log, 'note'), \
                    mock.patch.object(ai_state.subprocess.Popen, 'wait', lambda self, timeout=None: wait(self, timeout and 1)):
                self.assertEqual(ai_state._ask_shell(), '/usr/bin:/bin')
            child = int(Path(home, 'child').read_text())
            for _ in range(40):
                try:
                    os.kill(child, 0)
                except ProcessLookupError:
                    break
                time.sleep(.05)
            else:
                self.fail('留下了没人管的进程')


if __name__ == '__main__':
    unittest.main()
