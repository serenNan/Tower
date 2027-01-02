"""内容GET继承会话路由地界，正文与公开工具有显式入口。"""
import json
import re
from unittest import mock
from tests.test_mirror_ctl import Ctl
import tower_app.features.web.chat.mirror_screen as mirror_screen


class TestContentApi(Ctl):
    def test_full_body_route_and_explicit_attribute(self):
        text = "正文" * 2600 + "TAIL_MARKER"
        self.say("assistant", text, "t-long")
        msg = self.feed()["msgs"][-1]
        self.assertIn('data-content-ref="' + msg["id"] + '"', msg["html"])
        self.assertIn("摘要", msg["html"])
        code, body, _ = self.req("GET", "/s/w1%3Ap1/content?kind=text&ref=" + msg["id"])
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["text"], text)

    def test_tool_attributes_and_content_route(self):
        self.put(dict(type="assistant", message=dict(content=[dict(type="tool_use", id="bash1", name="Bash", input=dict(command="echo 1")),
                                                              dict(type="tool_use", id="read1", name="Read", input=dict(file_path="/secret"))])))
        self.put(dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id="bash1", content="HTTP403 " + "x" * 301),
                                                         dict(type="tool_result", tool_use_id="read1", content="PRIVATE_READ")])))
        markup = "".join(m["html"] for m in self.feed()["msgs"])
        self.assertIn('data-k="bash1" data-content-input="1" data-content-output="1"', markup)
        self.assertNotIn('data-k="read1" data-content', markup)
        for kind in ("input", "output"):
            self.assertEqual(self.req("GET", "/s/w1:p1/content?kind=" + kind + "&ref=bash1")[0], 200)
            self.assertEqual(self.req("GET", "/s/w1:p1/content?kind=" + kind + "&ref=read1")[0], 404)

    def test_bad_scope_and_parameters_have_bounded_errors(self):
        for query in ("kind=output&ref=/etc/passwd", "kind=private&ref=x", "kind=text&ref=" + "x" * 201, "kind=text&ref=x&path=/etc/passwd"):
            code, body, _ = self.req("GET", "/s/w1:p1/content?" + query)
            self.assertEqual(code, 400)
            self.assertLess(len(body), 200)
        self.assertEqual(self.req("GET", "/s/w9:p9/content?kind=text&ref=x")[0], 404)

    def test_screen_get_only_reads_visible_pane(self):
        with mock.patch.object(mirror_screen, "read_screen", return_value="queued\npassword=hunter2") as read:
            code, body, _ = self.req("GET", "/s/w1:p1/screen")
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body)["text"], "queued\npassword=hunter2")
            read.assert_called_once_with("w1:p1", cached=True)
            self.assertEqual(self.req("GET", "/s/w9:p9/screen")[0], 404)
            self.assertEqual(self.req("GET", "/s/w1:p1/screen?path=/etc/passwd")[0], 400)
            self.assertEqual(read.call_count, 1)
        with mock.patch.object(mirror_screen, "read_screen", return_value=None):
            code, body, _ = self.req("GET", "/s/w1:p1/screen")
            self.assertEqual((code, json.loads(body)["state"]), (502, "unavailable"))

    def test_history_after_bridge_and_invalid_anchor_status(self):
        anchor = self.feed()["msgs"][-1]["id"]
        for i in range(170):
            self.say("assistant", "late-"+str(i), str(i))
        one = self.feed("?after="+anchor)
        self.assertEqual(len(one["msgs"]), 80)
        self.assertTrue(one["more_after"])
        self.assertEqual(one["order"], [m["id"] for m in one["msgs"]])
        self.assertEqual(self.req("GET", "/s/w1:p1/m?after="+"a"*12)[0], 409)
        for query in ("after=/etc/passwd", "before=bad", "after="+anchor+"&before="+anchor):
            self.assertEqual(self.req("GET", "/s/w1:p1/m?"+query)[0], 400)


class TestFullBodyEntryOnlyWhenCut(Ctl):
    """「查看完整正文」入口只给真被截断（超过 CUT）的消息；整条已显示的不出（用户、助手一致）。"""

    def refs(self, n):
        """最后 n 条消息的 (角色, 有没有「查看完整正文」入口)；夹具里本来就有两条前置消息。"""
        return [(re.search(r'class="b (\w+)', m["html"]).group(1), 'data-content-ref="' in m["html"]) for m in self.feed()["msgs"][-n:]]

    def test_short_messages_have_no_entry_long_ones_do(self):
        long = "正文" * 2600
        self.say("user", "三行的\n短消息\n也有入口？", "t1")
        self.say("assistant", "短回复", "t2")
        self.say("user", long, "t3")
        self.say("assistant", long, "t4")
        self.assertEqual(self.refs(4), [("me", False), ("ai", False), ("me", True), ("ai", True)])

    def test_short_peer_message_has_no_entry(self):
        from tower_plugins.messages import say
        self.say("user", say.envelope("组长", "干活", "w3J:pW7"), "t1")
        self.say("user", say.envelope("组长", "正文" * 2600, "w3J:pW7"), "t2")
        self.assertEqual(self.refs(2), [("peer", False), ("peer", True)])
