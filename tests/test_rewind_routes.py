"""POST /s/<pane>/rewind 的白名单：按 runtime 分派到 rewind_adapters，请求体形状向后兼容。"""
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))

import tower_app.features.web.core.mirror_routes_s as routes


class Handler(routes.SessRoutes):
    def __init__(self, body):
        self.body = body.encode()
        self.headers = {}
        self.rfile = io.BytesIO(self.body)
        self.out = None

    def _json(self, n):
        import json
        return json.loads(self.body) if self.body else None

    def reply(self, code, body, ctype=None):
        self.out = (code, body)
        return self.out

    def _pane(self, pid, force=False):
        return {"id": pid, "agent": "claude"}


class Say:
    def __init__(self, pid="p1", act="rewind"):
        self.g = (None, pid, act)

    def group(self, n):
        return self.g[n]


def post(body, pid="p1"):
    h = Handler(body)
    with mock.patch.object(routes, "rewind_adapters") as ad:
        for name in ("open_menu", "cancel", "pick", "act"):
            getattr(ad, name).return_value = (200, '{"ok": true}')
        routes.SessRoutes._post_s(h, Say(pid))
    return h, ad


class TestRewindBody(unittest.TestCase):
    def test_edit_checks_fresh_terminal_before_dispatch(self):
        from tower_plugins.ai_codex import rewind_identity as mirror_rewind_identity
        pane = dict(id='p1', sid='session', agent='codex', terminal_id='term')
        body = '{"op":"edit","message":"112233445566","identity":"%s"}' % routes.receipt.identity(pane)
        handler = Handler(body)
        with mock.patch.object(handler, '_pane', side_effect=[pane, pane, dict(pane, sid='other')]), \
                mock.patch.object(mirror_rewind_identity, 'restore', return_value=(409, 'stop')) as restore:
            handler._post_s(Say())
            current, message, refresh = restore.call_args.args
            self.assertEqual((current, message), (pane, '112233445566'))
            self.assertIsNone(refresh())

    def test_edit_rejects_missing_or_untrusted_identity(self):
        for body in ('{"op":"edit","message":"112233445566","identity":"stale"}',
                     '{"op":"edit","message":[],"identity":"x"}',
                     '{"op":"edit","message":"112233445566","identity":"x","text":"override"}'):
            handler, adapter = post(body)
            self.assertIn(handler.out[0], (400, 409))
            adapter.pick.assert_not_called()

    def test_open_and_cancel_carry_no_extra_keys(self):
        for body in ('{"op": "open"}', '{"op": "cancel"}'):
            h, ad = post(body)
            self.assertEqual(h.out[0], 200, body)

    def test_pick_accepts_text_and_id(self):
        h, ad = post('{"op": "pick", "text": "甲"}')
        self.assertEqual(h.out[0], 200)
        ad.pick.assert_called_once_with(mock.ANY, "甲")
        h, ad = post('{"op": "pick", "id": "turn-1"}')
        self.assertEqual(h.out[0], 200)
        ad.pick.assert_called_once_with(mock.ANY, "turn-1")

    def test_act_accepts_n_and_id(self):
        h, ad = post('{"op": "act", "n": 2}')
        self.assertEqual(h.out[0], 200)
        ad.act.assert_called_once_with(mock.ANY, 2)
        h, ad = post('{"op": "act", "id": "turn-1"}')
        self.assertEqual(h.out[0], 200)
        ad.act.assert_called_once_with(mock.ANY, "turn-1")

    def test_malformed_bodies_are_400(self):
        for body in ('{"op": "open", "text": "x"}', '{"op": "pick"}', '{"op": "pick", "text": "a", "id": "b"}',
                     '{"op": "nope"}', '[]', ''):
            h, ad = post(body)
            self.assertEqual(h.out[0], 400, body)

    def test_routes_go_through_adapters_not_claude_module(self):
        h, ad = post('{"op": "open"}')
        ad.open_menu.assert_called_once()
        import tower_plugins.ai_claude.rewind as rw
        with mock.patch.object(rw, "open_menu") as legacy:
            post('{"op": "open"}')
        legacy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
