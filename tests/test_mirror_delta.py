"""真实 HTTP feed 增量入口；part/before/subagent 保持完整数据。"""
import json
from unittest import mock

from tests import test_mirror_server as T
import tower_app.features.web.core.mirror_routes_s as routes


class TestDeltaFeed(T.TestSessionsPage):
    def full(self):
        code, body, _ = self.req("GET", "/s/w1:p1/m")
        self.assertEqual(code, 200)
        return json.loads(body)

    def test_known_since_omits_unchanged_messages(self):
        first = self.full()
        code, body, _ = self.req("GET", "/s/w1:p1/m?since=" + first["tok"])
        self.assertEqual(code, 200)
        data = json.loads(body)
        self.assertIn("tok", data)
        self.assertNotIn("msgs", data)
        self.assertNotIn("side", data)

    def test_unknown_since_still_has_full_messages_and_versions(self):
        code, body, _ = self.req("GET", "/s/w1:p1/m?since=0123456789abcdef")
        self.assertEqual(code, 200)
        data = json.loads(body)
        for msg in data["msgs"]:
            self.assertIn('data-v="' + msg["v"] + '"', msg["html"])

    def test_before_and_part_ignore_delta_since(self):
        first = self.full()
        code, body, _ = self.req("GET", "/s/w1:p1/m?before=" + first["msgs"][-1]["id"] + "&since=" + first["tok"])
        self.assertEqual(code, 200)
        self.assertIn("msgs", json.loads(body))
        code, body, _ = self.req("GET", "/s/w1:p1?part=main&since=" + first["tok"])
        self.assertEqual(code, 200)
        self.assertEqual(len(json.loads(body)["msgs"]), len(first["msgs"]))

    def test_subagent_feed_is_not_compacted(self):
        value = {"msgs": [{"id": "one", "html": "agent"}], "tok": "same"}
        with mock.patch.object(routes.agent, "feed", return_value=value):
            code, body, _ = self.req("GET", "/s/w1:p1/a/a123456/m?since=0123456789abcdef")
        self.assertEqual((code, json.loads(body)), (200, value))
