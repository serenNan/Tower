"""预览闸：TOWER_PREVIEW=1 时只放行 /ledger/title，其余既有 POST 一律拒；正式模式行为不变。"""
import io
import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.test_mirror_server import srv

import tower_app.features.web.core.mirror_preview as preview


def _handler(path, body=None, token="tok", origin="http://h", host="h"):
    raw = json.dumps(body if body is not None else {"pane": "w1:p1"}).encode()
    h = object.__new__(srv.Handler)
    h.command, h.path = "POST", path
    h.headers = {"Host": host, "Origin": origin, "Content-Length": str(len(raw)), "X-Board-Token": token}
    h.server = SimpleNamespace(hosts={"h"})
    h.client_address = ("1.2.3.4", 1)
    h.rfile = io.BytesIO(raw)
    h.reply = mock.Mock()
    return h


class TestFlag(unittest.TestCase):
    def test_only_literal_one_enables(self):
        for value, want in (("1", True), ("true", True), ("0", False), ("", False), (None, False), ("yes", False)):
            with self.subTest(value=value), mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("TOWER_PREVIEW", None)
                if value is not None:
                    os.environ["TOWER_PREVIEW"] = value
                self.assertEqual(preview.active(), want)

    def test_whitelist_only_ledger_title(self):
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1", "TOWER_TASKS_FILE": "/tmp/x.json"}):
            self.assertTrue(preview.post_allowed("/ledger/title"))
            for path in ("/open", "/pins", "/pins/order", "/s/w1:p1/send", "/sessions/new", "/focus", "/annot", "/todo"):
                with self.subTest(path=path):
                    self.assertFalse(preview.post_allowed(path))


class TestTickOptIn(unittest.TestCase):
    def test_tick_only_when_both_files_are_isolated(self):
        path, isolated = "/s/w3J%3Ap1/aw-done", {"TOWER_AW_DONE": "/tmp/a.json", "TOWER_BOARD_STATUS_DIR": "/tmp/b"}
        for env, allowed in ((isolated, True), ({"TOWER_AW_DONE": "/tmp/a.json"}, False), ({}, False)):
            with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"} | env):
                for name in set(isolated) - set(env):
                    os.environ.pop(name, None)
                self.assertIs(preview.post_allowed(path), allowed, env)


class TestSendDryRunOptIn(unittest.TestCase):
    """演练「回车直发」才放开 /s/<pane>/send，且只回 202 不写终端；不显式开就照旧全拒。"""

    def test_send_blocked_by_default(self):
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"}):
            os.environ.pop("TOWER_PREVIEW_SEND", None)
            self.assertFalse(preview.post_allowed("/s/w1:p1/send"))
            self.assertFalse(preview.send_dryrun())

    def test_send_allowed_only_with_opt_in_and_only_send_route(self):
        env = {"TOWER_PREVIEW": "1", "TOWER_PREVIEW_SEND": "1"}
        with mock.patch.dict(os.environ, env):
            self.assertTrue(preview.post_allowed("/s/w1:p1/send"))
            self.assertTrue(preview.post_allowed("/s/w1%3Ap1/send"))
            for path in ("/s/w1:p1/choose", "/s/w1:p1/park", "/s/w1:p1/upload", "/s/w1:p1/key", "/open", "/sessions/new", "/todo"):
                with self.subTest(path=path):
                    self.assertFalse(preview.post_allowed(path))
            self.assertFalse(preview.starts_background_workers())  # 后台外发线程照旧不起

    def test_opt_in_does_not_leak_into_production_mode(self):
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW_SEND": "1"}):
            os.environ.pop("TOWER_PREVIEW", None)
            self.assertFalse(preview.send_dryrun())
            self.assertTrue(preview.post_allowed("/s/w1:p1/send"))

    def test_real_send_mode_allows_live_send_and_blocks_other_writes(self):
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1", "TOWER_PREVIEW_SEND": "real"}):
            self.assertTrue(preview.send_live())
            self.assertFalse(preview.send_dryrun())
            for path in ("/s/w1:p1/send", "/s/w1%3Ap1/stop", "/s/w1:p1/undo", "/s/w1:p1/send-dismiss"):
                self.assertTrue(preview.post_allowed(path), path)
            for path in ("/todo", "/open", "/sessions/new", "/s/w1:p1/park"):
                self.assertFalse(preview.post_allowed(path), path)
            self.assertFalse(preview.starts_background_workers())


