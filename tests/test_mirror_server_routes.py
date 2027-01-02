"""mirror_server 路由面冻结：GET route 与 POST do_POST 每个路径分发到哪个处理函数、回什么状态码。
拆分 mirror_server.py 前后都要过；处理函数全 mock，不碰网络和 herdr。"""
import contextlib
import io
import json
import unittest

from tests.test_mirror_server import srv

import tower_plugins.docs.mirror_annot_api as _annot_api
import tower_plugins.notify.mirror_bark_api as _bark_api
import tower_plugins.remind.mirror_remind_api as _reminder_api
import tower_plugins.todo.mirror_backlog_ui as _todo_ui
import tower_plugins.docs.mirror_docs_view as _docs_view
import tower_plugins.docs.mirror_live as _live
from tests.feature_file import needs, plugin
_tenant_sites = plugin('company', 'tenant_sites')
import tower_plugins.docs.mirror_seen as _seen
import tower_plugins.parking.mirror_park_api as _park_api
import tower_plugins.parking.mirror_parked as _parked
import tower_plugins.quota.mirror_quota_page as _quota_page
import tower_plugins.hub.dispatch.mirror_quota_roles as _quota_roles
_tasksite = plugin('task_center', 'tasksite')
from tower_app.features.web.core.mirror_csp import CSP_TASK
from types import SimpleNamespace
from unittest import mock


import tower_app.features.web.core.mirror_routes_s as mirror_routes_s

PANE, PID = "w1%3Ap1", "11111111-2222-3333-4444-555555555555"
OK = ("x", "text/html")


def _get_handler():
    h = object.__new__(srv.Handler)
    h.command, h.path, h.headers = "GET", "/", {}
    h.client_address = ("1.2.3.4", 1)
    h.reply = mock.Mock()
    return h


def _case(path, target, ret=None, code=200):
    return path, target, ret, code


GET_CASES = [
    _case("/sessions/new/abc", (srv.new_session, "get"), code=None),  # 处理函数自己回包
    _case("/nav.json", (srv.mirror_nav, "nav_data"), {"badges": {}, "banners": {}}),
    _case("/reminders", (_reminder_api, "get"), "{}"),
    _case("/bark-panes", (_bark_api, "get"), "{}"),
    _case("/desktop-panes", (_bark_api, "get"), "{}"),
    _case("/tenant-sites", (_tenant_sites, "get"), "{}"),
    _case("/mirror/version", None),
    _case("/", None, code=302),
    _case("/b", None, code=302),  # 看板页已下线，旧地址回会话列表
    _case("/b/m", None, code=404),
    _case("/todo", (_todo_ui, "get"), OK),
    _case("/todo/m", (_todo_ui, "get"), OK),
    _case("/task", (_tasksite, "page"), "x"),
    _case("/task/site/", (_tasksite, "fetch"), (200, b"", "text/html", [])),
    _case("/task/site/me", (_tasksite, "fetch"), (200, b"", "text/html", [])),
    _case("/assets/index-AB1.js", (_tasksite, "fetch"), (200, b"", "text/html", [])),
    _case("/favicon.svg", (_tasksite, "fetch"), (200, b"", "text/html", [])),
    _case("/quota", (_quota_page, "page"), "x"),
    _case("/quota/m", (_quota_page, "feed"), {}),
    _case("/manifest.webmanifest", None),
    _case("/apple-touch-icon.png", None),
    _case("/icon-512.png", None),
    _case("/docs", (_docs_view, "get"), OK),
    _case("/docs/r", (_docs_view, "get"), OK),
    _case("/docs/m", (_docs_view, "get"), OK),
    _case("/annot", (_annot_api, "get"), (200, "{}")),
    _case("/parking/m", (_park_api, "get_feed"), code=None),  # 处理函数自己回包
    _case("/parking/abc/status", (_park_api, "get_status"), code=None),  # 处理函数自己回包
    _case("/parking/abc/doc", (_park_api, "get_doc"), code=None),  # 处理函数自己回包
    _case("/s", (srv.sess, "page"), "x"),
    _case("/palette/m", (srv.mirror_palette, "feed"), []),
    _case("/palette/m", (srv.mirror_palette, "feed"), None, 503),
    _case("/t", (srv.timing, "client"), None, 204),
    _case("/s/" + PANE, (mirror_routes_s.SessRoutes, "_get_session"), code=None),  # 处理函数自己回包
    _case("/f/tower/a.html", (srv.docs, "locate"), None, 404),
    _case("/v/tower/a.html", (srv.docs, "locate"), "/x/a.html"),
    _case("/nope/zzz", None, None, 404),
]
GET_CASES = [one for one in GET_CASES if not (one[1] and one[1][0] is None)]   # 没装的功能不考


