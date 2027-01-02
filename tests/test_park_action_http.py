"""新增修改路由复用真实 Handler 的 Host/Origin/CSRF 守卫。"""
from unittest.mock import patch
from tests.feature_file import needs
from tests.test_park_http import Base, PARK_ID


class ActionHTTPTest(Base):
    def test_actions_require_csrf_origin_and_explicit_confirmation(self):
        for action in ('delete', 'confirm'):
            path = f'/parking/{PARK_ID}/{action}'
            self.assertEqual(self.post(path, tok=False)[0], 403)
            self.assertEqual(self.req('POST', path, {'confirm': True}, Origin='http://evil',
                                     **{'X-Board-Token': self.tok})[0], 403)
            self.assertEqual(self.post(path, {'confirm': False})[0], 400)

    def test_handler_dispatches_to_delete(self):
        with patch('tower_plugins.parking.park_delete.delete', return_value={'verdict': 'ok'}) as remove:
            self.assertEqual(self.post(f'/parking/{PARK_ID}/delete')[0], 200)
            remove.assert_called_once_with(PARK_ID)

    @needs('issues')
    def test_extracted_router_retains_issue_seen_dispatch(self):
        with patch('tower_plugins.issues.mirror_issues.post_data', return_value=(200, '{}')) as seen:
            self.assertEqual(self.post('/issues/seen')[0], 200)
            seen.assert_called_once()
