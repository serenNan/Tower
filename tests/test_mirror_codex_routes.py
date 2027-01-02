"""独立 Codex 桌面会话：有效读取路由与不可写边界。"""
import http.client
import json
from unittest import mock
import tower_app.features.web.chat.mirror_panel as _docs_panel
from urllib.parse import quote

from tests.test_mirror_server import Base, KEY, srv
import tower_app.features.web.chat.mirror_chat_view as chat
import tower_app.features.web.chat.mirror_act as mirror_act
import tower_app.features.web.chat.mirror_tools_api as mirror_tools_api
import tower_app.features.web.core.mirror_routes_s as mirror_routes_s
import tower_app.features.sessions.launch.mirror_open as mirror_open


SID = "01a17113-8da2-7ad3-861e-48583aac7e56"
PID = "codex:" + SID
URL = "/s/" + quote(PID, safe="")
PANE = {"id": PID, "sid": SID, "agent": "codex", "source": "desktop", "readonly": True,
        "name": "独立 Codex", "status": "在跑", "color": "#1f9d55"}


class TestDesktopRoutes(Base):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(srv.sess, "sessions", return_value=[("Codex", [PANE])]))

    def post(self, path, value):
        c = http.client.HTTPConnection(self.host, timeout=5)
        c.request("POST", path, json.dumps(value), {"Origin": "http://" + self.host,
                  "X-Board-Token": srv.csrf(KEY), "Content-Type": "application/json"})
        r = c.getresponse()
        out = r.status, r.read().decode()
        c.close()
        return out

    def test_page_feed_and_pagination_accept_desktop_id(self):
        with mock.patch.object(srv.sess, "page", return_value="desktop") as page:
            self.assertEqual(self.req("GET", URL)[:2], (200, "desktop"))
            self.assertEqual(page.call_args.args[0], PID)
        with mock.patch.object(srv.sess, "feed", return_value={"msgs": []}) as feed:
            self.assertEqual(self.req("GET", URL + "/m?before=abcdef123456")[0], 200)
            feed.assert_called_once_with(PID, "abcdef123456", since=None)

    def test_images_and_subagent_reads_accept_desktop_id(self):
        with mock.patch.object(srv.sess, "image", return_value=(200, "image/png", b"png")) as image:
            self.assertEqual(self.req("GET", URL + "/img/abcdef123456/0")[:2], (200, "png"))
            self.assertEqual(image.call_args.args[0], PANE)
        with mock.patch.object(mirror_routes_s.agent, "page", return_value="subagent") as page:
            self.assertEqual(self.req("GET", URL + "/a/a123456")[:2], (200, "subagent"))
            page.assert_called_once_with(PANE, "a123456")

    def test_non_send_mutations_rejected_before_side_effect(self):
        with mock.patch.object(srv.sess, "send") as send, \
                mock.patch("tower_app.features.web.core.mirror_routes_s.upload.handle") as upload, \
                mock.patch("subprocess.run") as run:
            for action in ("background", "key", "undo"):
                code, text = self.post(URL + "/" + action, {"text": "hi"})
                self.assertEqual(code, 403, action)
            send.assert_not_called()
            upload.assert_not_called()
            run.assert_not_called()

    def test_pin_can_save_desktop_id(self):
        with mock.patch.object(srv.sess, "side_html", return_value="side"):
            code, text = self.post("/pins", {"pane": PID, "on": True})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(text)["pins"], [PID])

    def test_invalid_desktop_ids_rejected(self):
        with mock.patch.object(srv.sess, "feed") as feed:
            for bad in ("codex:abc", "codex:" + SID + "\n", "codex:../x", "codex:" + SID + "/extra"):
                self.assertEqual(self.req("GET", "/s/" + quote(bad, safe="") + "/m")[0], 404, bad)
            feed.assert_not_called()

    def test_cli_codex_cannot_use_claude_choice_actions(self):
        pane = dict(PANE, id="w1:p1", readonly=False, source="cli", status="等确认")
        with mock.patch.object(srv.sess, "sessions", return_value=[("Codex", [pane])]), \
                mock.patch.object(mirror_routes_s.appr, "choose", return_value=(202, "sent")) as choose:
            code, _ = self.post("/s/w1%3Ap1/choose", {"n": 1})
        self.assertEqual(code, 403)
        choose.assert_not_called()


class TestDesktopPresentation(Base):
    def test_readonly_ui_has_no_terminal_or_input_controls(self):
        data = {"msgs": [], "matdot": False, "hasdoc": False, "docbody": "", "ring": {},
                "git": None, "bgrun": None, "subs": "", "mat": "", "codex": ""}
        with mock.patch.object(chat, "transcript_path", return_value=None), \
                mock.patch.object(_docs_panel, "buttons", return_value=""), \
                mock.patch.object(_docs_panel, "sheet", return_value=""):
            out = chat.render(PANE, "token", data)
        self.assertIn("只读", out)
        self.assertNotIn('id="stop"', out)
        self.assertNotIn('id="say"', out)
        self.assertNotIn('id="txt"', out)
        self.assertIn('id="stbar" hidden', out)
        self.assertNotIn("Mac 上打开会话", out)
        self.assertNotIn('data-m="term"', out)

    def test_direct_stop_never_calls_herdr_for_readonly(self):
        with mock.patch.object(mirror_act.subprocess, "run") as run:
            self.assertEqual(mirror_act.stop(dict(PANE, source="unsupported"))[0], 403)
        run.assert_not_called()

    def test_tools_panel_routes_accept_desktop_id(self):
        for suffix, expected in (("todo", (PID, "todo", None)), ("diff", (PID, "diff", None)),
                                 ("diff/2", (PID, "diff", 2))):
            self.assertEqual(mirror_tools_api.match(URL + "/" + suffix), expected)

    def test_open_web_page_accepts_desktop_but_terminal_focus_does_not(self):
        with mock.patch.object(mirror_open, "_spawn", return_value=(202, "ok")) as spawn, \
                mock.patch.object(mirror_open.remote, "forward") as focus:
            self.assertEqual(mirror_open.handle({"web": URL})[0], 202)
            self.assertEqual(mirror_open.handle({"pane": PID})[0], 400)
            self.assertEqual(mirror_open.handle({"web": URL + "/../etc"})[0], 400)
        spawn.assert_called_once()
        focus.assert_not_called()
