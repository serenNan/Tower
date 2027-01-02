"""Codex 运行中追加、精确停止与附件输入：只对隔离假 daemon 写入。"""
import sys
import types
import unittest
from unittest import mock

from tests.test_mirror_codex_input import FakeDaemon, SID, TURN, PANE, THREAD
import tower_plugins.ai_codex.input as ci

ACTIVE = dict(THREAD, status={'type': 'active', 'activeFlags': []})


class ControlTests(unittest.TestCase):
    def test_active_can_append_and_stop_and_attach_without_relaxing_native_policy(self):
        c = ci.capabilities(ACTIVE)
        self.assertTrue(c['can_send'])
        self.assertTrue(c['can_stop'])
        self.assertTrue(c['can_attach'])
        self.assertEqual(c['send_mode'], 'append')
        self.assertFalse(ci.capabilities(THREAD)['can_stop'])
        waiting = ci.capabilities(dict(ACTIVE, status={'type': 'active', 'activeFlags': ['waitingOnApproval']}))
        self.assertFalse(waiting['can_send'])
        self.assertTrue(waiting['can_stop'])
        self.assertFalse(ci.capabilities(dict(ACTIVE, parentThreadId=TURN))['can_stop'])

    def test_busy_send_steers_exact_latest_turn_once(self):
        with FakeDaemon(ACTIVE) as server:
            code, text = ci.send(PANE, '补充说明')
        self.assertEqual(code, 202, text)
        self.assertIn('追加', text)
        self.assertEqual([x['method'] for x in server.writes], ['turn/steer'])
        params = server.writes[0]['params']
        self.assertEqual(set(params), {'threadId', 'expectedTurnId', 'input', 'clientUserMessageId'})
        self.assertEqual((params['threadId'], params['expectedTurnId']), (SID, TURN))
        query = next(x for x in server.requests if x['method'] == 'thread/turns/list')['params']
        self.assertEqual(query, dict(threadId=SID, limit=1, itemsView='summary', sortDirection='desc'))
        self.assertNotIn('已送达', text)

    def test_stop_uses_exact_thread_and_turn_with_empty_object_ack(self):
        with FakeDaemon(ACTIVE) as server:
            code, text = ci.stop(PANE)
        self.assertEqual(code, 202, text)
        self.assertIn('请求停止', text)
        self.assertEqual([x['method'] for x in server.writes], ['turn/interrupt'])
        self.assertEqual(server.writes[0]['params'], dict(threadId=SID, turnId=TURN))

    def test_idle_or_native_stop_never_writes(self):
        for state, expected in [(THREAD, 409), (dict(ACTIVE, parentThreadId=TURN), 403),
                                (dict(ACTIVE, canAcceptDirectInput=False), 403)]:
            with self.subTest(state=state), FakeDaemon(state) as server:
                self.assertEqual(ci.stop(PANE)[0], expected)
            self.assertFalse(server.writes)

    def test_completed_missing_or_ambiguous_latest_turn_never_falls_back(self):
        for turns in ([], [dict(id=TURN, status='completed')], [dict(id='', status='inProgress')],
                      [dict(id=TURN, status='inProgress'), dict(id='other', status='inProgress')]):
            for action in ('send', 'stop'):
                with self.subTest(turns=turns, action=action), FakeDaemon(ACTIVE, turns=turns) as server:
                    result = ci.send(PANE, '补充') if action == 'send' else ci.stop(PANE)
                    self.assertEqual(result[0], 409)
                self.assertFalse(server.writes)

    def test_turn_race_rejection_does_not_fallback_to_start(self):
        for action in ('send', 'stop'):
            with self.subTest(action=action), FakeDaemon(ACTIVE, mode='error') as server:
                result = ci.send(PANE, '补充') if action == 'send' else ci.stop(PANE)
                self.assertEqual(result[0], 409)
            self.assertEqual(len(server.writes), 1)
            self.assertNotIn('turn/start', [r['method'] for r in server.requests])

    def test_steer_ack_must_match_captured_turn(self):
        with FakeDaemon(ACTIVE, mode='wrong_turn') as server:
            self.assertEqual(ci.send(PANE, '补充')[0], 504)
        self.assertEqual(len(server.writes), 1)

    def test_control_write_disconnect_is_unknown_and_never_repeated(self):
        for action in ('send', 'stop'):
            with self.subTest(action=action), FakeDaemon(ACTIVE, mode='drop') as server:
                result = ci.send(PANE, '补充') if action == 'send' else ci.stop(PANE)
                self.assertEqual(result[0], 504)
                self.assertIn('确认', result[1])
            self.assertEqual(len(server.writes), 1)

    def test_owned_image_inputs_and_file_references_are_passed_without_configuration_override(self):
        inputs = [dict(type='localImage', path='/fake/owned.png'), dict(type='text', text='附件：/fake/owned.pdf')]
        helper = types.SimpleNamespace(inputs=mock.Mock(return_value=inputs))
        with mock.patch.dict(sys.modules, {'tower_plugins.ai_codex.files': helper}), FakeDaemon() as server:
            result = ci.send(PANE, '', ['/fake/owned.png', '/fake/owned.pdf'])
        self.assertEqual(result[0], 202)
        helper.inputs.assert_called_once_with(PANE, '', ['/fake/owned.png', '/fake/owned.pdf'])
        self.assertEqual(server.writes[0]['params']['input'], inputs)
        self.assertEqual(set(server.writes[0]['params']), {'threadId', 'input', 'clientUserMessageId'})

    def test_untrusted_attachment_is_rejected_before_rpc(self):
        helper = types.SimpleNamespace(inputs=mock.Mock(side_effect=ValueError('附件不属于这个会话')))
        with mock.patch.dict(sys.modules, {'tower_plugins.ai_codex.files': helper}), mock.patch.object(ci.rpc, 'Client') as connect:
            code, text = ci.send(PANE, '看看', ['/secret/path.png'])
        self.assertEqual(code, 400)
        connect.assert_not_called()


if __name__ == '__main__':
    unittest.main()
