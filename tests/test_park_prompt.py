"""doc 注入固定任务一次；不再由服务伪装上级发信。"""
from pathlib import Path
from unittest.mock import patch
from tests.park_self_fixture import SelfFixture, ps, PARK_ID

MAIN_REPO = str(Path(__file__).resolve().parents[1]).split('/.claude/worktrees/')[0]


class PromptTest(SelfFixture):
    def test_prompt_contains_submit_and_runtime_reporting(self):
        import tower_plugins.parking.park_prompt as park_prompt
        self.meta['origin']['parent_runtime'] = 'claude'
        for runtime, method in (('claude', 'SendMessage'), ('codex', 'send_message'), ('pi', 'send_message')):
            self.meta['origin']['runtime'] = runtime
            ps.write(self.meta, '未提交')
            text = park_prompt.text(PARK_ID)
            for word in ('submit', '--body-file', str(self.body), 'sess-0', method, 'continue', 'unknown', 'SHA256'):
                self.assertIn(word, text)
            self.assertNotIn('亲自定稿', text)

    def test_reporting_uses_child_and_parent_runtime(self):
        import tower_plugins.parking.park_prompt as park_prompt
        for child in ('claude', 'codex', 'pi'):
            for parent in ('claude', 'codex', 'pi', ''):
                with self.subTest(child=child, parent=parent):
                    self.meta['origin'].update(runtime=child, parent_runtime=parent)
                    ps.write(self.meta, '未提交')
                    text = park_prompt.text(PARK_ID)
                    if child == parent == 'claude':
                        self.assertIn('ListAgents', text)
                        self.assertIn('按完整 SID sess-0 找到名字', text)
                        self.assertIn('原生 SendMessage', text)
                    else:
                        self.assertIn('tower MCP send_message', text)
                        self.assertIn('to=sess-0（完整 SID）', text)
                        self.assertNotIn('原生 SendMessage', text)
                    if child == 'claude':
                        self.assertIn(f'python3 {MAIN_REPO}/bin/msg.py send sess-0', text)
                        self.assertIn('--key', text)
                        self.assertIn('若没有 MCP', text)

    def test_inject_once_and_unknown_does_not_retry(self):
        import tower_plugins.parking.park_prompt as park_prompt
        with patch('tower_app.features.sessions.session_panes.prompt') as send:
            self.assertTrue(park_prompt.inject(PARK_ID)['deferred'])
            park_prompt.inject(PARK_ID)
            send.assert_called_once()
        self.assertEqual(ps.read_job(PARK_ID)['waiting_for'], 'child')
        ps.write_job(PARK_ID, {'stage': 'doc'})
        with patch('tower_app.features.sessions.session_panes.prompt', side_effect=RuntimeError('lost reply')) as send:
            with self.assertRaisesRegex(Exception, '不确定'):
                park_prompt.inject(PARK_ID)
            park_prompt.inject(PARK_ID)
            send.assert_called_once()

    def test_doc_wiring_never_calls_old_notify(self):
        import tower_plugins.parking.mirror_park_api as mirror_park_api
        with patch('tower_app.features.sessions.session_panes.prompt'), patch('tower_plugins.parking.park_service.notify_parent') as notify:
            got = mirror_park_api._steps({})['doc'](PARK_ID)
        self.assertTrue(got.get('deferred'))
        notify.assert_not_called()
