"""未就绪 pane 的真实发现/页与软切契约；边界依赖隔离，不读取其它真实对话。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.chat.mirror_sessions as sessions
import tower_app.features.web.core.mirror_transcript as transcript
import tower_app.features.web.chat.mirror_chat_view as mirror_chat_view
from tests.test_agent_pane_parents import pane
from tests.test_mirror_pane_parent import shown


class PendingSessionTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.dict(os.environ, TOWER_AGENT_MESSAGES_DB=str(Path(tmp)/'absent.sqlite3')))
        self.enterContext(mock.patch('tower_plugins.ai_codex.desktop.merge'))
        self.enterContext(mock.patch.object(sessions.mirror_category, 'annotate'))
        self.enterContext(mock.patch.object(sessions.mirror_codex, 'attach', return_value=set()))

    def test_discovery_includes_pending_supported_runtime_only(self):
        raw = [dict(pane_id=k, agent=k, agent_session=None, terminal_id='term-'+k,
                    workspace_id='w', tab_id='t', agent_status='working')
               for k in ('claude', 'codex', 'opencode', 'shell')]
        def herdr(*args):
            return json.dumps({'result': {'panes': raw}} if args[0]=='pane' else
                              {'result': {'workspaces': [{'workspace_id':'w','label':'fixture'}]}})
        with mock.patch.object(sessions.pb, '_herdr', side_effect=herdr):
            groups = sessions._sessions()
        rows = groups[0][1]
        self.assertEqual({p['id'] for p in rows}, {'claude','codex','opencode'})
        self.assertTrue(all(p['identity_pending'] and not p['sid'] for p in rows))
        self.assertTrue(all(p['terminal_id'] and p['tab_id'] for p in rows))

    def test_no_sid_never_tries_runtime_source_or_transcript_lookup(self):
        for runtime in ('claude','codex','opencode'):
            with self.subTest(runtime=runtime), mock.patch.object(transcript, '_find') as find, \
                    mock.patch('tower_plugins.ai_codex.history.source') as canonical, \
                    mock.patch('tower_plugins.ai_opencode.records.source') as opencode:
                self.assertIsNone(transcript.transcript_path(dict(sid=None,agent=runtime)))
                find.assert_not_called(); canonical.assert_not_called(); opencode.assert_not_called()

    def test_soft_feed_and_direct_page_render_pending_without_messages(self):
        p = shown(pane('c')); p['identity_pending'] = True
        with mock.patch.object(sessions, 'sessions', return_value=[('TEMP fixture',[p])]), \
                mock.patch.object(sessions, '_enrich'), \
                mock.patch.object(sessions.mc, 'warm'), \
                mock.patch.object(sessions, '_msgs', side_effect=AssertionError('不应读transcript')), \
                mock.patch.object(sessions.mirror_wait,'statuses',return_value='snapshot'), \
                mock.patch.object(sessions.mirror_wait,'token',return_value='token'):
            data = sessions.feed('c', part='test-token')
            self.assertIn('会话 ID 未就绪', data['main'])
            self.assertTrue(data['identity_pending'])
            self.assertFalse(data['can_send'])
            self.assertNotIn('<form', data['main'])
            self.assertIn('会话 ID 未就绪', sessions._chat(p,'test-token'))

    def test_pending_send_is_rejected_before_transport(self):
        p = shown(pane('c'))
        with mock.patch.object(sessions, 'sessions', return_value=[('TEMP fixture',[p])]), \
                mock.patch.object(sessions.mirror_send,'send',return_value=(202,'sent')) as send:
            code, reason = sessions.send('c','test')
        self.assertEqual(code,409);self.assertIn('会话 ID 未就绪',reason)
        send.assert_not_called()

    def test_pending_diff_prefetch_returns_explicit_state_without_read(self):
        import tower_app.features.web.chat.mirror_tools_api as mirror_tools_api
        p = shown(pane('c'))
        with mock.patch.object(sessions, '_messages', wraps=sessions._messages) as read:
            code, body, _ = mirror_tools_api.get(p,'diff',None)
        self.assertEqual(code,409)
        self.assertIn('会话 ID 未就绪',body)
        read.assert_not_called()


class PendingPrefetchTest(unittest.TestCase):
    def test_soft_switch_skips_diff_prefetch_only_for_pending_link(self):
        import subprocess
        import tower_app.features.web.chat.mirror_ui_ctl as mirror_ui_ctl
        source = 'var NAV=0;function go'+mirror_ui_ctl.CTL_JS.split('var NAV=0;function go',1)[1].split('function head',1)[0]
        shim = '''var sl=null,FPRE=null,DPRE=null;function cancelWarm(){};function $(id){return null};
var location={href:'http://fixture/s/p'};var urls=[];
function fetch(u){urls.push(u);return new Promise(function(){})};'''
        for pending in ('1','0'):
            body = "go('/s/w9%3Ap2',false,{dataset:{identityPending:'"+pending+"'}});process.stdout.write(JSON.stringify(urls));"
            r = subprocess.run(['node','-e',shim+source+body],capture_output=True,text=True,timeout=5)
            self.assertEqual(r.returncode,0,r.stderr)
            urls=json.loads(r.stdout)
            self.assertEqual(any(u.endswith('/diff') for u in urls),pending=='0')
