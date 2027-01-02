"""part=main 用同一份 feed 生成对话区，不重复解析/面板/侧栏。"""
import json
from unittest import mock
import tower_app.features.web.chat.mirror_panel as _docs_panel

from tests import test_mirror_server as T
import tower_app.features.web.chat.mirror_sessions as ms


class TestMainPart(T.TestSessionsPage):
    def test_part_is_feed_json_with_light_main(self):
        with mock.patch.object(ms, "_msgs", wraps=ms._msgs) as msgs, \
                mock.patch.object(_docs_panel, "render", wraps=_docs_panel.render) as panel, \
                mock.patch.object(ms, "_enrich", wraps=ms._enrich) as enrich, \
                mock.patch.object(ms, "_SESSION_CACHE", None), \
                mock.patch.object(ms, "_sessions", wraps=ms._sessions) as sessions, \
                mock.patch.object(ms.mirror_wait, "statuses", return_value="test"):
            code, body, response = self.req("GET", "/s/w1%3Ap1?part=main")
        self.assertEqual(code, 200)
        self.assertIn("application/json", response.getheader("Content-Type"))
        data = json.loads(body)
        self.assertEqual((data["pid"], data["bodyclass"]), ("w1:p1", ""))
        self.assertIn('id="chat"', data["main"])
        self.assertIn('id="say"', data["main"])
        self.assertIn("甲", data["sw"])
        self.assertIn('href="/s"', data["nav"])
        for message in data["msgs"]:
            self.assertIn(message["html"], data["main"])
        for forbidden in ("<script", "<style", "<!doctype", 'id="sidelist"'):
            self.assertNotIn(forbidden, data["main"])
        # sessions() 本身会被回执/停放等再取几次，但共用 2 秒快照：真正要守的是「会话发现」只跑一次
        self.assertEqual((msgs.call_count, panel.call_count, enrich.call_count, sessions.call_count), (1, 1, 1, 1))

    def test_normal_feed_does_not_include_main_fragments(self):
        code, body, _ = self.req("GET", "/s/w1:p1/m")
        self.assertEqual(code, 200)
        data = json.loads(body)
        for field in ("main", "nav", "sw", "bodyclass", "pid"):
            self.assertNotIn(field, data)

    def test_missing_part_redirects_without_second_sessions_lookup(self):
        with mock.patch.object(ms, "sessions", return_value=[]) as sessions:
            code, body, response = self.req("GET", "/s/w9:p9?part=main")
        self.assertEqual((code, body, response.getheader("Location")), (302, "", "/"))
        self.assertEqual(sessions.call_count, 1)
