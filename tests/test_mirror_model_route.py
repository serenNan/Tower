"""POST /s/<pane>/model 的接口保护：Host / Origin / CSRF 令牌、体形状，和 /key、/say 一样；通过后才交 mirror_model_switch。"""
import json
import unittest
from unittest import mock

from tests import test_mirror_remote as R
import tower_app.features.web.chat.mirror_model_switch as sw
from tests import claude_models_env as cenv

setUpModule = cenv.module()

PANE = {"id": "w1:p1", "agent": "claude", "status": "空闲", "name": "一号"}
PI = {"id": "w1:p2", "agent": "pi", "status": "空闲", "name": "二号"}


class TestModelPost(R.TestPost):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(R.srv.sess, "sessions", return_value=[("一号", [PANE, PI])])
        p.start()
        self.addCleanup(p.stop)
        self.herdr = mock.Mock(return_value=True)
        for name, new in (("_herdr", self.herdr), ("_box", mock.Mock(side_effect=AssertionError("不该走到这里")))):
            q = mock.patch.object(sw, name, new)
            q.start()
            self.addCleanup(q.stop)
        self.m = "/s/w1%3Ap1/model"

    def test_ok_goes_to_switch_with_pane_body_and_refresh(self):
        with mock.patch.object(sw, "switch", return_value=(200, json.dumps({"ok": True}))) as s:
            code, body = self.post(self.m, '{"model": "sonnet"}')
        self.assertEqual((code, json.loads(body)), (200, {"ok": True}))
        pane, req, refresh = s.call_args[0]
        self.assertEqual((pane["id"], req), ("w1:p1", {"model": "sonnet"}))
        self.assertEqual(refresh()["id"], "w1:p1")
        self.assertEqual(self.last_hdr["Content-Type"].split(";")[0], "application/json")

    def test_failure_is_plain_text(self):
        with mock.patch.object(sw, "switch", return_value=(409, "会话在忙，等这步跑完")):
            code, body = self.post(self.m, '{"effort": "low"}')
        self.assertEqual((code, body), (409, "会话在忙，等这步跑完"))
        self.assertTrue(self.last_hdr["Content-Type"].startswith("text/plain"))

    def test_guards_before_switch(self):
        with mock.patch.object(sw, "switch") as s:
            self.assertEqual(self.post(self.m, '{"model": "opus"}', token=None)[0], 403)
            self.assertEqual(self.post(self.m, '{"model": "opus"}', origin="http://evil.com")[0], 403)
            self.assertEqual(self.post(self.m, '{"model": "opus"}', origin=None)[0], 403)
            self.assertEqual(self.post(self.m, '{"model": "opus"}', token="bad")[0], 403)
            self.assertEqual(self.post(self.m, '{"model": "opus"}', Host="evil.com")[0], 404)
            self.assertEqual(self.post("/s/..%2f/model", '{"model": "opus"}')[0], 404)
        s.assert_not_called()

    def test_oversize_or_garbled_body_never_reaches_switch(self):
        with mock.patch.object(sw, "switch", return_value=(400, "bad request")) as s:
            self.assertEqual(self.post(self.m, '{"model": "opus"', )[0], 400)
            self.assertEqual(self.post(self.m, '{"model": "opus", "pad": "' + "x" * 300 + '"}')[0], 400)
        for call in s.call_args_list:
            self.assertIsNone(call[0][1])

    def test_bad_values_rejected_by_real_switch_without_touching_terminal(self):
        for body in ('{"model": "opus; /exit"}', '{"model": "claude-opus-5-5"}', '{"effort": "auto"}', '{"model": "opus", "effort": "low"}', '[]', '{}'):
            self.assertEqual(self.post(self.m, body)[0], 400, body)
        self.herdr.assert_not_called()

    def test_unknown_pane_and_unsupported_runtime(self):
        self.assertEqual(self.post("/s/w9%3Ap9/model", '{"model": "opus"}')[0], 404)
        code, msg = self.post("/s/w1%3Ap2/model", '{"model": "opus"}')
        self.assertEqual(code, 403)
        self.assertIn("不支持", msg)
        self.herdr.assert_not_called()

    def test_running_pane_goes_straight_to_the_terminal(self):
        """在跑：不排队，直接去终端切。"""
        sw.pending.reset()
        self.addCleanup(sw.pending.reset)
        busy = dict(PANE, status="在跑", sid="s-1")
        with mock.patch.object(R.srv.sess, "sessions", return_value=[("一号", [busy])]), \
                mock.patch.object(sw, "_run", return_value=(200, json.dumps({"ok": True}))) as run:
            code, msg = self.post(self.m, '{"model": "opus"}')
        self.assertEqual((code, json.loads(msg)), (200, {"ok": True}))
        self.assertEqual((run.call_args[0][0]["id"], run.call_args[0][1:]), ("w1:p1", ("claude", "model", "opus")))
        self.assertIsNone(sw.pending.snapshot(busy))

    def test_default_pane_lookup_keeps_no_arg_sessions_contract(self):
        """默认查 pane 必须仍调无参 `sessions()`：Bark/remote/git 各路的桩都是无参 lambda，传位置参就 TypeError。"""
        seen = []

        def conv(*a):
            seen.append(a)
            return [("一号", [dict(PANE)])]

        with mock.patch.object(R.srv.sess, "sessions", conv), \
                mock.patch.object(sw, "switch", return_value=(200, json.dumps({"ok": True}))):
            self.assertEqual(self.post(self.m, '{"model": "sonnet"}')[0], 200)
        self.assertEqual(seen[0], ())  # 第一次就是路由的默认查 pane，不带任何参数

    def test_switch_gets_a_force_refresh_that_bypasses_the_2s_cache(self):
        """路由交给 switch 的 refresh 必须走 force：切换前复核不能吃 2 秒发现缓存。"""
        with mock.patch.object(R.srv.sess, "sessions", return_value=[("一号", [dict(PANE, sid='s-1')])]) as sess, \
                mock.patch.object(sw, "switch", return_value=(200, json.dumps({"ok": True}))) as s:
            self.post(self.m, '{"model": "sonnet"}')
            pane_arg, _, refresh = s.call_args[0]
            self.assertEqual(pane_arg["id"], "w1:p1")  # 交出去的还是点名的那个 pane
            refresh()
        self.assertIs(sess.call_args.kwargs.get("force"), True)  # 最后一次是 force，走 kwargs 而非位置参数

    def test_cancel_pending_route(self):
        sw.pending.reset()
        self.addCleanup(sw.pending.reset)
        busy = dict(PANE, status="在跑", sid="s-1")
        with mock.patch.object(R.srv.sess, "sessions", return_value=[("一号", [busy])]):
            sw.pending.put(busy, "model", "opus")
            code, body = self.post("/s/w1%3Ap1/modelcancel", "{}")
            self.assertEqual(code, 200)
            self.assertTrue(json.loads(body)["cancelled"])
            self.assertEqual(self.post("/s/w1%3Ap1/modelcancel", "{}")[0], 409)  # 没得撤
            self.assertEqual(self.post("/s/w1%3Ap1/modelcancel", '{"x": 1}')[0], 400)
        self.herdr.assert_not_called()

    def test_menu_is_read_fresh_on_each_get(self):
        """点开菜单时取的候选：新版本上架后不重启、不刷新页面就能看到。"""
        import http.client
        import os

        def labels():
            c = http.client.HTTPConnection(self.host, timeout=5)
            self.addCleanup(c.close)
            c.request("GET", "/models")
            r = c.getresponse()
            self.assertEqual(r.status, 200)
            return [m["label"] for m in json.loads(r.read())["claude"]["models"]]
        self.assertEqual(labels()[0], "Opus 5.5")
        self.addCleanup(cenv.write, os.environ["TOWER_CLAUDE_DIR"], cenv.OLD)
        cenv.write(os.environ["TOWER_CLAUDE_DIR"], [*cenv.OLD, "claude-opus-5-7"])
        self.assertEqual(labels()[0], "Opus 5.7")

    def test_get_not_allowed(self):
        import http.client
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request("GET", self.m)
        r = c.getresponse()
        self.assertNotEqual(r.status, 200)
        c.close()


if __name__ == "__main__":
    unittest.main()
