import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tower_plugins.voice.talk import _run, voice_front_ctl as front


class Front(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = root/'front.json'
        self.enterContext(patch.dict(os.environ, TOWER_VOICE_FRONT_STATE=str(self.state),
                                     TOWER_PI_SESSIONS=str(root/'sessions'), TOWER_LOG_DIR=str(root),
                                     TOWER_VOICE_CONFIRM_DIR=str(root/'confirm')))
        self.rows = [dict(label='个人总管', agent='codex', pane_id='w1:p1', agent_session={'value':'hub'}, workspace_id='w1')]
        self.enterContext(patch.object(front, 'panes', return_value=self.rows))
        self.enterContext(patch.object(front, '_personal_space', side_effect=lambda rows: next(
            (row['workspace_id'] for row in rows if row.get('label') == '个人总管'), None)))
        self.run = self.enterContext(patch.object(front, 'command'))
        self.run.return_value = {'root_pane': {'pane_id':'w1:p2', 'terminal_id':'new'},
                                 'process_info': dict(foreground_process_group_id=1, shell_pid=1),
                                 'agent': {'pane_id':'w1:p2', 'interactive_ready':True}}
        self.hang = self.enterContext(patch.object(front.voice_bridge, 'hangup', return_value={'ok':True}))
        self.run.side_effect = self.command
        self.enterContext(patch.multiple(front, _used=None, _next_look=0.0))      # 别的测试说过的话不算

    def command(self, *args):
        if args[:3] == ('herdr', 'agent', 'start'):
            # 真实 herdr pane list 不返回 agent_name，仅返回 agent / label / pane_id / terminal_id / agent_session
            self.rows.append(dict(label='语音前台', agent='pi', pane_id='w1:p2', terminal_id='new',
                                  agent_session={'agent':'pi', 'kind':'path', 'value':'abc'}))
            self.run.return_value['agent'].update(name=args[3], session_id='abc')
        return self.run.return_value

    def test_needs_no_hub(self):
        for rows in ([], [dict(label='工作总管', agent='pi', pane_id='w9:p1', session_id='x', workspace_id='w9')]):
            with self.subTest(rows=rows):
                self.rows[:] = rows
                self.assertTrue(front.start_front(channel='web')['ok'])
                create = self.run.call_args_list[0].args
                self.assertEqual(create[:3], ('herdr', 'tab', 'create'))
                self.assertIn('--no-focus', create)
                self.assertNotIn('--workspace', create)
                self.assertNotIn('set-pane-parent', str(self.run.call_args_list))
                front.stop_front()
                self.run.reset_mock()

    def test_tab_opens_beside_personal_sessions(self):
        self.assertTrue(front.start_front(channel='web')['ok'])
        create = self.run.call_args_list[0].args
        self.assertEqual(create[create.index('--workspace')+1], 'w1')

    def test_prompt_is_short_spoken_and_personal(self):
        front.start_front(channel='web')
        prompt = self.run.call_args.args[-1]
        for word in ('个人会话', '四十字', '原话', 'needs_confirm', '个人总管'):
            self.assertIn(word, prompt)

    def test_web_channel(self):
        self.assertFalse(front.start_front(channel='bad')['ok'])
        self.run.assert_not_called()
        self.assertTrue(front.start_front(channel='web')['ok'])
        self.assertEqual(json.loads(self.state.read_text())['channel'], 'web')
        self.assertEqual(front.find_front_pane()['channel'], 'web')
        prompt = self.run.call_args.args[-1]
        self.assertIn('Tower 网页语音前台', prompt)
        self.assertNotIn('wait', prompt)
        self.assertTrue(front.stop_front()['ok'])
        self.hang.assert_not_called()

    def test_phone_channel(self):
        self.assertTrue(front.start_front(channel='phone')['ok'])
        prompt = self.run.call_args.args[-1]
        for word in ('wait', 'converse', 'token', '7899'):
            self.assertNotIn(word, prompt)
        self.assertEqual(front.recorded_channel(), 'phone')

    def test_start(self):
        self.assertEqual(front.start_front()['pane_id'], 'w1:p2')
        calls = [' '.join(item.args) for item in self.run.call_args_list]
        self.assertIn('--provider wb-local --model workbuddy/deepseek-v4.1-flash', ' '.join(calls))
        self.assertIn('voice_dispatch', calls[-1])

    def test_existing_and_stop(self):
        self.assertTrue(front.start_front()['ok'])
        identity = json.loads(self.state.read_text())
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)
        self.assertEqual(identity['terminal_id'], 'new')
        self.assertEqual(identity['session_id'], 'abc')
        self.assertIn('deepseek', identity['model'])
        args = self.run.call_args_list[2].args
        folder = Path(args[args.index('--session-dir')+1])
        self.assertEqual(folder.name, identity['agent_name'])
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        record = folder/'now_abc.jsonl'
        record.touch()
        from tower_app.features.web.core import mirror_locate
        self.assertEqual(mirror_locate.find({'agent':'pi','sid':'abc'}), str(record))
        self.run.reset_mock()
        self.assertTrue(front.start_front()['already_running'])
        self.run.assert_not_called()
        self.assertTrue(front.stop_front()['ok'])
        self.hang.assert_called_once()
        self.run.assert_called_once_with('herdr', 'pane', 'close', 'w1:p2')
        self.assertFalse(folder.exists())
        self.assertFalse(self.state.exists())

    def _aged(self, **changes):
        """开好一个网页前台，改成很久没人说话。"""
        self.assertTrue(front.start_front(channel='web')['ok'])
        saved = json.loads(self.state.read_text())
        self.state.write_text(json.dumps({**saved, **changes}))
        record = front._folder(saved['agent_name'])/'now_abc.jsonl'
        record.write_text('{}')
        os.utime(record, (0, 0))
        self.run.reset_mock()
        self.run.return_value = {'root_pane': {'pane_id':'w1:p3', 'terminal_id':'newer'},
                                 'agent': {'pane_id':'w1:p3', 'interactive_ready':True}}

        def command(*args):
            if args[:3] == ('herdr', 'agent', 'start'):
                self.rows.append(dict(label='语音前台', agent='pi', pane_id='w1:p3', terminal_id='newer',
                                      agent_session={'agent':'pi', 'kind':'path', 'value':'xyz'}))
                self.run.return_value['agent'].update(name=args[3], session_id='xyz')
            return self.run.return_value
        self.run.side_effect = command
        return saved, record

    def test_outdated_front_is_replaced_when_quiet(self):
        saved, record = self._aged(version='旧的')
        self.assertTrue(front.renew())
        now = front.find_front_pane()
        self.assertEqual((now['pane_id'], now['channel'], now['was']), ('w1:p3', 'web', 'w1:p2'))
        self.assertEqual(self.run.call_args_list[-1].args, ('herdr', 'pane', 'close', 'w1:p2'))   # 新的好了才关旧的
        self.assertFalse(record.parent.exists())
        self.assertFalse(front.renew())                    # 已经是新的，不再换

    def test_long_talk_is_replaced_but_current_one_is_kept(self):
        saved, record = self._aged()
        self.assertFalse(front.renew())
        record.write_text('x'*(front.LONG+1))
        os.utime(record, (0, 0))
        self.assertTrue(front.renew())

    def test_front_in_use_is_not_replaced(self):
        saved, record = self._aged(version='旧的')
        os.utime(record)                                   # 刚说过话
        self.assertFalse(front.renew())
        os.utime(record, (0, 0))
        self.rows[-1]['agent_status'] = 'working'
        self.assertFalse(front.renew())
        self.rows[-1]['agent_status'] = 'idle'
        with patch.object(front.voice_confirm, 'current', return_value={'id': 'a'}):
            self.assertFalse(front.renew())                # 有话等你确认
        self.run.assert_not_called()

    def test_failed_replacement_keeps_the_old_front(self):
        saved, record = self._aged(version='旧的')
        with patch.object(front, '_launch', side_effect=RuntimeError('没起来')):
            self.assertFalse(front.renew())
        self.assertEqual(front.find_front_pane()['pane_id'], 'w1:p2')
        self.assertTrue(record.exists())

    def test_talk_during_replacement_wins(self):
        saved, record = self._aged(version='旧的')
        launch = front._launch

        def slow(*args):
            os.utime(record)                               # 新的正在起，用户又对旧的说话了
            self.rows[-1].update(terminal_id='new')
            return launch(*args)
        with patch.object(front, '_launch', side_effect=slow):
            self.assertFalse(front.renew())
        self.assertEqual(front.find_front_pane()['pane_id'], 'w1:p2')

    def test_words_just_sent_keep_the_old_front(self):
        """话刚送进旧前台，记录和忙碌状态都还没更新：也算在用。"""
        self._aged(version='旧的')
        with patch.object(front, '_used', front.time.monotonic()):
            self.assertFalse(front.renew())
        with patch.object(front, '_used', None):
            front.touch()
            self.assertFalse(front.renew())
        self.run.assert_not_called()

    def test_half_started_front_is_taken_back(self):
        """报超时但里面已经起来了：认得出是自己开的，照样收回。"""
        self._aged(version='旧的')
        start = self.run.side_effect

        def slow(*args):
            result = start(*args)
            if args[:3] == ('herdr', 'agent', 'start'):
                self.rows[-1]['agent_session']['value'] = str(front._folder(args[3])/'now_xyz.jsonl')     # 真实的 pi 给的是记录文件路径
                raise RuntimeError('超时')
            return result
        self.run.side_effect = slow
        self.assertFalse(front.renew())
        self.assertEqual(self.run.call_args_list[-1].args, ('herdr', 'pane', 'close', 'w1:p3'))
        self.assertEqual(front.find_front_pane()['pane_id'], 'w1:p2')

    def test_stops_trying_when_a_window_cannot_be_taken_back(self):
        self._aged(version='旧的')
        pane = front.find_front_pane()
        with patch.object(front, '_next_look', 0.0), patch.object(front, '_launch', side_effect=RuntimeError('没起来')), \
             patch.object(front, '_close', side_effect=RuntimeError('关不掉')):
            self.assertFalse(front.renew())
            with patch.object(front.threading, 'Thread') as thread:
                front.renew_later(pane)
                thread.assert_not_called()

    def test_old_window_that_would_not_close_is_closed_later(self):
        saved, record = self._aged(version='旧的')
        close = front._close
        with patch.object(front, '_close', side_effect=RuntimeError('关不掉')):
            self.assertTrue(front.renew())                # 已经换了，只是旧窗口还在
        self.assertEqual(front.find_front_pane()['pane_id'], 'w1:p3')
        self.run.reset_mock()
        self.assertFalse(front.renew())                    # 下次顺手关掉
        self.run.assert_called_once_with('herdr', 'pane', 'close', 'w1:p2')
        self.assertFalse(record.parent.exists())
        self.run.reset_mock()
        front.renew()
        self.run.assert_not_called()

    def test_stop_also_closes_the_window_left_behind(self):
        self._aged(version='旧的')
        with patch.object(front, '_close', side_effect=RuntimeError('关不掉')):
            front.renew()
        self.run.reset_mock()
        self.assertTrue(front.stop_front()['ok'])
        self.assertEqual({call.args[-1] for call in self.run.call_args_list}, {'w1:p2', 'w1:p3'})

    def test_start_and_stop_wait_for_the_replacement(self):
        import threading
        self._aged(version='旧的')
        front._RENEW.acquire()
        done = []
        thread = threading.Thread(target=lambda: done.append(front.start_front(channel='web')))
        thread.start()
        thread.join(.1)
        self.assertEqual(done, [])
        front._RENEW.release()
        thread.join(5)
        self.assertTrue(done[0]['already_running'])

    def test_one_replacement_has_one_run_id(self):
        self._aged(version='旧的')
        seen = set()
        with patch.object(front, 'log', side_effect=lambda *args: seen.add(_run.get())), \
             patch.object(front, '_create', side_effect=lambda rows: (seen.add(_run.get()), {})[1] or (_ for _ in ()).throw(RuntimeError('停'))):
            front.renew()
        self.assertEqual(len(seen), 1)
        self.assertNotIn('', seen)

    def test_foreign_window_is_released_not_closed(self):
        for change in (dict(terminal_id='other'), dict(agent_name='other'), dict(label='别的'), dict(agent='claude'),
                       dict(agent_session={'value':'another'})):
            with self.subTest(change=change):
                self.assertTrue(front.start_front()['ok'])
                folder = front._folder(json.loads(self.state.read_text())['agent_name'])
                self.run.reset_mock()
                self.rows[-1].update(change)
                self.assertIsNone(front.find_front_pane())
                self.assertFalse(front.crashed())
                self.assertFalse(self.state.exists())
                self.assertTrue(folder.exists())
                self.run.assert_not_called()
                self.rows.pop()

    def test_new_chat_in_front_still_ours(self):
        self.assertTrue(front.start_front(channel='web')['ok'])
        name = json.loads(self.state.read_text())['agent_name']
        self.rows[-1]['agent_session'] = {'value':str(front._folder(name)/'later_new.jsonl')}
        self.assertEqual(front.find_front_pane()['pane_id'], 'w1:p2')
        self.assertTrue(front.stop_front()['ok'])
        self.assertFalse(self.state.exists())

    def crash(self):
        self.assertTrue(front.start_front(channel='web')['ok'])
        self.rows[-1].update(agent=None, agent_session=None)
        self.run.reset_mock()
        self.run.side_effect = self.command
        self.assertIsNone(front.find_front_pane())
        self.assertTrue(front.crashed())

    def test_crashed_front_can_stop(self):
        self.crash()
        self.assertTrue(front.stop_front()['ok'])
        self.assertEqual(self.run.call_args.args, ('herdr', 'pane', 'close', 'w1:p2'))
        self.assertFalse(self.state.exists())
        self.assertFalse(front.crashed())

    def test_crashed_front_can_restart(self):
        self.crash()
        def command(*args):
            if args[:3] == ('herdr', 'pane', 'close'):
                self.rows.pop()
            return self.command(*args)

        self.run.side_effect = command
        result = front.start_front(channel='web')
        self.assertTrue(result['ok'], result)
        self.assertFalse(result['already_running'])
        self.assertEqual(self.run.call_args_list[1].args, ('herdr', 'pane', 'close', 'w1:p2'))
        self.assertTrue(front.find_front_pane())

    def test_shell_running_other_program_is_kept(self):
        for info in (dict(foreground_process_group_id=2, shell_pid=1),
                     dict(foreground_process_group_id=1, shell_pid=1, background_jobs=[{'pid':3}]), {}):
            with self.subTest(info=info):
                self.crash()
                self.run.return_value['process_info'] = info
                result = front.start_front(channel='web')
                self.assertFalse(result['ok'])
                self.assertIn('w1:p2', result['error'])
                self.assertNotIn(('herdr', 'pane', 'close', 'w1:p2'), [call.args for call in self.run.call_args_list])
                self.assertFalse(front.crashed())     # 记录已放弃，页面不再锁死
                self.assertIn('w1:p2', front.start_front(channel='web')['error'])
                self.rows.pop()

    def test_start_and_stop_drop_pending(self):
        with patch.object(front.voice_confirm, 'clear') as clear:
            front.start_front(channel='web')
            clear.assert_called_once_with()
            front.stop_front()
            self.assertEqual(clear.call_count, 2)

    def test_broken_record_does_not_lock(self):
        for text in ('{', '[]', '{"agent_name":"../x","pane_id":"w1:p2"}'):
            self.state.write_text(text)
            self.assertIsNone(front.find_front_pane())
            self.assertFalse(self.state.exists())

    def test_front_only_gets_shell_tool(self):
        front.start_front()
        args = next(call.args for call in self.run.call_args_list if call.args[:3] == ('herdr', 'agent', 'start'))
        self.assertEqual(args[args.index('--tools')+1], 'bash')
        self.assertEqual(args[args.index('--thinking')+1], 'high')      # 低档会把旁人杂音当指令抢答、指代易偏
        self.assertTrue({'--no-context-files', '--no-skills', '--no-mcp'} <= set(args))
        self.assertTrue(Path(args[args.index('--extension')+1]).is_file(), '绕过把关的命令要拦得住')

    def test_missing_agent_after_hangup(self):
        self.assertTrue(front.start_front()['ok'])
        self.run.reset_mock()
        def replace():
            self.rows[-1] = dict(self.rows[-1], agent=None)
            return {'ok':True}

        self.hang.side_effect = replace
        self.assertFalse(front.stop_front()['ok'])
        self.run.assert_not_called()
        self.assertTrue(self.state.exists())

    def test_changed_during_start(self):
        def replaced(*args):
            result = self.command(*args)
            if args[:3] == ('herdr', 'agent', 'start'):
                self.rows[-1]['agent_session'] = {'value':'another'}
            return result

        self.run.side_effect = replaced
        self.assertFalse(front.start_front()['ok'])
        self.assertFalse(self.state.exists())
        self.assertEqual(self.run.call_count, 3)

    def test_vanished(self):
        self.assertTrue(front.start_front()['ok'])
        self.rows.pop()
        self.assertIsNone(front.find_front_pane())
        self.assertFalse(self.state.exists())

    def test_collision(self):
        for agent in ('codex', 'pi'):
            self.rows.append(dict(label='语音前台', agent=agent, pane_id='w1:p2'))
            self.assertIn('w1:p2', front.start_front()['error'])
            self.assertIsNone(front.find_front_pane())
            self.rows.pop()
        self.run.assert_not_called()

    def test_rollback(self):
        root = dict(pane_id='w1:p2', terminal_id='new', label='shell')
        self.run.side_effect = [{'root_pane':root}, {}, RuntimeError('启动失败'), {}]
        with patch.object(front, 'panes', side_effect=[self.rows, [dict(root, label='语音前台')]]):
            self.assertFalse(front.start_front()['ok'])
        self.run.assert_called_with('herdr', 'pane', 'close', 'w1:p2')

    def test_command_retries_agent_pane_busy(self):
        from types import SimpleNamespace
        from tower_plugins.voice import talk as voice
        busy = SimpleNamespace(returncode=1, stdout='', stderr='{"error":{"code":"agent_pane_busy"}}')
        ok = SimpleNamespace(returncode=0, stdout='{"result":{"ok":true}}', stderr='')
        with patch.object(voice.subprocess, 'run', side_effect=[busy, ok]) as run, \
                patch.object(voice.time, 'sleep') as sleep:
            res = voice.command('herdr', 'agent', 'start', 'voice-1', '--kind', 'pi', '--pane', 'w1:p2')
        self.assertEqual(res, {'ok': True})
        self.assertEqual(run.call_count, 2)
        sleep.assert_called_once_with(0.5)
