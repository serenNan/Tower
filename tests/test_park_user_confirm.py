import json
from unittest.mock import patch
from tests.park_self_fixture import SelfFixture, ps, PARK_ID, GEN
import tower_plugins.parking.park_route as park_route
import tower_plugins.parking.mirror_park_state as state


class UserConfirmTest(SelfFixture):
    def test_route_no_parent_but_db_failure_not_user(self):
        with patch.object(park_route, '_rows', return_value=[]):
            got = park_route.resolve(pane='w3J:p1', session='sess-1', numberless=True)
            self.assertEqual(got.get('approval_kind'), 'user')
        with patch.object(park_route, '_rows', return_value=None):
            got = park_route.resolve(pane='w3J:p1', session='sess-1')
            self.assertEqual(got['verdict'], 'refuse')
            self.assertNotEqual(got.get('approval_kind'), 'user')

    def test_user_confirmation_binds_hash_and_kind(self):
        import tower_plugins.parking.park_confirmation as confirm
        self.meta['approval_kind'] = 'user'
        self.meta['origin']['parent_session'] = ''
        ps.write(self.meta, '未提交')
        self.submit()
        digest = ps.read_job(PARK_ID)['doc']['body_sha256']
        self.assertEqual(confirm.confirm(PARK_ID, GEN, digest, user=True)['verdict'], 'ok')
        self.assertEqual(ps.read_job(PARK_ID)['confirmation']['kind'], 'user')

    def test_only_user_record_can_use_page_button_and_api(self):
        import tower_plugins.parking.mirror_park_page as page
        import tower_plugins.parking.mirror_park_actions as actions
        self.submit()
        row = {'park_id': PARK_ID, 'status': 'awaiting_manager', 'approval_kind': 'manager'}
        self.assertNotIn('data-pk-confirm', page.fragment([row]))
        row.update(approval_kind='user', generation=GEN, body_sha256='hash', can_confirm=True)
        self.assertIn('data-pk-confirm', page.fragment([row]))
        self.assertEqual(actions.confirm_user(PARK_ID, {'confirm': True, 'generation': GEN, 'body_sha256': 'hash'})[0], 409)

    def test_no_parent_is_not_blocking_only_when_route_verified(self):
        record = {'model': 'opus', 'effort': 'medium', 'approval_kind': 'user'}
        self.assertEqual(state._blocking(record), '')
        record['parent_reason'] = '数据库读取失败'
        self.assertTrue(state._blocking(record))

    def test_parent_conflict_and_offline_are_not_eligible(self):
        def rows(sql, args=()):
            if 'agent_parents ' in sql:
                return [{'parent_session': 'registered'}]
            return [{'parent_anchor': json.dumps({'pane': 'w3J:p9'}), 'invalid_reason': 'conflict'}]
        with patch.object(park_route, '_rows', side_effect=rows):
            result = park_route.resolve(pane='w3J:p1', session='sess-1', peers=[{'pane': 'w3J:p0', 'session_id': 'registered'}])
            self.assertEqual(result['verdict'], 'refuse')
        with patch.object(park_route, '_rows', side_effect=lambda sql, args=(): [{'parent_session': 'registered'}] if 'agent_parents ' in sql else []):
            result = park_route.resolve(pane='w3J:p1', session='sess-1', peers=[])
            self.assertEqual(result['verdict'], 'refuse')

    def test_user_has_retry_after_closed_release_failure_or_restart(self):
        import tower_plugins.parking.park_service as park_service
        self.meta['approval_kind'] = 'user'
        self.meta['origin']['parent_session'] = ''
        ps.write(self.meta, '正文')
        self.submit()
        for status in ('closing', 'interrupted'):
            job = ps.read_job(PARK_ID)
            job.update(status=status, stage='release', closed=True, prepared=True,
                       confirmation={'kind': 'user', 'by': 'user', 'generation': GEN,
                           'body_sha256': job['doc']['body_sha256']})
            ps.write_job(PARK_ID, job)
            self.assertTrue(park_service._safe(self.meta)['can_confirm'], status)

    def test_awaiting_close_user_reconfirms_same_generation_and_hash(self):
        import tower_plugins.parking.mirror_park_actions as actions
        import tower_plugins.parking.mirror_park_page as page
        import tower_plugins.parking.park_confirmation as park_confirmation
        import tower_plugins.parking.park_service as park_service
        self.meta['approval_kind'] = 'user'
        self.meta['origin']['parent_session'] = ''
        ps.write(self.meta, '正文')
        self.submit()
        digest = ps.read_job(PARK_ID)['doc']['body_sha256']
        park_confirmation.confirm(PARK_ID, GEN, digest, user=True)
        job = ps.read_job(PARK_ID)
        job.update(status='awaiting_close', stage='close_verified', closed=False)
        ps.write_job(PARK_ID, job)
        row = park_service.status_of(PARK_ID)
        html = page.fragment([row])
        self.assertIn('重新确认关闭', html)
        self.assertIn(f'data-generation="{GEN}"', html)
        self.assertIn(f'data-body-sha256="{digest}"', html)
        with patch('tower_plugins.parking.mirror_park_actions._continue') as retry:
            payload = {'confirm': True, 'generation': GEN, 'body_sha256': digest}
            self.assertEqual(actions.confirm_user(PARK_ID, dict(payload, generation='stale'))[0], 409)
            retry.assert_not_called()
            self.assertEqual(actions.confirm_user(PARK_ID, payload)[0], 202)
            retry.assert_called_once_with(PARK_ID)

    def test_awaiting_close_manager_gets_bound_command_without_user_button(self):
        import html
        import shlex
        import tower_plugins.parking.mirror_park_page as page
        import tower_plugins.parking.park_service as park_service
        from tower_plugins.parking.park_submit import continue_command
        self.submit()
        job = ps.read_job(PARK_ID)
        digest = job['doc']['body_sha256']
        job.update(status='awaiting_close', stage='close_verified', closed=False)
        ps.write_job(PARK_ID, job)
        row = park_service.status_of(PARK_ID)
        markup = page.fragment([row])
        self.assertIn('请上级重新执行', markup)
        self.assertIn(continue_command(PARK_ID, GEN, digest), html.unescape(markup))
        self.assertNotIn('data-pk-confirm', markup)
        tokens = shlex.split(row['continue_command'])
        self.assertEqual(tokens[-4:], ['--generation', GEN, '--body-sha256', digest])
        hostile = page.fragment([dict(row, continue_command='<img src=x onerror=alert(1)>')])
        self.assertNotIn('<img src=x', hostile)
        self.assertIn('&lt;img', hostile)

    def _user_payload_with_old_confirmation(self):
        import tower_plugins.parking.park_confirmation as park_confirmation
        self.meta['approval_kind'] = 'user'
        self.meta['origin']['parent_session'] = ''
        ps.write(self.meta, '真实交接正文')
        self.submit()
        digest = ps.read_job(PARK_ID)['doc']['body_sha256']
        self.assertEqual(park_confirmation.confirm(PARK_ID, GEN, digest, user=True)['verdict'], 'ok')
        return {'confirm': True, 'generation': GEN, 'body_sha256': digest}

    def test_confirm_user_rejects_terminal_and_active_jobs_without_mutation(self):
        import tower_plugins.parking.mirror_park_actions as actions
        payload = self._user_payload_with_old_confirmation()
        original = ps.read_job(PARK_ID)
        cases = [(status, False, False, 'user') for status in
                 ('parked', 'restored', 'released', 'running', 'confirming', 'draft', 'unknown',
                  'closing', 'interrupted')]
        cases += [('closing', True, True, 'user'), ('interrupted', True, True, 'user'),
                  ('awaiting_manager', False, False, 'manager')]
        for status, closed, released, waiting in cases:
            with self.subTest(status=status, closed=closed, released=released, waiting=waiting):
                ps.write_job(PARK_ID, dict(original, status=status, closed=closed,
                                          released=released, waiting_for=waiting))
                before_job = ps.job_path(PARK_ID).read_bytes()
                before_doc = ps.load(PARK_ID)[2].read_bytes()
                with patch('tower_plugins.parking.mirror_park_actions._continue') as retry:
                    self.assertEqual(actions.confirm_user(PARK_ID, payload)[0], 409)
                    retry.assert_not_called()
                self.assertEqual(ps.job_path(PARK_ID).read_bytes(), before_job)
                self.assertEqual(ps.load(PARK_ID)[2].read_bytes(), before_doc)

    def test_confirm_user_preserves_first_confirmation_and_valid_retries(self):
        import tower_plugins.parking.mirror_park_actions as actions
        payload = self._user_payload_with_old_confirmation()
        original = ps.read_job(PARK_ID)
        for status, closed in [('awaiting_manager', False), ('awaiting_user', False),
                               ('awaiting_close', False), ('failed', False),
                               ('closing', True), ('interrupted', True)]:
            with self.subTest(status=status):
                job = dict(original, status=status, closed=closed, released=False)
                if status == 'awaiting_manager':
                    job.pop('confirmation')  # 真实submit的首次确认，不能要求已有回执。
                ps.write_job(PARK_ID, job)
                with patch('tower_plugins.parking.mirror_park_actions._continue') as retry:
                    self.assertEqual(actions.confirm_user(PARK_ID, payload)[0], 202)
                    retry.assert_called_once_with(PARK_ID)
                self.assertEqual(ps.read_job(PARK_ID)['status'], 'confirming')
