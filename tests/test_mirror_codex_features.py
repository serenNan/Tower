"""高级动作只对假 daemon 写入：真实技能来源、显式线程配置、历史归属。"""
import copy
import socket
import unittest

from tests.test_mirror_codex_input import FakeDaemon, PANE, THREAD, TURN, SID
import tower_plugins.ai_codex.features as features

META = dict(THREAD, cwd='/fake/project', historyMode='paginated', ephemeral=False,
            model='existing-model', reasoningEffort='high')
SKILLS = [dict(name='native-skill', path='/fake/skills/native/SKILL.md', enabled=True, description='原生技能'),
          dict(name='disabled', path='/fake/disabled', enabled=False, description='不可选')]


class FeatureDaemon(FakeDaemon):
    def __init__(self, metadata=None, mode='ok'):
        super().__init__(META if metadata is None else metadata, mode)
        self.turns = [dict(id=TURN, status='completed', startedAt=1, items=[])]

    def reply(self, conn, request_id, result, error=None):
        q = self.requests[-1]
        method, params = q['method'], q.get('params', {})
        if method == 'skills/list':
            result = {'data': [dict(cwd='/fake/project', skills=SKILLS, errors=[]),
                               dict(cwd='/other', skills=[dict(SKILLS[0], name='wrong-project')], errors=[])]}
        elif method == 'permissionProfile/list':
            result = {'data': [dict(id=':read-only', allowed=True, description='只读'),
                               dict(id=':denied', allowed=False)], 'nextCursor': None}
        elif method == 'collaborationMode/list':
            result = {'data': [] if self.mode == 'no_modes' else [dict(name='Plan', mode='plan'), dict(name='Default', mode='default')]}
        elif method in ('thread/settings/update', 'thread/revert'):
            self.writes.append(q)
            if self.mode == 'feature_drop':
                conn.shutdown(socket.SHUT_RDWR)
                return
            if self.mode == 'feature_error':
                error = dict(code=-32000, message='sensitive diagnostic')
            result = {} if method.endswith('update') else {'thread': copy.deepcopy(self.metadata)}
            if self.mode == 'wrong_revert_ack' and method == 'thread/revert':
                result['thread']['id'] = 'another-thread'
        return super().reply(conn, request_id, result, error)


