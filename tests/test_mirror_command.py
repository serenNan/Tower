"""指挥页：能打开、在导航里、不自动重载、会话名单读不到照实说、页面脚本没写坏。"""
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mirror_server import Base
import tower_app.features.web.chat.mirror_sessions as sessions
import tower_app.features.web.chat.mirror_send_receipts as receipts
from tower_app.features.web.core import mirror_ui_dock, mirror_ui_navprefs
from tower_plugins.command.actions import JS


class CommandPage(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_COMMAND_DIR": str(self.tmp / "command")}))

    def test_navigation(self):
        code, body, _ = self.req('GET', '/command')
        self.assertEqual(200, code)
        self.assertIn('href="/command" aria-current=page', body)
        self.assertIn('command', mirror_ui_dock.KEYS)
        self.assertIn('/command', mirror_ui_navprefs.PATHS)

    def test_rows_hide_the_session_id(self):
        pane = dict(id='w1:p1', sid='private-session', agent='codex', hub='work', name='测试', status='在跑')
        groups = [('work', [pane, dict(pane, id='w1:p2', hub='personal', readonly=True), dict(pane, id='w1:p3', hub='aside', sid='')])]
        with mock.patch.object(sessions, 'sessions', return_value=groups), mock.patch.object(sessions, '_enrich'):
            code, body, _ = self.req('GET', '/command/m')
        self.assertEqual(code, 200)
        self.assertNotIn('private-session', body)
        rows = json.loads(body)['rows']
        self.assertEqual([(r['send'], r['hub']) for r in rows], [(True, 'work'), (False, 'personal'), (False, '')])
        self.assertEqual(rows[0]['key'], receipts.identity(pane))

    def test_unavailable_still_shows_the_chat(self):
        with mock.patch.object(sessions, 'sessions', return_value=None):
            code, body, _ = self.req('GET', '/command/m')
        self.assertEqual((code, json.loads(body)['online']), (200, False))

    def test_writes_need_the_token(self):
        for act in ('say', 'show', 'plan', 'queue', 'answer', 'clear'):
            self.assertEqual(self.req('POST', '/command/' + act)[0], 403, act)

    def test_script_parses(self):
        """选项的拆法是从会话页脚本里截来的，截错了整页都不动。"""
        for name in ('awOpts', 'awLabel', 'awStem', 'awBare', 'awStrip', 'awUnmark', 'awRecIndex'):
            self.assertIn('function ' + name + '(', JS)
        done = subprocess.run(['node', '--check', '-'], input='(()=>{' + JS + '})()', text=True, capture_output=True, timeout=10)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_command_does_not_autoreload(self):
        from tower_app.features.web.core import mirror_ui_hold as hold, mirror_ui_reload as reload_ui
        self.assertNotIn('/command', hold.PATHS)
        doc = '<html><head></head><body></body></html>'
        self.assertEqual(reload_ui.inject(doc, '/command'), doc)
