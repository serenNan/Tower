"""Codex 桌面与 CLI 合入同一会话集合，失败降级与 feed 刷新。"""
import json
import os
import sys
import tempfile
import unittest
import tower_app.features.web.chat.mirror_panel as _docs_panel
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.chat.mirror_sessions as ms
import tower_plugins.ai_codex.desktop as desktop
import tower_app.features.sessions.runtimes.mirror_codex as mirror_codex

SID = '01a17113-8da2-7ad3-861e-48583aac7e56'
CHILD = '01a1711f-eb9e-7db0-b5d6-4cbe6245721c'


class CodexSessionsTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(ms, "_SESSION_CACHE", None))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / '2026/10/25' / f'rollout-t-{SID}.jsonl'
        self.path.parent.mkdir(parents=True)
        self.path.write_text('')
        self.enterContext(mock.patch.dict(os.environ, {'TOWER_CODEX_SESSIONS': self.tmp.name,
                                                     'TOWER_CLAUDE_PROJECTS': self.tmp.name}))
        self.enterContext(mock.patch('tower_app.features.web.home.mirror_category.dix.by_pane', return_value={}))

    def item(self, sid=SID, **kw):
        return desktop.convert(dict(id=sid, path=str(self.path), name='独立 Codex',
                                    status={'type': 'idle'}, cwd=self.tmp.name, **kw))

    def herdr(self, *args):
        panes = [dict(pane_id='w1:p1', workspace_id='w1', tab_id='w1:t1', agent='claude',
                      agent_session={'value': 'claude-parent'}, label='Claude', cwd=self.tmp.name)]
        return json.dumps({'result': {'panes': panes, 'workspaces': [dict(workspace_id='w1', label='Tower')]}})

    def test_desktop_visible_even_without_herdr(self):
        with mock.patch.object(ms.pb, '_herdr', side_effect=OSError), \
                mock.patch.object(desktop, 'discover', return_value=[self.item()]):
            groups = ms.sessions()
        self.assertEqual(groups[0][1][0]['id'], 'codex:' + SID)

    def test_parent_thread_only_in_subagent_and_close_removes_it(self):
        with mock.patch.object(ms.pb, '_herdr', self.herdr), \
                mock.patch.object(desktop, 'discover', return_value=[self.item(), self.item(CHILD, parentThreadId=SID)]) as read:
            groups = ms.sessions()
            listed = [p for _, ps in groups for p in ps]
            self.assertEqual({p['id'] for p in listed}, {'w1:p1', 'codex:' + SID})
            parent = next(p for p in listed if p['sid'] == SID)
            self.assertEqual(parent['codex'][0]['sid'], CHILD)
            self.assertIn('Subagent', ms._subs(parent, str(self.path))['pill'])
            read.return_value = [self.item()]
            ms._SESSION_CACHE = None  # mock discovery changed: explicitly invalidate the 2s snapshot.
            listed = [p for _, ps in ms.sessions() for p in ps]
            self.assertFalse(next(p for p in listed if p['sid'] == SID).get('codex'))

    def test_desktop_send_dispatch_skips_terminal_calls(self):
        pane = self.item()
        import tower_plugins.ai_codex.input as codex_input
        with mock.patch.object(ms, 'sessions', return_value=[('Codex', [self.item()])]), \
                mock.patch.object(codex_input, 'send', return_value=(202, '已发送')) as desktop_send, \
                mock.patch.object(ms.mirror_send, 'send') as send:
            self.assertEqual(ms.send('codex:' + SID, '继续'), (202, '已发送'))
            desktop_send.assert_called_once_with(pane, '继续')
        send.assert_not_called()

    def test_independent_cli_send_targets_its_own_herdr_pane(self):
        """CLI Codex 也走终端发送：读自己那个 pane 的输入框、只往自己的 pane 发，不串到别的 Codex 或 Claude。"""
        fixture = (Path(__file__).parent / 'fixtures' / 'codex_pane_idle_empty.ansi').read_text()
        panes = [dict(id='w1:p1', sid='claude', agent='claude', name='Claude'),
                 dict(id='w1:p2', sid=SID, agent='codex', name='Codex'),
                 dict(id='w1:p3', sid=CHILD, agent='codex', name='另一个 Codex')]
        reads = []

        def herdr(*args):
            reads.append(args)
            return fixture

        with mock.patch.object(ms, 'sessions', return_value=[('Tower', panes)]), \
                mock.patch.object(ms.mirror_send.pb, '_herdr', side_effect=herdr), \
                mock.patch.object(ms.mirror_send.time, 'sleep'), \
                mock.patch.object(ms.mirror_send.subprocess, 'run', return_value=mock.Mock(returncode=0)) as run:
            self.assertEqual(ms.send('w1:p2', '继续')[0], 202)
        self.assertEqual(run.call_args.args[0], ['herdr', 'agent', 'prompt', 'w1:p2', '继续'])
        self.assertTrue(reads)
        self.assertEqual({a[2] for a in reads}, {'w1:p2'})  # 读屏只碰自己这个 pane

    def test_desktop_waiting_feed_never_reads_herdr_approval_screen(self):
        pane = self.item()
        pane['status'] = '等确认'
        with mock.patch.object(ms, 'sessions', return_value=[('Codex', [pane])]), \
                mock.patch.object(ms.appr, 'read_screen') as read, \
                mock.patch.object(_docs_panel, 'render', return_value=('', '', False, '')), \
                mock.patch.object(ms.mirror_list, 'side', return_value=''), \
                mock.patch.object(ms, '_enrich'), mock.patch.object(ms.mc, 'warm'):
            data = ms.feed(pane['id'])
        self.assertEqual(data['appr']['source'], 'codex')
        self.assertEqual(data['appr']['opts'], [])
        self.assertIn('原 Codex 客户端', data['appr']['msg'])
        read.assert_not_called()

    def test_transcript_known_path_only_within_session_root(self):
        pane = self.item()
        self.assertEqual(ms.transcript_path(pane), str(self.path.resolve()))
        pane['sid'] = CHILD
        pane['transcript'] = str(self.path)
        self.assertIsNone(ms.transcript_path(pane))

    def test_custom_codex_home_used_for_desktop_transcript(self):
        root = Path(self.tmp.name) / 'custom-home'
        path = root / 'sessions' / self.path.name
        path.parent.mkdir(parents=True)
        path.write_text('')
        pane = self.item()
        pane['transcript'] = str(path)
        with mock.patch.dict(os.environ, {'CODEX_HOME': str(root)}):
            os.environ.pop('TOWER_CODEX_SESSIONS', None)
            self.assertEqual(ms.transcript_path(pane), str(path.resolve()))

    def test_codex_conversation_ignores_system_and_duplicate_event_copies(self):
        records = [dict(type='session_meta', payload={'id': SID}),
                   dict(type='response_item', payload={'type': 'message', 'role': 'user',
                        'content': [{'type': 'input_text', 'text': '# AGENTS.md instructions\nprivate'}]}),
                   dict(type='response_item', payload={'type': 'message', 'role': 'user',
                        'content': [{'type': 'input_text', 'text': '看看 Tower'}]}),
                   dict(type='event_msg', payload={'type': 'user_message', 'message': '看看 Tower'}),
                   dict(type='response_item', payload={'type': 'message', 'role': 'assistant',
                        'phase': 'final', 'content': [{'type': 'output_text', 'text': '完成'}]}),
                   dict(type='event_msg', payload={'type': 'agent_message', 'message': '完成'})]
        self.path.write_text('\n'.join(json.dumps(o) for o in records))
        self.assertEqual([(m[0], m[2]) for m in ms.messages(str(self.path))], [('me', '看看 Tower'), ('ai', '完成')])


if __name__ == '__main__':
    unittest.main()