class TestGetRoutes(unittest.TestCase):
    def test_every_get_path_dispatches(self):
        for path, target, ret, code in GET_CASES:
            with self.subTest(path=path, code=code), mock.patch.object(srv.wait, "params", return_value=(0, 0)), \
                    mock.patch.object(srv.wait, "hold"), mock.patch.object(_live, "probe", return_value="{}"):
                h = _get_handler()
                h.path = path
                with contextlib.ExitStack() as st:
                    m = st.enter_context(mock.patch.object(target[0], target[1], return_value=ret)) if target else None
                    h.route(path, "key")
                if m is not None:
                    m.assert_called_once()
                if code is not None:
                    self.assertEqual(h.reply.call_args.args[0], code)

    def test_csp_and_ctype_of_representative_paths(self):
        cases = {"/s": ("x", srv.CSP_BOARD, None), **({"/task": ("x", CSP_TASK, None)} if _tasksite else {}),
                 "/mirror/version": (None, srv.CSP, "application/json")}
        for path, (ret, csp, ctype) in cases.items():
            with self.subTest(path=path), mock.patch.object(srv.wait, "params", return_value=(0, 0)), mock.patch.object(srv.wait, "hold"):
                h = _get_handler()
                h.path = path
                with mock.patch.object(srv.sess, "page", return_value="x"), \
                        (mock.patch.object(_tasksite, "page", return_value="x") if _tasksite else contextlib.nullcontext()):
                    h.route(path, "key")
                self.assertEqual(h.reply.call_args.kwargs.get("csp", srv.CSP), csp)
                if ctype:
                    self.assertEqual(h.reply.call_args.args[2], ctype)

    def test_pwa_files_cached_one_day(self):
        h = _get_handler()
        h.route("/manifest.webmanifest", "key")
        self.assertEqual(h.reply.call_args.kwargs["extra"], [("Cache-Control", "public, max-age=86400")])

    def test_file_serving_kinds(self):
        for name, ctype in (("a.png", None), ("a.html", "text/html"), ("a.md", None)):
            with self.subTest(name=name):
                h = _get_handler()
                h.path = f"/f/tower/{name}?embed=1"
                with mock.patch.object(srv.docs, "locate", return_value=f"/x/{name}"), mock.patch("builtins.open", mock.mock_open(read_data=b"<p>")), \
                        mock.patch.object(_seen, "mark") as mark, mock.patch.object(_live, "inject", return_value=b"inj"), \
                        mock.patch.object(srv.sess, "sessions", return_value=[]):
                    h.route(f"/f/tower/{name}", "key")
                self.assertEqual(h.reply.call_args.args[0], 200)
                self.assertEqual(mark.called, name != "a.png")
                if name != "a.png":
                    self.assertEqual(h.reply.call_args.kwargs["csp"], srv.CSP_EMBED)


def _post_handler(path, body=None, token="tok", origin="http://h", host="h", hosts=None):
    raw = json.dumps(body if body is not None else {"pane": "w1:p1"}).encode()
    h = object.__new__(srv.Handler)
    h.command, h.path = "POST", path
    h.headers = {"Host": host, "Origin": origin, "Content-Length": str(len(raw)), "X-Board-Token": token}
    h.server = SimpleNamespace(hosts=hosts or {"h"})
    h.client_address = ("1.2.3.4", 1)
    h.rfile = io.BytesIO(raw)
    h.reply = mock.Mock()
    return h


