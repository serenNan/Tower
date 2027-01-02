"""新建入口继承中央HTTP安全校验，所有创建操作mock。"""
import http.client
import json
from unittest import mock

from tests import test_mirror_server as T


class LaunchRoutes(T.Base):
    def setUp(self):
        super().setUp()
        self.api = T.srv.new_session
        self.enterContext(mock.patch.object(self.api, 'options', return_value=(200, '{"locations":[]}')))
        self.enterContext(mock.patch.object(self.api, 'create', return_value=(201, '{"pane":"w1:p9","message":"已启动"}')))

    def post(self, token=True, origin=True, payload=None):
        conn = http.client.HTTPConnection(self.host, timeout=5)
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['X-Board-Token'] = T.srv.csrf(T.KEY)
        if origin:
            headers['Origin'] = 'http://' + self.host
        conn.request('POST', '/sessions/new', body=json.dumps(payload or {'runtime': 'opencode'}), headers=headers)
        response = conn.getresponse()
        result = response.status, response.read().decode()
        conn.close()
        return result

    def test_options_before_generic_session_route(self):
        code, body, _ = self.req('GET', '/sessions/new/options')
        self.assertEqual((code, json.loads(body)), (200, {'locations': []}))
        self.api.options.assert_called_once_with()

    def test_create_requires_origin_and_csrf(self):
        self.assertEqual(self.post(token=False)[0], 403)
        self.assertEqual(self.post(origin=False)[0], 403)
        self.api.create.assert_not_called()

    def test_valid_creation_delegates_json(self):
        code, body = self.post(payload={'runtime': 'codex'})
        self.assertEqual(code, 201)
        self.assertEqual(json.loads(body)['pane'], 'w1:p9')
        self.api.create.assert_called_once_with({'runtime': 'codex'})

    def test_chinese_prompt_within_character_limit_is_not_rejected_by_byte_limit(self):
        payload = {'runtime': 'opencode', 'prompt': '中' * 3500}
        self.assertEqual(self.post(payload=payload)[0], 201)
        self.api.create.assert_called_once_with(payload)

    def test_removed_status_endpoint_is_not_available(self):
        for query in ('', '?request_id=old'):
            self.assertEqual(self.req('GET', '/sessions/new/status' + query)[0], 404)
        self.api.create.assert_not_called()