class FeatureTests(unittest.TestCase):
    def test_skills_are_enabled_codex_skills_for_this_cwd(self):
        with FeatureDaemon() as daemon:
            code, data = features.skills(PANE)
        self.assertEqual(code, 200)
        self.assertEqual([x['name'] for x in data['items']], ['native-skill'])
        self.assertEqual(data['items'][0]['kind'], 'skill')
        self.assertEqual(data['danger'], [])
        self.assertFalse(daemon.writes)

    def test_slash_expands_to_native_skill_with_remainder(self):
        with FeatureDaemon() as daemon:
            client = features.rpc.Client(features.rpc.socket_path(), features.time.monotonic() + 2)
            try:
                inputs = features.expand_skills(client, META, [dict(type='text', text='/native-skill 做这个'),
                                                              dict(type='localImage', path='/owned/image.png')])
            finally:
                client.close()
        self.assertEqual(inputs, [dict(type='skill', name='native-skill', path=SKILLS[0]['path']),
                                  dict(type='text', text='做这个'), dict(type='localImage', path='/owned/image.png')])
        self.assertFalse(daemon.writes)

    def test_unknown_or_disabled_slash_is_explicitly_rejected(self):
        for text in ('/unknown hello', '/disabled hello'):
            with self.subTest(text=text), FeatureDaemon():
                client = features.rpc.Client(features.rpc.socket_path(), features.time.monotonic() + 2)
                try:
                    with self.assertRaises(features.InvalidSkill):
                        features.expand_skills(client, META, [dict(type='text', text=text)])
                finally:
                    client.close()

    def test_mode_does_not_invent_current_permission(self):
        with FeatureDaemon():
            code, data = features.mode(PANE)
        self.assertEqual(code, 200)
        self.assertIsNone(data['mode'])
        self.assertIn('未知', data['label'])
        self.assertEqual(data['profiles'], [dict(id=':read-only', label='只读')])

    def test_profile_is_freshly_allowed_and_only_changes_this_thread(self):
        with FeatureDaemon() as daemon:
            self.assertEqual(features.set_mode(PANE, ':read-only')[0], 202)
        self.assertEqual(len(daemon.writes), 1)
        self.assertEqual(daemon.writes[0]['params'], dict(threadId=SID, permissions=':read-only'))

    def test_denied_unknown_or_busy_mode_never_writes(self):
        for profile, meta in [(':denied', META), (':missing', META),
                              (':read-only', dict(META, status={'type': 'active', 'activeFlags': []}))]:
            with self.subTest(profile=profile, meta=meta), FeatureDaemon(meta) as daemon:
                self.assertIn(features.set_mode(PANE, profile)[0], (400, 403, 409))
            self.assertFalse(daemon.writes)

    def test_history_lists_only_this_thread_and_revert_targets_its_turn(self):
        with FeatureDaemon() as daemon:
            code, data = features.history(PANE)
        self.assertEqual(code, 200)
        self.assertEqual(data['items'][0]['id'], TURN)
        self.assertFalse(data['up'])
        with FeatureDaemon() as daemon:
            self.assertEqual(features.revert(PANE, TURN)[0], 202)
        self.assertEqual(daemon.writes[0]['params'], dict(threadId=SID, beforeTurnId=TURN))

    def test_foreign_turn_legacy_or_native_helper_cannot_revert(self):
        for turn, meta in [('foreign', META), (TURN, dict(META, historyMode='legacy')),
                           (TURN, dict(META, parentThreadId='parent'))]:
            with self.subTest(turn=turn, meta=meta), FeatureDaemon(meta) as daemon:
                self.assertIn(features.revert(PANE, turn)[0], (403, 409))
            self.assertFalse(daemon.writes)

    def test_write_disconnect_is_unknown_and_is_not_retried(self):
        with FeatureDaemon(mode='feature_drop') as daemon:
            code, text = features.set_mode(PANE, ':read-only')
        self.assertEqual(code, 504)
        self.assertIn('确认', text)
        self.assertEqual(len(daemon.writes), 1)

    def test_explicit_error_is_known_rejection_without_sensitive_details(self):
        with FeatureDaemon(mode='feature_error') as daemon:
            code, text = features.revert(PANE, TURN)
        self.assertEqual(code, 409)
        self.assertNotIn('sensitive', text)
        self.assertEqual(len(daemon.writes), 1)

    def test_revert_returns_untruncated_original_text_and_label(self):
        """列表 label 是 [:200] 截断的，回填必须用未截断原文，否则网页定位不到、输入框被截断。"""
        with FeatureDaemon() as daemon:
            daemon.turns = [dict(id=TURN, status='completed', startedAt=1,
                                 items=[{'type': 'userMessage', 'content': [{'text': '长' * 300}]}])]
            code, body = features.revert(PANE, TURN)
        self.assertEqual(code, 202)
        self.assertEqual(body['label'], features.RESTORE_LABEL)
        self.assertEqual(body['id'], TURN)
        self.assertEqual(body['text'], '长' * 300)  # 来自 _turn_text（不截断）而不是列表 label
        self.assertEqual(features._turn_text({'id': 'x', 'status': 'completed', 'items': [
            {'type': 'userMessage', 'content': [{'text': '长' * 300}]}]}), '长' * 300)
        self.assertEqual(features._turn_label({'id': 'x', 'status': 'completed', 'items': [
            {'type': 'userMessage', 'content': [{'text': '长' * 300}]}]}), '长' * 200)

    def test_plan_uses_server_preset_and_preserves_the_existing_model_and_effort(self):
        with FeatureDaemon() as daemon:
            self.assertEqual(features.set_collaboration(PANE, 'plan')[0], 202)
        self.assertEqual(daemon.writes[0]['params'], dict(threadId=SID, collaborationMode=dict(
            mode='plan', settings=dict(model='existing-model', reasoning_effort='high', developer_instructions=None))))

    def test_missing_preset_or_model_does_not_guess_or_write(self):
        for meta, mode in [(dict(META, model=None), 'ok'), (META, 'no_modes')]:
            with self.subTest(meta=meta, mode=mode), FeatureDaemon(meta, mode) as daemon:
                self.assertIn(features.set_collaboration(PANE, 'plan')[0], (403, 409))
            self.assertFalse(daemon.writes)

    def test_revert_ack_for_another_thread_is_unknown_not_success(self):
        with FeatureDaemon(mode='wrong_revert_ack') as daemon:
            self.assertEqual(features.revert(PANE, TURN)[0], 504)
        self.assertEqual(len(daemon.writes), 1)

    def test_invalid_live_state_is_refused_before_write(self):
        with FeatureDaemon(dict(META, status=['malformed'])) as daemon:
            self.assertEqual(features.set_mode(PANE, ':read-only')[0], 409)
        self.assertFalse(daemon.writes)


if __name__ == '__main__':
    unittest.main()