R = (200, "{}")
POST_CASES = [
    ("/sessions/new", (srv.new_session, "post"), None),
    ("/sessions/resume", (_parked, "post"), None),
    ("/sessions/hint", (_parked, "post_hint"), None),
    ("/reminders", (_reminder_api, "post"), R),
    ("/bark-panes", (_bark_api, "post"), R),
    ("/desktop-panes", (_bark_api, "post"), R),
    ("/quota/roles", (_quota_roles, "post"), R),
    ("/pins", (srv.Handler, "_pin"), None),
    ("/pins/order", (srv.Handler, "_pin_order"), None),
    ("/open", (srv.mirror_open, "handle"), (200, "ok")),
    ("/open-worktree", (srv.open_ws, "handle"), (200, "ok")),
    ("/annot", (_annot_api, "post"), R),
    ("/todo", (_todo_ui, "post"), R),
    (f"/s/{PANE}/park", (_park_api, "post_park"), None),
    (f"/parking/{PID}/resume", (_park_api, "post_resume"), None),
    (f"/s/{PANE}/send", (srv.Handler, "_post_s"), None),
    (f"/s/{PANE}/gitwt", (srv.Handler, "_post_s"), None),
    (f"/s/{PANE}/modelcancel", (srv.Handler, "_post_s"), None),
    ("/focus", (srv.remote, "forward"), (200, "ok")),
]


class TestPostRoutes(unittest.TestCase):
    def post(self, h, key="k"):
        with mock.patch.object(srv, "read_key", return_value=key):
            h.do_POST()
        return h.reply.call_args.args[0]

    def tok(self):
        return srv.csrf("k")

    def test_every_post_path_dispatches(self):
        for path, target, ret in POST_CASES:
            with self.subTest(path=path):
                h = _post_handler(path, token=self.tok())
                with mock.patch.object(target[0], target[1], return_value=ret) as m:
                    with mock.patch.object(srv, "read_key", return_value="k"):
                        h.do_POST()
                m.assert_called_once()

    def test_unknown_or_get_only_paths_404_before_key(self):
        for path in ("/nope", "/perf.json", "/", f"/s/{PANE}/bogus", f"/s/{PANE}/park/x", "/sessions/new/x"):
            with self.subTest(path=path):
                h = _post_handler(path, token=self.tok())
                self.assertEqual(self.post(h, key=""), 404)

    def test_bad_host_404(self):
        h = _post_handler("/open", host="evil")
        self.assertEqual(self.post(h), 404)

    def test_missing_key_503_bad_origin_403_bad_token_403(self):
        self.assertEqual(self.post(_post_handler("/open", token=self.tok()), key=""), 503)
        self.assertEqual(self.post(_post_handler("/open", token=self.tok(), origin="http://evil")), 403)
        self.assertEqual(self.post(_post_handler("/open", token="bad")), 403)

    def test_bad_origin_beats_bad_token(self):
        self.assertEqual(self.post(_post_handler("/open", token="bad", origin="http://evil")), 403)
        if _tasksite:
            self.assertEqual(self.post(_post_handler("/task/site/api/x", token="bad", origin="http://evil")), 403)

    @needs('task_center')
    def test_tasksite_post_needs_no_token_but_checks_origin(self):
        h = _post_handler("/task/site/api/x", token="bad")
        with mock.patch.object(_tasksite, "fetch", return_value=(200, b"{}", "application/json", [])) as f:
            self.assertEqual(self.post(h), 200)
        self.assertEqual(f.call_args.args[0], "POST")
        self.assertEqual(h.reply.call_args.kwargs["csp"], CSP_TASK)

    @needs('task_center')
    def test_tasksite_post_body_limits(self):
        h = _post_handler("/task/site/api/x")
        h.headers["Content-Length"] = "abc"
        self.assertEqual(self.post(h), 400)
        h = _post_handler("/task/site/api/x")
        h.headers["Content-Length"] = str(_tasksite.BODY_MAX + 1)
        self.assertEqual(self.post(h), 413)

    def test_forward_rejects_bad_body_with_400(self):
        h = _post_handler("/focus", body={"pane": "a", "x": 1}, token=self.tok())
        self.assertEqual(self.post(h), 400)

    def test_post_timing_hook_on_reply(self):
        h = _post_handler("/nope")
        h.client_address = ("1.2.3.4", 1)
        self.assertTrue(hasattr(h, "_t0") is False)
        self.post(h, key="")
        self.assertTrue(hasattr(h, "_t0"))


if __name__ == "__main__":
    unittest.main()
