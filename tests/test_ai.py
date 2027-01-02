"""AI 接入口：问对应的插件，没装、关了、没这项能力都按不支持处理。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))

from tests import feature_file
from tower_app.features.sessions import ai
from tower_app.features.web.core import mirror_plugins as plugins


class FeatureFile(feature_file.FeatureFile):
    """自带的几家关不掉；这里拿它们当别人装的接入插件，测关掉以后核心怎么退让。"""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(plugins.Plugin, 'builtin', False))


BASE = {'id': 'ai_hello', 'name': '某工具', 'api': 1}


class Declare(unittest.TestCase):
    def test_wrong_words_are_refused(self):
        good = {'key': 'hello', 'module': 'tool', 'scheme': 'hello:'}
        self.assertEqual(plugins.parse('ai_hello', {**BASE, 'ai': good}).ai, {**good, 'plain_send': True})
        self.assertEqual(plugins.parse('ai_hello', {**BASE, 'ai': {**good, 'plain_send': False}}).ai['plain_send'], False)
        for bad in ({'key': 'He llo'}, {'module': '../x'}, {'module': 'a.b'}, {'scheme': '/tmp'}, {'scheme': 'claude:'}, {'plain_send': 'no'}, {'more': 1}):
            with self.assertRaises(plugins.Bad, msg=bad):
                plugins.parse('ai_hello', {**BASE, 'ai': {**good, **bad}})

    def test_two_plugins_cannot_take_one_tool(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ('ai_a', 'ai_b', 'ai_c'):
                (Path(tmp) / name).mkdir()
                (Path(tmp) / name / '__init__.py').touch()
                if name != 'ai_c':
                    (Path(tmp) / name / 'tool.py').touch()
                (Path(tmp) / name / 'plugin.json').write_text(json.dumps({**BASE, 'id': name, 'ai': {'key': 'hello', 'module': 'tool'}}))
            good, bad = plugins.scan((Path(tmp),))
        self.assertEqual(([one.id for one in good], list(bad)), (['ai_a'], ['ai_b', 'ai_c']))


class Ask(FeatureFile):
    PANE = {'id': 'w1:p1', 'agent': 'opencode', 'sid': 'ses_x'}

    def test_on(self):
        self.assertTrue(ai.can(self.PANE, 'messages'))
        self.assertTrue(ai.apart(self.PANE))
        self.assertEqual(ai.owner('opencode:ses_x'), 'opencode')
        self.assertEqual(ai.call(self.PANE, 'source', self.PANE), 'opencode:ses_x')

    def test_off_or_unknown_means_unsupported(self):
        self.set('{"ai_opencode": false}')
        for pane in (self.PANE, {'agent': 'nobody'}, {}, None):
            self.assertFalse(ai.can(pane, 'messages'))
            self.assertFalse(ai.apart(pane))
            self.assertIsNone(ai.fact(pane, 'NO_STOP'))
            self.assertEqual(ai.call(pane, 'messages', 'x', 1, default='无'), '无')

    def test_missing_ability(self):
        self.assertFalse(ai.can(self.PANE, 'no_such_thing'))
        self.assertIsNone(ai.owner('/a/b.jsonl'))
        self.assertIsNone(ai.owner(None))

    def test_error_is_noted_and_raised(self):
        with mock.patch('tower_plugins.ai_opencode.tool.messages', side_effect=RuntimeError('坏了')), \
                mock.patch.object(plugins, '_trouble', {}) as trouble, mock.patch.object(plugins.fail_log, 'note'):
            with self.assertRaises(RuntimeError):
                ai.call(self.PANE, 'messages', 'opencode:ses_x', 1)
            self.assertIn('ai_opencode', trouble)


class OffPages(FeatureFile):
    """接入插件关着时，那一家的会话仍列得出、看得了终端、发得了文字，其余写不支持。"""

    def test_core_still_answers(self):
        self.set('{"ai_opencode": false}')
        import tower_app.features.web.chat.mirror_sessions as ms
        import tower_app.features.sessions.launch.mirror_new_session as new
        from tower_app.features.web.core.mirror_transcript import transcript_path
        pane = {'id': 'w1:p1', 'agent': 'opencode', 'sid': 'ses_x', 'status': '空闲', 'name': 'x'}
        self.assertIsNone(transcript_path(pane))
        self.assertIsNone(ms._messages('opencode:ses_x', 5))
        self.assertNotIn('opencode', [one['key'] for one in new.tools()])

    def test_never_presses_other_tools_keys(self):
        import tower_app.features.web.chat.mirror_act as act
        import tower_app.features.web.chat.mirror_askq_send as send
        import tower_app.features.web.chat.mirror_input_api as inputs
        import tower_app.features.web.core.mirror_approve as approve
        screen = '选哪个？\n❯ 1. 甲\n  2. 乙\n\nEnter to select · Esc to cancel'
        busy = {'id': 'w1:p1', 'agent': 'opencode', 'sid': 'ses_x', 'status': '在跑'}
        asks = dict(busy, status=approve.BLOCKED)

        def all_refused():
            with mock.patch('subprocess.run', side_effect=AssertionError('不该碰终端')), \
                    mock.patch.object(approve, 'read_screen', return_value=screen):
                self.assertEqual(act.stop(busy)[0], 403)
                self.assertEqual(approve.choose(asks, 1)[0], 403)
                self.assertEqual(send.submit(asks, {'answers': [[1]]})[0], 403)
                self.assertEqual(approve.card(asks)['opts'], [])
                self.assertEqual(json.loads(inputs.get(busy, 'slash')[1]), {'items': [], 'danger': []})

        self.set('{"ai_opencode": false}')
        all_refused()
        self.set('{}')
        with mock.patch.object(ai, 'importlib', mock.Mock(import_module=mock.Mock(side_effect=ImportError('坏了')))), \
                mock.patch.object(ai, '_broken', {}), mock.patch.object(plugins, '_trouble', {}) as trouble, \
                mock.patch.object(plugins.fail_log, 'note'):
            all_refused()
            import tower_app.features.sessions.launch.mirror_new_session as new
            self.assertEqual([one['key'] for one in new.tools()], [])
            self.assertIn('ai_opencode', trouble)
            trouble.clear()  # 关掉再打开
            new.tools()
            self.assertIn('坏了', trouble['ai_opencode'])

    def test_pi_works_like_claude_until_switched_off(self):
        """Pi 的确认框跟 Claude 一样，开着用现成读法；关了就一样都不能碰，也找不到记录。"""
        import tower_app.features.sessions.launch.mirror_new_session as new
        import tower_app.features.web.core.mirror_locate as locate
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, TOWER_PI_SESSIONS=home):
            Path(home, 'proj').mkdir()
            record = Path(home, 'proj', '2026-01-01_abc-1.jsonl')
            record.write_text('')
            pi = {'id': 'w1:p1', 'agent': 'pi', 'sid': 'abc-1'}
            self.assertEqual(locate.find(pi), str(record))
            self.assertFalse(ai.foreign('pi'))
            self.assertIn('pi', [one['key'] for one in new.tools()])
            self.set('{"ai_pi": false}')
            self.assertIsNone(locate.find(pi))
            self.assertTrue(ai.foreign('pi'))
            self.assertTrue(ai.no_stop('pi'))
            self.assertIsNone(ai.fact('pi', 'input_text'))
            self.assertNotIn('pi', [one['key'] for one in new.tools()])


class AgyOff(FeatureFile):
    """Antigravity 的每一种能力都来自插件：关了就都没有，也不拿别家的做法去套。"""
    PANE = {'id': 'w1:p1', 'agent': 'agy', 'sid': '11111111-2222-3333-4444-555555555555', 'status': '空闲'}
    PATH = '/x/brain/11111111-2222-3333-4444-555555555555/.system_generated/logs/transcript_full.jsonl'

    def answers(self):
        import tower_app.features.web.chat.mirror_send_receipts as receipts
        import tower_app.features.web.chat.mirror_subagents as subagents
        import tower_app.features.sessions.launch.mirror_new_session as new
        import tower_app.features.web.chat.mirror_model_catalog as catalog
        import tower_app.features.web.chat.mirror_model_switch as switch
        return {'新建': 'agy' in [one['key'] for one in new.tools()], '切模型': 'agy' in switch.runtimes(),
                '模型清单': 'agy' in catalog._sources(), '回执': receipts._tracked(self.PANE),
                '子代理': subagents._own(self.PATH) is not None, '认记录': ai.of_file(self.PATH) == 'agy', '能管': not ai.lost(self.PANE)}

    def test_everything_comes_and_goes_with_the_plugin(self):
        self.assertEqual(set(self.answers().values()), {True}, self.answers())
        self.set('{"ai_agy": false}')
        self.assertEqual(set(self.answers().values()), {False}, self.answers())

    def test_no_keys_are_pressed_when_off(self):
        import tower_app.features.web.chat.mirror_key as key
        import tower_app.features.web.chat.mirror_model_switch as switch
        self.set('{"ai_agy": false}')
        with mock.patch.object(key.subprocess, 'run') as run:
            self.assertEqual(key.send(self.PANE, ['esc'])[0], 403)
            self.assertEqual(switch.switch(self.PANE, {'effort': 'high'})[0], 403)
        run.assert_not_called()

    def test_starting_without_the_plugin_says_why(self):
        from tower_plugins.hub.dispatch import open_line_herdr
        from tower_plugins.parking import park_resume
        self.set('{"ai_agy": false}')
        with self.assertRaisesRegex(RuntimeError, '接入插件'):
            open_line_herdr.agent_args('agy', 'm', 'high')
        with self.assertRaisesRegex(RuntimeError, '接入插件'):
            park_resume.agent_args({'runtime': 'agy', 'session': self.PANE['sid']})

    def test_resumed_session_box_is_read_its_own_way(self):
        """停放恢复时发的交接提示卡在 agy 输入框里：要认得出，才会补按回车。"""
        from tower_app.features.sessions import session_panes as panes
        line = '─' * 64
        screen = f'{line}\n> 交接提示\n{line}\n? for shortcuts   auto · Gemini 4 Neon · medium'
        with mock.patch.object(panes, 'herdr_result') as sent, mock.patch.object(panes, '_started', return_value=False), \
                mock.patch.object(panes.session_live, 'pane_agent', return_value={'runtime': 'agy'}), mock.patch.object(panes.time, 'sleep'), \
                mock.patch.object(panes, '_box', side_effect=lambda pane, parser: parser(screen)):
            with self.assertRaises(panes.Refused):
                panes.prompt('w1:p1', '交接提示')
        self.assertIn(('agent', 'send-keys', 'w1:p1', 'Enter'), [one.args for one in sent.call_args_list])

    def test_no_session_number_says_why(self):
        from tower_app.features.web.home import mirror_session_discovery as found
        self.assertEqual(ai.no_sid('agy'), '会话 ID 未就绪')
        self.set('{"ai_agy": false}')
        self.assertIsNone(found.session_id({'agent': 'agy', 'pane_id': 'w1:p1'}))
        self.assertIn('接入插件', ai.no_sid('agy'))

    def test_voice_follows_the_running_session_not_the_ledger(self):
        """台账登记的是旧会话、窗格里 /clear 换了新会话：语音要认新的。"""
        from tower_plugins.voice import talk as voice
        from tower_plugins.ai_agy import records
        old, new = self.PANE['sid'], '99999999-2222-3333-4444-555555555555'
        with mock.patch.object(records, 'ledger_sid', return_value=old), mock.patch.object(records, '_pane_map', return_value={'w1:p1': new}):
            self.assertEqual(voice.sid({'agent': 'agy', 'pane_id': 'w1:p1'}), new)

    def test_spawned_pane_is_closed_when_it_cannot_start(self):
        from tower_app.features.coordination import spawn_child
        self.set('{"ai_agy": false}')
        ran = []

        def runner(cmd, **_):
            ran.append(cmd[:3])
            return 0, json.dumps({'result': {'pane': {'pane_id': 'w1:p2'}}}), ''
        with mock.patch.object(spawn_child, 'resolve_parent', return_value='w1:p1'), mock.patch.object(spawn_child, '_log'), \
                mock.patch.object(spawn_child, 'load_role', return_value={'kind': 'agy', 'model': 'm', 'effort': ''}):
            with self.assertRaisesRegex(spawn_child.SpawnChildError, '接入插件'):
                spawn_child.spawn(hub='personal', role='worker', name='x', cwd='/tmp', runner=runner)
        self.assertEqual(ran, [['herdr', 'pane', 'split'], ['herdr', 'pane', 'close']])

    def test_role_list_still_prints(self):
        import dispatch_roles
        role = {'kind': 'agy', 'model': 'm', 'effort': 'high'}
        roles = {'lead': role, 'worker': {'kind': 'codex', 'model': '', 'effort': ''}}
        self.assertNotIn('⚠', dispatch_roles.describe(roles))
        self.set('{"ai_agy": false}')
        said = dispatch_roles.describe(roles).split('\n')
        self.assertIn('接入插件', said[0])
        self.assertNotIn('⚠', said[1])

    @unittest.skipUnless(os.path.exists('/usr/bin/python3'), '没有系统自带的 Python')
    def test_hooks_run_on_the_old_system_python(self):
        root = Path(__file__).resolve().parents[1]
        code = ("import sys; sys.path[:0] = ['.', 'skills/central-hub/scripts']\n"
                "from tower_app.features.sessions import ai\n"
                "print(all(ai.can('agy', one) for one in ('session_start', 'board', 'sid', 'model_args')))")
        got = subprocess.run(['/usr/bin/python3', '-c', code], cwd=root, capture_output=True, text=True, timeout=60)
        self.assertEqual(got.stdout.strip(), 'True', got.stderr[-500:])

    def test_claude_records_belong_to_no_plugin(self):
        self.assertIsNone(ai.of_file('/x/projects/a/b.jsonl'))
        self.assertIsNone(ai.of_file(None))


class CodexOff(FeatureFile):
    """Codex 的每一种能力都来自插件：关了就都没有，网页不能发文字也不按键，钩子安静退出。"""
    PANE = {'id': 'w1:p1', 'agent': 'codex', 'sid': '11111111-2222-3333-4444-555555555555', 'status': '空闲'}

    def answers(self):
        import tower_app.features.sessions.launch.mirror_new_session as new
        import tower_app.features.sessions.runtimes.mirror_rewind_adapters as rewind
        import tower_app.features.web.chat.mirror_model_catalog as catalog
        import tower_app.features.web.chat.mirror_model_switch as switch
        import tower_app.features.web.chat.mirror_status_line as sline
        return {'新建': 'codex' in [one['key'] for one in new.tools()], '切模型': 'codex' in switch.runtimes(),
                '模型清单': 'codex' in catalog._sources(), '底栏': sline._parser('codex') is not None,
                '回退': rewind.caps('codex')['history'], '虚拟源': ai.owner('codex-canonical:abc') == 'codex',
                '能管': not ai.lost(self.PANE)}

    def test_everything_comes_and_goes_with_the_plugin(self):
        self.assertEqual(set(self.answers().values()), {True}, self.answers())
        self.set('{"ai_codex": false}')
        self.assertEqual(set(self.answers().values()), {False}, self.answers())

    def test_no_keys_or_text_when_off(self):
        import tower_app.features.web.chat.mirror_act as act
        import tower_app.features.web.chat.mirror_key as key
        import tower_app.features.web.chat.mirror_model_switch as switch
        import tower_app.features.web.chat.mirror_send as send
        import tower_app.features.web.chat.mirror_undo as undo
        self.set('{"ai_codex": false}')
        busy = dict(self.PANE, status='在跑')
        with mock.patch('subprocess.run') as run:
            for code, msg in (
                key.send(self.PANE, ['esc']),
                switch.switch(self.PANE, {'effort': 'high'}),
                act.stop(busy),
                send.send(self.PANE, 'hello'),
                undo.undo(busy, 'hello'),
            ):
                self.assertEqual(code, 403, msg)
                self.assertIn('没打开 Codex 的接入插件', msg)
        run.assert_not_called()

    def test_starting_without_the_plugin_says_why(self):
        from tower_plugins.hub.dispatch import open_line_herdr
        from tower_plugins.parking import park_resume
        self.set('{"ai_codex": false}')
        with self.assertRaisesRegex(RuntimeError, '没打开 Codex 的接入插件'):
            open_line_herdr.agent_args('codex', 'gpt-6.1-sol', 'medium')
        with self.assertRaisesRegex(RuntimeError, '没打开 Codex 的接入插件'):
            park_resume.agent_args({'runtime': 'codex', 'session': self.PANE['sid']})

    def test_hooks_quiet_when_off(self):
        import close_idle_codex
        import codex_done_watch
        self.set('{"ai_codex": false}')
        self.assertEqual(codex_done_watch.main(), 0)
        self.assertEqual(close_idle_codex.main([]), 0)

    def test_role_list_still_prints(self):
        import dispatch_roles
        roles = {'lead': {'kind': 'codex', 'model': 'gpt-6.1-sol', 'effort': 'medium'},
                 'worker': {'kind': 'claude', 'model': 'opus', 'effort': 'medium'}}
        self.assertNotIn('⚠', dispatch_roles.describe(roles))
        self.set('{"ai_codex": false}')
        said = dispatch_roles.describe(roles).split('\n')
        self.assertIn('没打开 Codex 的接入插件', said[0])
        self.assertNotIn('⚠', said[1])

    def test_rewind_says_plugin_off(self):
        import tower_app.features.sessions.runtimes.mirror_rewind_adapters as rewind
        self.set('{"ai_codex": false}')
        code, msg = rewind.open_menu(self.PANE)
        self.assertEqual(code, 409)
        self.assertIn('没打开 Codex 的接入插件', msg)

    def test_subcard_tabs_stay_in_core_when_codex_off(self):
        import tower_app.features.web.chat.mirror_sessions_ui as ui
        self.set('{"ai_codex": false}')
        self.assertIn('.codexsub-tabs[hidden]', ui.CSS)
        self.assertIn('function codexTabs()', ui.JS)
        self.assertIn('function codexSheet()', ui.JS)

    def test_plain_send_allows_other_tools_and_unknown_when_off(self):
        import tower_app.features.web.chat.mirror_send as send
        self.set('{"ai_pi": false, "ai_opencode": false, "ai_agy": false}')
        for agent in ('pi', 'opencode', 'agy', 'gemini'):
            pane = {'id': 'w1:p9', 'agent': agent, 'sid': 's1', 'status': '空闲'}
            self.assertEqual(ai.no_send(pane), '', agent)
            with mock.patch.object(send, '_send', return_value=(202, '已发送')):
                self.assertEqual(send.send(pane, 'hello')[0], 202, agent)

    def test_open_line_delegates_hooks_and_boxes_to_plugins(self):
        from tower_plugins.hub.dispatch import open_line_herdr as hd
        self.assertFalse(hasattr(hd, '_codex_box'))
        self.assertFalse(hasattr(hd, '_agy_box'))
        self.assertFalse(hasattr(hd, 'hooks_panel_kind'))
        self.set('{"ai_codex": false}')
        self.assertEqual(hd.hooks_plan_cmds('w1:p1', 'codex'), [])
        with mock.patch.object(hd.sh, 'run') as run:
            hd.trust_hooks('w1:p1', 'codex')
        run.assert_not_called()

    @unittest.skipUnless(os.path.exists('/usr/bin/python3'), '没有系统自带的 Python')
    def test_hooks_run_on_the_old_system_python(self):
        root = Path(__file__).resolve().parents[1]
        code = ("import sys; sys.path[:0] = ['.', 'skills/central-hub/scripts']\n"
                "from tower_app.features.sessions import ai\n"
                "print(all(ai.can('codex', one) for one in ('done_watch', 'close_idle', 'locate', 'chain', 'model_args')))")
        got = subprocess.run(['/usr/bin/python3', '-c', code], cwd=root, capture_output=True, text=True, timeout=60)
        self.assertEqual(got.stdout.strip(), 'True', got.stderr[-500:])


class ClaudeOff(FeatureFile):
    """Claude Code 的每一种能力都来自插件：关了就都没有，网页不发文字不按键，其余几家照常。"""
    PANE = {'id': 'w1:p1', 'agent': 'claude', 'sid': '11111111-2222-3333-4444-555555555555', 'status': '空闲'}

    def answers(self):
        import tower_app.features.web.chat.mirror_send_receipts as receipts
        import tower_app.features.sessions.launch.mirror_new_session as new
        import tower_app.features.sessions.runtimes.mirror_rewind_adapters as rewind
        import tower_app.features.web.chat.mirror_model_switch as switch
        import tower_app.features.web.chat.mirror_status_line as sline
        return {'新建': 'claude' in [one['key'] for one in new.tools()], '切模型': 'claude' in switch.runtimes(),
                '底栏': sline._parser('claude') is not None, '模式': ai.can(self.PANE, 'mode'),
                '指令': ai.can(self.PANE, 'slash'), '回退': rewind.caps('claude')['history'],
                '回执': receipts._tracked(self.PANE), '转后台': ai.can(self.PANE, 'bg_run'),
                '子代理': ai.fact(self.PANE, 'AGENTS') is not None, '能管': not ai.lost(self.PANE)}

    def test_everything_comes_and_goes_with_the_plugin(self):
        self.assertEqual(plugins.AI_OWN, ())
        self.assertEqual(set(self.answers().values()), {True}, self.answers())
        self.set('{"ai_claude": false}')
        self.assertEqual(set(self.answers().values()), {False}, self.answers())
        # 关掉 ai_claude 时其余几家照常
        self.assertIn('codex', ai.keys())
        self.assertIn('agy', ai.keys())
        self.assertIn('pi', ai.keys())
        self.assertIn('opencode', ai.keys())

    def test_no_keys_or_text_when_off(self):
        import tower_app.features.web.chat.mirror_act as act
        import tower_app.features.web.chat.mirror_background as bg
        import tower_app.features.web.chat.mirror_key as key
        import tower_app.features.web.chat.mirror_model_switch as switch
        import tower_app.features.web.chat.mirror_send as send
        import tower_app.features.web.chat.mirror_undo as undo
        import tower_app.features.web.core.mirror_approve as appr
        self.set('{"ai_claude": false}')
        busy = dict(self.PANE, status='在跑')
        asks = dict(self.PANE, status=appr.BLOCKED)
        with mock.patch('subprocess.run') as run:
            for code, msg in (
                key.send(self.PANE, ['esc']),
                switch.switch(self.PANE, {'effort': 'high'}),
                act.stop(busy),
                send.send(self.PANE, 'hello'),
                undo.undo(busy, 'hello'),
                bg.background(busy),
                appr.choose(asks, 1),
            ):
                self.assertEqual(code, 403, msg)
                self.assertIn('没打开 Claude Code 的接入插件', msg)
        run.assert_not_called()

    def test_starting_without_the_plugin_says_why(self):
        from tower_plugins.hub.dispatch import open_line_herdr
        from tower_plugins.parking import park_resume
        self.set('{"ai_claude": false}')
        with self.assertRaisesRegex(RuntimeError, '没打开 Claude Code 的接入插件'):
            open_line_herdr.agent_args('claude', 'opus', 'medium')
        with self.assertRaisesRegex(RuntimeError, '没打开 Claude Code 的接入插件'):
            park_resume.agent_args({'runtime': 'claude', 'session': self.PANE['sid']})

    def test_all_ai_plugins_off(self):
        import tower_app.features.sessions.launch.mirror_new_session as new
        self.set('{"ai_claude": false, "ai_codex": false, "ai_agy": false, "ai_pi": false, "ai_opencode": false}')
        self.assertEqual(ai.keys(), [])
        self.assertEqual(new.tools(), [])

    @unittest.skipUnless(os.path.exists('/usr/bin/python3'), '没有系统自带的 Python')
    def test_hooks_run_on_the_old_system_python(self):
        root = Path(__file__).resolve().parents[1]
        code = ("import sys; sys.path[:0] = ['.', 'skills/central-hub/scripts']\n"
                "from tower_app.features.sessions import ai\n"
                "print(all(ai.can('claude', one) for one in ('board', 'find', 'root', 'model_args', 'rewind_open')))")
        got = subprocess.run(['/usr/bin/python3', '-c', code], cwd=root, capture_output=True, text=True, timeout=60)
        self.assertEqual(got.stdout.strip(), 'True', got.stderr[-500:])


    def test_new_session_short_name_is_claude(self):
        import tower_app.features.sessions.launch.mirror_new_session as new
        by_key = {one['key']: one for one in new.tools()}
        self.assertEqual(by_key['claude']['short'], 'Claude')
        self.assertEqual(new._short('claude'), 'Claude')

    def test_park_resume_prompt_refuses_before_send_when_claude_off(self):
        from tower_app.features.sessions import session_panes as panes
        self.set('{"ai_claude": false}')
        with mock.patch.object(panes.session_live, 'pane_agent', return_value={'runtime': 'claude'}), \
                mock.patch.object(panes, 'herdr_result') as sent:
            with self.assertRaisesRegex(panes.Refused, '没打开 Claude Code 的接入插件'):
                panes.prompt('w1:p1', '交接提示')
        sent.assert_not_called()

    def test_park_resume_prompt_opencode_no_keyerror(self):
        from tower_app.features.sessions import session_panes as panes
        with mock.patch.object(panes.session_live, 'pane_agent', return_value={'runtime': 'opencode'}), \
                mock.patch.object(panes, 'herdr_result') as sent, \
                mock.patch.object(panes, '_started', return_value=False), \
                mock.patch.object(panes.time, 'sleep'):
            panes.prompt('w1:p1', '交接提示')
        sent.assert_called_once_with('agent', 'prompt', 'w1:p1', '交接提示', timeout=30)

    def test_park_resume_config_and_start_b_refuse_when_claude_off(self):
        from tower_app.features.sessions import session_panes
        from tower_plugins.parking import park_resume, park_resume_config as cfg
        self.set('{"ai_claude": false}')
        with self.assertRaisesRegex(session_panes.Refused, '没打开 Claude Code 的接入插件'):
            cfg._agent_args({'runtime': 'claude', 'model': 'opus', 'effort': 'medium'})
        task = {'id': 1, 'title': 't', 'parked': {'runtime': 'claude', 'cwd': '/tmp', 'model': 'opus', 'effort': 'medium'}}
        with mock.patch.object(park_resume, 'evidence', return_value=({}, '/tmp/r.jsonl', 'snap')), \
                mock.patch.object(park_resume.ph, 'verdict', return_value={'verdict': 'B'}), \
                mock.patch.object(park_resume, '_record_fp', return_value='fp'), \
                mock.patch.object(park_resume, '_record_moved', return_value=False), \
                mock.patch.object(park_resume.ph, 'new_marker', return_value='m'), \
                mock.patch.object(park_resume.ph, 'tail', return_value=''), \
                mock.patch.object(park_resume.ph, 'build', return_value='txt'), \
                mock.patch.object(park_resume.ph, 'write', return_value='/tmp/h.md'), \
                mock.patch.object(park_resume.ph, 'git_snapshot', return_value='snap'), \
                mock.patch.object(park_resume, '_start_agent') as start:
            code, body = park_resume.start_b(task, 'w1:p1')
        self.assertEqual(code, 409)
        self.assertIn('没打开 Claude Code 的接入插件', body)
        start.assert_not_called()

    def test_approve_choose_non_blocked_message(self):
        import tower_app.features.web.core.mirror_approve as appr
        code, msg = appr.choose(dict(self.PANE, status='空闲'), 1)
        self.assertEqual((code, msg), (409, '确认框已变，刷新再看'))

    def test_no_hidden_claude_defaults(self):
        from tower_app.features.sessions.bgtasks import table as bg_table
        from tower_plugins.parking import park_resume_chain as chain
        from tower_plugins.share import api as share_api
        # 账本只按行的形状挑解析器：认不出的行（摘要、快照、空记录）仍走 claude 那份，不能抛错让停放失败
        self.assertEqual(bg_table.from_rows([{'foo': 1}], bg_table.detect([{'foo': 1}]))['open'], {})
        self.assertEqual(bg_table.detect([]), 'claude')
        self.assertEqual(bg_table.detect([{'type': 'assistant', 'message': {}}]), 'claude')
        self.assertFalse(share_api.sandboxable({}))
        self.assertTrue(share_api.sandboxable({'agent': 'claude'}))
        with mock.patch.object(chain.park_ledger, 'resume_of', return_value={}):
            with self.assertRaisesRegex(chain.Refused, '缺少运行时'):
                chain._assign({'park_id': 'pk1', 'pane': 'w1:p1', 'space': 's', 'runtime': '', 'rec': {}, 'meta': {'task': {}}})


class PiCapabilityRegression(FeatureFile):
    """Pi 插件能力回归：附件等待、吞回车清空输入框、/ 指令清单。"""
    PANE = {'id': 'w1:p1', 'agent': 'pi', 'sid': 'pi-1', 'status': '空闲', 'cwd': '/tmp'}

    def test_pi_has_wait_attach_and_clear_unsent(self):
        self.assertTrue(ai.fact('pi', 'WAIT_ATTACH'))
        self.assertTrue(ai.fact('pi', 'CLEAR_UNSENT'))

    def test_pi_attach_unconfirmed_returns_504(self):
        import tower_app.features.web.chat.mirror_send as send
        box = '─' * 40 + '\n❯ \n' + '─' * 40
        with mock.patch.object(send.pb, '_herdr', return_value=box), \
                mock.patch.object(send, '_send', return_value=(202, '已发送')), \
                mock.patch.object(send, 'ATTACH_POLLS', 2), \
                mock.patch.object(send.time, 'sleep'):
            code, msg = send.send(self.PANE, '[附 1 个文件] /tmp/.local/uploads/a.png\n看图')
        self.assertEqual(code, 504, msg)

    def test_pi_swallowed_enter_clears_box_and_returns_409(self):
        import tower_app.features.web.chat.mirror_send as send
        empty = '─' * 40 + '\n❯ \n' + '─' * 40
        stuck = '─' * 40 + '\n❯ 你好\n' + '─' * 40
        screens = iter([empty] + [stuck] * 10)
        keys = []

        def fake_run(cmd, **kw):
            keys.append(cmd)
            return mock.Mock(returncode=0, stdout='', stderr='')

        with mock.patch.object(send.pb, '_herdr', side_effect=lambda *a: next(screens, stuck)), \
                mock.patch.object(send, '_send', return_value=(202, '已发送')), \
                mock.patch.object(send.subprocess, 'run', side_effect=fake_run), \
                mock.patch.object(send.time, 'sleep'):
            code, msg = send.send(self.PANE, '你好')
        self.assertEqual(code, 409, msg)
        self.assertTrue(any('ctrl+u' in cmd for cmd in keys), keys)

    def test_slash_for_all_plugins(self):
        import tower_app.features.web.chat.mirror_input_api as inputs
        pi_data = json.loads(inputs.get(self.PANE, 'slash')[1])
        self.assertIn('compact', {i['name'] for i in pi_data['items']})
        self.assertIn('model', pi_data['danger'])
        cl_data = json.loads(inputs.get(dict(self.PANE, agent='claude'), 'slash')[1])
        self.assertIn('compact', {i['name'] for i in cl_data['items']})
        agy_data = json.loads(inputs.get(dict(self.PANE, agent='agy'), 'slash')[1])
        self.assertTrue(agy_data['items'])
        oc_data = json.loads(inputs.get(dict(self.PANE, agent='opencode'), 'slash')[1])
        self.assertEqual(oc_data, {'items': [], 'danger': []})


class CapabilityMatrix(FeatureFile):
    """5 个 AI 接入插件的能力声明矩阵：核心每查一个键都必须登记在此，防止某家漏声明或静默漂移。"""
    PLUGINS = ('claude', 'codex', 'agy', 'opencode', 'pi')
    EXPECTED = {
        'AGENTS': ('claude', 'agy'),
        'ASKS': ('claude', 'agy'),
        'BG_FOREGROUND': ('codex',),
        'CHEAP_MODEL': (),
        'GUIDE': ('claude', 'codex', 'agy', 'opencode', 'pi'),
        'LOGIN': ('claude', 'codex', 'agy', 'opencode', 'pi'),
        'PROGRAM': ('claude', 'codex', 'agy', 'opencode', 'pi'),
        'login': ('claude', 'codex', 'agy', 'opencode', 'pi'),
        'CLEAR_UNSENT': ('claude', 'pi'),
        'FIRST_MESSAGE': ('opencode',),
        'FREE_TEXT_ASK': ('claude',),
        'KEYS': ('claude', 'agy'),
        'MODEL_NOTE': ('claude', 'codex', 'agy', 'opencode', 'pi'),
        'NOT_READY': ('agy',),
        'NO_5H': ('codex',),
        'NO_SESSION_ID': ('agy',),
        'ORDER': ('claude', 'codex'),
        'QUEUE': ('claude', 'agy', 'pi'),
        'REVIEW_KEY': ('opencode',),
        'SEND_NOW_KEY': ('claude', 'codex', 'agy', 'opencode', 'pi'),
        'SHORT': ('claude',),
        'STEADY': ('claude', 'pi'),
        'SWITCH': ('claude', 'codex', 'agy'),
        'TITLE': ('claude', 'codex', 'agy', 'pi'),
        'WAIT_ATTACH': ('claude', 'pi'),
        'answered': ('opencode',),
        'ask_screen': ('opencode',),
        'asking': ('opencode',),
        'bg_footer': ('claude',),
        'bg_run': ('claude',),
        'bg_state': ('claude',),
        'board': ('claude', 'agy', 'opencode', 'pi'),
        'busy': ('claude', 'agy'),
        'card': ('agy', 'opencode', 'pi'),
        'chain': ('codex',),
        'cheap_model': (),
        'close_idle': ('codex',),
        'composer_disabled': ('codex',),
        'desktop_approval': ('codex',),
        'desktop_input': ('codex',),
        'desktop_menu': ('codex',),
        'desktop_post': ('codex',),
        'desktop_send': ('codex',),
        'desktop_stop': ('codex',),
        'done_watch': ('codex',),
        'fill': ('claude', 'codex', 'agy', 'pi'),
        'fill_extra': (),
        'find': ('claude', 'agy', 'pi'),
        'form_attrs': ('codex',),
        'input_text': ('claude', 'codex', 'agy', 'pi'),
        'latest': ('agy',),
        'launch': ('opencode',),
        'line': ('opencode',),
        'live_sid': ('agy',),
        'locate': ('codex',),
        'merge_sessions': ('codex',),
        'messages': ('codex', 'opencode'),
        'mode': ('claude', 'agy'),
        'model_args': ('claude', 'codex', 'agy'),
        'model_name': ('codex',),
        'new_session': ('agy',),
        'prepare_pane': ('codex',),
        'prepare_plan': ('codex',),
        'question': ('opencode',),
        'receipt': ('claude', 'agy'),
        'receipt_waiting': ('claude',),
        'resume_args': ('claude', 'codex', 'agy'),
        'rewind_act': ('claude',),
        'rewind_edit': ('codex',),
        'rewind_open': ('claude', 'codex', 'pi'),
        'root': ('claude', 'codex', 'agy'),
        'session_start': ('agy',),
        'shows': ('opencode',),
        'sid': ('agy',),
        'slash': ('claude', 'agy', 'opencode', 'pi'),
        'source': ('codex', 'opencode'),
        'stamp': ('codex', 'opencode'),
        'start_args': ('claude', 'codex', 'agy', 'pi'),
        'started': ('codex', 'opencode'),
        'status': ('opencode',),
        'status_bar': ('claude', 'codex', 'agy'),
        'title_sid': ('codex',),
        'wait_stamp': ('codex',),
        'with_profile': ('codex',),
    }

    def test_every_core_queried_key_matches_matrix(self):
        import re
        root = Path(__file__).resolve().parents[1]
        rx = re.compile(r"\bai\.(?:fact|can|call|need)\([^,]+,\s*['\"]([A-Za-z0-9_]+)['\"]")
        queried = set()
        for base in ('tower_app', 'skills/central-hub/scripts'):
            for one in (root / base).rglob('*.py'):
                queried.update(rx.findall(one.read_text(encoding='utf-8')))
        self.assertEqual(queried - set(self.EXPECTED), set(), '核心新增了未登记到能力矩阵的键')
        actual = {k: tuple(p for p in self.PLUGINS if ai.fact(p, k) is not None) for k in queried}
        expected = {k: self.EXPECTED[k] for k in queried}
        self.assertEqual(actual, expected)


class Builtin(feature_file.FeatureFile):
    """自带的五家算内置：以前关过的照样开，插件列表里没有，也不收开关请求。"""

    def test_always_on_and_not_in_the_plugin_list(self):
        from tower_app.features.web.core import mirror_plugins_list as rows
        own = {one.id for one in plugins.ALL if one.builtin}
        self.assertEqual(own, {'ai_claude', 'ai_codex', 'ai_agy', 'ai_opencode', 'ai_pi'})
        self.set(json.dumps(dict.fromkeys(own, False)))
        self.assertEqual(set(ai.keys()), {'claude', 'codex', 'agy', 'opencode', 'pi'})
        self.assertEqual(json.loads(plugins.listing(''))['off'], [])
        self.assertNotIn('data-id="ai_', rows.body())
        self.assertEqual(plugins.post({'id': 'ai_codex', 'on': False})[0], 400)

    def test_hook_still_runs_when_once_switched_off(self):
        import board_status
        self.set('{"ai_claude": false}')
        with mock.patch('tower_plugins.ai_claude.board.from_claude') as ran:
            self.assertEqual(board_status.main([]), 0)
        ran.assert_called_once_with()

    def test_someone_elses_is_still_a_plugin(self):
        self.assertFalse(plugins.parse('ai_hello', {**BASE, 'ai': {'key': 'hello', 'module': 'tool'}}, own=True).builtin)


class CoreKeepsOut(unittest.TestCase):
    def test_core_never_imports_an_ai_plugin(self):
        root = Path(__file__).resolve().parents[1]
        found = [str(one) for base in ('tower_app', 'skills/central-hub/scripts') for one in (root / base).rglob('*.py')
                 if 'tower_plugins.ai_' in one.read_text(encoding='utf-8')]
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()