class TestGate(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"})
        p.start()
        self.addCleanup(p.stop)

    def test_blocked_copy_without_opt_in_does_not_mention_dry_run(self):
        with mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1"}):
            os.environ.pop("TOWER_PREVIEW_SEND", None)
            h = _handler("/s/w1%3Ap1/send", token=srv.csrf("k"))
            with mock.patch.object(srv, "read_key", return_value="k"):
                h.do_POST()
            self.assertEqual(h.reply.call_args.args[0], 403)
            self.assertNotIn("演练发送", h.reply.call_args.args[1])

    def test_preview_blocks_real_actions(self):
        cases = ["/open", "/pins", f"/s/{'w1%3Ap1'}/send", "/sessions/new", "/focus"]
        for path in cases:
            with self.subTest(path=path), mock.patch.object(srv.mirror_open, "handle") as opened, \
                    mock.patch.object(srv.remote, "forward") as fwd, mock.patch.object(srv.new_session, "post") as newp:
                h = _handler(path, token=srv.csrf("k"))
                with mock.patch.object(srv, "read_key", return_value="k"):
                    h.do_POST()
                self.assertEqual(h.reply.call_args.args[0], 403)
                self.assertFalse(opened.called or fwd.called or newp.called)

    def test_preview_allows_ledger_title(self):
        h = _handler("/ledger/title", body={"id": "3", "pane": "p", "created": "c", "title": "t"}, token=srv.csrf("k"))
        with mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": "/tmp/x.json"}), mock.patch.object(srv, "read_key", return_value="k"), \
                mock.patch("tower_plugins.hub.web_ledger.mirror_ledger_title_api.post", return_value=(200, "{}")) as post:
            h.do_POST()
        self.assertTrue(post.called)
        self.assertEqual(h.reply.call_args.args[0], 200)

    def test_preview_startup_skips_side_effect_threads(self):
        self.assertFalse(preview.starts_background_workers())


class TestSendDryRunHandler(unittest.TestCase):
    """预览演练发送：走真 do_POST，照常校验令牌/请求体，但只回 202、不碰会话。"""

    def setUp(self):
        p = mock.patch.dict(os.environ, {"TOWER_PREVIEW": "1", "TOWER_PREVIEW_SEND": "1"})
        p.start()
        self.addCleanup(p.stop)

    def _post(self, path="/s/w1%3Ap1/send", body=None, token="k"):
        h = _handler(path, body=body if body is not None else {"text": "批复"}, token=token)
        with mock.patch.object(srv, "read_key", return_value="k"), \
                mock.patch("tower_app.features.web.chat.mirror_send_receipts.dispatch") as disp, \
                mock.patch("tower_app.features.web.chat.mirror_act.stop") as stop:
            h.do_POST()
        self.assertFalse(disp.called or stop.called)  # 一个字都没写终端
        return h

    def test_dry_run_returns_202_without_touching_the_pane(self):
        h = self._post(token=srv.csrf("k"))
        self.assertEqual(h.reply.call_args.args[0], 202)
        self.assertEqual(h.reply.call_args.args[3], [("X-Send-State", "delivered"), ("X-Send-Id", "")])

    def test_dry_run_still_checks_token_and_body(self):
        self.assertEqual(self._post(token="bad").reply.call_args.args[0], 403)
        self.assertEqual(self._post(token=srv.csrf("k"), body={"nope": 1}).reply.call_args.args[0], 400)

    def test_other_actions_stay_blocked(self):
        for path in ("/s/w1%3Ap1/choose", "/s/w1%3Ap1/upload", "/open", "/sessions/new"):
            with self.subTest(path=path):
                h = _handler(path, token=srv.csrf("k"))
                with mock.patch.object(srv, "read_key", return_value="k"):
                    h.do_POST()
                self.assertEqual(h.reply.call_args.args[0], 403)
                self.assertIn("演练发送", h.reply.call_args.args[1])  # 开了演练就别再说「只放行台账标题」，免得误导


class TestProductionUnchanged(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {"TOWER_PREVIEW": ""})
        p.start()
        self.addCleanup(p.stop)

    def test_production_allows_existing_posts(self):
        self.assertTrue(preview.starts_background_workers())
        h = _handler("/open", token=srv.csrf("k"))
        with mock.patch.object(srv, "read_key", return_value="k"), \
                mock.patch.object(srv.mirror_open, "handle", return_value=(200, "ok")) as opened:
            h.do_POST()
        self.assertTrue(opened.called)


if __name__ == "__main__":
    unittest.main()
