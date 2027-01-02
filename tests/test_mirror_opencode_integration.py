"""OpenCode 中央接线；herdr 与读取器 mock，不操作用户会话。"""
import json
import sys
import unittest
import tower_app.features.web.chat.mirror_panel as _docs_panel
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
import tower_app.features.web.chat.mirror_ctx as mirror_ctx
import tower_app.features.web.chat.mirror_sessions as ms
import tower_app.features.web.home.mirror_summary as mirror_summary
import tower_app.features.web.core.mirror_wait as mirror_wait
from tower_app.features.web.core.mirror_transcript import transcript_path


class OpenCodeIntegration(unittest.TestCase):
    pane = {'id': 'w1:p8', 'sid': 'ses_fixture', 'agent': 'opencode', 'status': '在跑'}

    def test_source_preserves_herdr_sid(self):
        self.assertEqual(transcript_path(self.pane), 'opencode:ses_fixture')
        self.assertIsNone(transcript_path(dict(self.pane, sid='')))

    def test_herdr_identity_is_kept_and_empty_sid_stays_pending(self):
        panes = [{'pane_id': p, 'workspace_id': 'w1', 'agent': 'opencode',
                  'agent_status': 'idle', 'agent_session': {'value': sid}}
                 for p, sid in [('w1:p8', 'ses_fixture'), ('w1:p9', None)]]
        def herdr(*args):
            return json.dumps({'result': {'panes': panes} if args[0] == 'pane' else
                              {'workspaces': [{'workspace_id': 'w1', 'label': 'Tower'}]}})
        with mock.patch.object(ms, '_SESSION_CACHE', None), mock.patch.object(ms.pb, '_herdr', side_effect=herdr), \
                mock.patch.object(ms.appr, 'waiting_ask') as approval:
            got = [p for _, ps in ms.sessions() for p in ps]
        approval.assert_not_called()
        self.assertEqual([(p['id'], p['sid'], p['agent']) for p in got],
                         [('w1:p8', 'ses_fixture', 'opencode'),
                          ('w1:p9', None, 'opencode')])  # 没 sid 的 pane 现在照常列出（页面按「会话 ID 未就绪」处理），不猜身份

    def test_messages_dispatch_before_file_cache(self):
        import tower_plugins.ai_opencode.tool as oc
        out = [('ai', '', '回答', '2026-10-26T12:00:00Z', [])]
        with mock.patch.object(oc, 'messages', return_value=out) as read, \
                mock.patch.object(ms.mc, 'get') as cache:
            self.assertIs(ms._messages('opencode:ses_fixture', 7), out)
        read.assert_called_once_with('opencode:ses_fixture', 7)
        cache.assert_not_called()

    def test_streaming_part_keeps_bubble_id_and_changes_version(self):
        pane = dict(self.pane, name='OpenCode')
        first = [('ai', '', '起', '2026-10-26T12:00:00Z', [], 'part_fixture')]
        second = [('ai', '', '起草完成', '2026-10-26T12:00:00Z', [], 'part_fixture')]
        a = ms.delta.messages(ms._bubbles(first, pane))
        b = ms.delta.messages(ms._bubbles(second, pane))
        self.assertEqual(a[0]['id'], b[0]['id'])
        self.assertNotEqual(a[0]['v'], b[0]['v'])
        self.assertIn('起草完成', b[0]['html'])

    def test_unsupported_image_does_not_unpack_part_identity(self):
        import tower_plugins.ai_opencode.tool as oc
        out = [('ai', '', 'text', '', [], 'part_fixture')]
        with mock.patch.object(oc, 'messages', return_value=out):
            self.assertEqual(ms.image(self.pane, 'a' * 12, 0)[0], 404)

    def test_context_dispatches_unknown_values(self):
        import tower_plugins.ai_opencode.tool as oc
        card = {'pct': None, 'used': None, 'win': None, 'balance': None}
        with mock.patch.object(oc, 'card', return_value=card) as read:
            self.assertIs(mirror_ctx.card(self.pane, 'opencode:ses_fixture', 42), card)
        read.assert_called_once_with(self.pane, 'opencode:ses_fixture', 42)

    def test_long_poll_uses_storage_stamp_not_jsonl(self):
        import tower_plugins.ai_opencode.tool as oc
        with mock.patch.object(oc, 'stamp', side_effect=['db-wal-a', 'db-wal-b']), \
                mock.patch.object(mirror_wait.sa, 'agent_dir') as subdir:
            a = mirror_wait.token(self.pane, 'status')
            b = mirror_wait.token(self.pane, 'status')
        self.assertNotEqual(a, b)
        subdir.assert_not_called()

    def test_summary_activity_and_subagents_skip_claude_readers(self):
        groups = [('Tower', [dict(self.pane)])]
        find, last = mock.Mock(), mock.Mock()
        mirror_summary.enrich(groups, find, last)
        find.assert_not_called()
        last.assert_not_called()
        self.assertEqual(groups[0][1][0]['sum'], '')
        with mock.patch.object(ms, '_tail_lines') as tail, \
                mock.patch.object(ms.mirror_subagents, 'list_agents') as subs:
            self.assertIsNone(ms._activity(self.pane, 'opencode:ses_fixture'))
            ms._subs(self.pane, 'opencode:ses_fixture')
        tail.assert_not_called()
        subs.assert_not_called()

    def test_feed_renders_opencode_snapshot_and_prompt_uses_herdr(self):
        import tower_plugins.ai_opencode.tool as oc
        import tower_app.features.web.chat.mirror_tools as mirror_tools
        pane = dict(self.pane, name='OpenCode', color='#1f9d55')
        groups = [('Tower', [pane])]
        out = mirror_tools.Ms([('ai', '', '完成样本', '2026-10-26T12:00:00Z', [])])
        card = {'pct': None, 'used': None, 'win': None, 'balance': None}
        with mock.patch.object(ms, 'sessions', return_value=groups), \
                mock.patch.object(ms.mc, 'warm'), \
                mock.patch.object(ms.mirror_wait, 'statuses', return_value='state'), \
                mock.patch.object(oc, 'stamp', return_value='db-wal'), \
                mock.patch.object(oc, 'messages', return_value=out), \
                mock.patch.object(oc, 'card', return_value=card), \
                mock.patch.object(ms, '_line', return_value=''), \
                mock.patch.object(_docs_panel, 'render', return_value=('', '', False, '')), \
                mock.patch.object(ms.mirror_send.subprocess, 'run', return_value=mock.Mock(returncode=0)) as herdr:
            data = ms.feed(pane['id'])
            self.assertIn('完成样本', data['msgs'][0]['html'])
            self.assertEqual(data['ring'], card)
            self.assertIsNone(data['appr'])
            code, _ = ms.send(pane['id'], '继续')
        self.assertEqual(code, 202)
        herdr.assert_called_once_with(['herdr', 'agent', 'prompt', pane['id'], '继续'],
                                      capture_output=True, text=True, timeout=15)
