"""关闭会话的后端路由：GET 只回详情、POST 重核后才动作；台账读不到不许当普通线关掉。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'skills/central-hub/scripts'))

import tower_app.features.sessions.closeout.mirror_close_target as ct  # noqa: E402
from tests.park_fake_herdr import FakeHerdrScript  # noqa: E402

PANE = 'w3J:pC1'
OTHER = 'w3J:pC2'
SID = '01a23795-8699-7082-b9b2-752f6b8373b0'
TERM = 'term_6603625c6e2b4f3'
ROW = {'id': 41, 'state': 'running', 'title': '#A 写点东西', 'created': '2026-09-07T19:15',
       'space': 'w3J', 'pane': PANE, 'session': SID}


def _handler():
    """假 handler：只实现 _g_close / _p_close 用到的那几样。"""
    from tower_app.features.web.core.mirror_route_table import get_name, post_target
    import tower_app.features.web.core.mirror_routes_post as post
    import tower_app.features.web.core.mirror_routes_s as mirror_routes_s

    class Fake(mirror_routes_s.SessRoutes):
        def __init__(self, body=None):
            self.got, self._body = None, body

        def reply(self, code, data, ctype='text/html; charset=utf-8', extra=(), csp=None):
            # 真 Handler.reply 只会 data.encode()（或直接当 bytes 写 socket）：给 dict 会在响应中途炸，
            # 浏览器侧看到的是 IncompleteRead。这里照它的合同卡死，别再让 payload 裸着进去。
            if not isinstance(data, (str, bytes)):
                raise TypeError(f'reply 只接受 str/bytes，收到 {type(data).__name__}')
            self.got = {'code': code, 'data': data, 'ctype': ctype,
                        'length': len(data.encode() if isinstance(data, str) else data)}

        def _json(self, limit):
            return self._body

    Fake.get_name, Fake.post_target = staticmethod(get_name), staticmethod(post_target)
    return Fake


class RouteTest(unittest.TestCase):
    def setUp(self):
        ct.reset()
        tmp = tempfile.TemporaryDirectory()
        self.enterContext(tmp)
        self.tmp = Path(tmp.name)
        self.state = self.tmp / 'herdr.json'
        self.state.write_text(json.dumps({'panes': [
            {'pane_id': PANE, 'agent': 'claude', 'cwd': str(self.tmp),
             'agent_session': {'value': SID}, 'terminal_id': TERM},
            {'pane_id': OTHER, 'agent': 'claude', 'cwd': str(self.tmp),
             'agent_session': {'value': 'other'}, 'terminal_id': 'term-other'}]}), encoding='utf-8')
        self.herdr = FakeHerdrScript(self.tmp / 'herdr', self.state)
        self.enterContext(mock.patch.dict(os.environ, {'HERDR_BIN_PATH': str(self.herdr.path),
                                                       'FAKE_HERDR_STATE': str(self.state),
                                                       'HERDR_PANE_ID': 'w3J:pSELF'}))
        self.enterContext(mock.patch.object(ct, '_snapshot', side_effect=lambda: [('TEMP', self.panes())]))
        self.enterContext(mock.patch('tower_app.features.web.chat.mirror_sessions.sessions', side_effect=lambda *a, **k: [('TEMP', self.panes())]))
        self.rows = []
        self.enterContext(mock.patch.object(ct, 'ledger_rows', side_effect=lambda: list(self.rows)))
        self.enterContext(mock.patch('tower_app.features.web.chat.mirror_sessions.send', return_value=(202, {})))
        self.Fake = _handler()

    def panes(self):
        return [{'id': PANE, 'name': '普通会话', 'sid': SID, 'terminal_id': TERM, 'agent': 'claude'},
                {'id': OTHER, 'name': '另一个', 'sid': 'other', 'terminal_id': 'term-other', 'agent': 'claude'}]

    def get(self, path):
        h = self.Fake()
        h._g_close(path, 'tok')
        return h.got

    def post(self, path, body):
        from tower_app.features.web.core import mirror_route_table as routes
        h = self.Fake(body)
        name, m = routes.post_target(path)  # 用真路由正则解析，别在测试里另写一份
        self.assertEqual(name, '_p_close')
        getattr(h, name)(path, m)
        return h.got

    def test_get_returns_identity_but_not_terminal(self):
        got = self.get(f'/s/{PANE}/close')
        self.assertEqual(got['code'], 200)
        body = json.loads(got['data'])
        self.assertEqual((body['ok'], body['kind'], body['sid']), (True, 'ordinary', SID))
        self.assertNotIn('terminal_id', body)  # 终端号只在关前复核用

    def test_get_task_requires_ledger_identity(self):
        self.rows = [ROW]
        body = json.loads(self.get(f'/s/{PANE}/close')['data'])
        self.assertEqual((body['kind'], body['task_id'], body['created']), ('task', '41', '2026-09-07T19:15'))

    def test_get_refuses_when_ledger_unreadable(self):
        self.enterContext(mock.patch.object(ct, 'ledger_rows', side_effect=OSError('gone')))
        got = self.get(f'/s/{PANE}/close')
        self.assertEqual(got['code'], 409)
        body = json.loads(got['data'])
        self.assertFalse(body['ok'])
        self.assertIn('台账读不到', body['reason'])

    def test_get_bad_path_404(self):
        self.assertEqual(self.get('/s/x/closex')['code'], 404)

    def test_post_closes_only_after_identity_recheck(self):
        cur = json.loads(self.get(f'/s/{PANE}/close')['data'])
        body = {k: cur[k] for k in ct.BODY_KEYS}
        got = self.post(f'/s/{PANE}/close', body)
        self.assertEqual(got['code'], 200, got['data'])
        self.assertEqual(json.loads(got['data'])['closed'], True)
        self.assertIn(OTHER, {p['pane_id'] for p in self.herdr.panes()})

    def test_post_stale_identity_refused(self):
        body = {'kind': 'ordinary', 'pane': PANE, 'sid': '0' * 36, 'task_id': '', 'created': ''}
        got = self.post(f'/s/{PANE}/close', body)
        self.assertEqual(got['code'], 409)
        self.assertIn(PANE, {p['pane_id'] for p in self.herdr.panes()})

    def test_post_response_is_serialized_json(self):
        """回归：_p_close 若把 execute 的 dict 直接交给 reply，真 HTTP 会写坏 body（IncompleteRead）。"""
        cur = json.loads(self.get(f'/s/{PANE}/close')['data'])
        got = self.post(f'/s/{PANE}/close', {k: cur[k] for k in ct.BODY_KEYS})
        self.assertIsInstance(got['data'], str)
        self.assertEqual(got['ctype'], 'application/json')
        self.assertEqual(got['length'], len(got['data'].encode()))  # Content-Length 对得上
        self.assertEqual(json.loads(got['data'])['kind'], 'ordinary')

    def test_post_refusal_is_also_serialized(self):
        got = self.post(f'/s/{PANE}/close', {'pane': PANE})
        self.assertIsInstance(got['data'], str)
        self.assertEqual(json.loads(got['data'])['ok'], False)

    def test_get_refusal_is_serialized(self):
        self.enterContext(mock.patch.object(ct, 'ledger_rows', side_effect=OSError('gone')))
        got = self.get(f'/s/{PANE}/close')
        self.assertIsInstance(got['data'], str)
        self.assertEqual(json.loads(got['data'])['ok'], False)

    def test_post_bad_body_400(self):
        self.assertEqual(self.post(f'/s/{PANE}/close', {'pane': PANE})['code'], 400)
        self.assertEqual(self.post(f'/s/{PANE}/close', None)['code'], 400)

    def test_routes_registered_ahead_of_session_catchall(self):
        from tower_app.features.web.core.mirror_route_table import get_name, post_target
        self.assertEqual(get_name(f'/s/{PANE}/close'), '_g_close')
        self.assertEqual(get_name(f'/s/{PANE}'), '_g_session')
        self.assertEqual(post_target(f'/s/{PANE}/close')[0], '_p_close')
        self.assertEqual(post_target(f'/s/{PANE}/send')[0], '_p_say')


if __name__ == '__main__':
    unittest.main()
