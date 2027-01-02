"""feed 字段摘要、歧义 token、容量回退与根气泡版本。"""
import unittest
from unittest import mock

from tests import test_mirror_sessions  # 初始化 scripts 导入路径
import tower_app.features.web.chat.mirror_feed_delta as delta


class TestDelta(unittest.TestCase):
    def setUp(self):
        delta._CACHE.clear()

    def feed(self, tok="a", **changes):
        return {"tok": tok, "msgs": [{"id": "1", "html": "hello", "v": "v1"}],
                "side": "same", "appr": {"q": "ask"}, **changes}

    def test_same_content_only_returns_token(self):
        first = self.feed()
        self.assertEqual(delta.pack("p1", first), first)
        self.assertEqual(delta.pack("p1", self.feed("b"), "a"), {"tok": "b"})

    def test_only_changed_fields_and_explicit_null_are_sent(self):
        delta.pack("p1", self.feed())
        got = delta.pack("p1", self.feed("b", side="changed", appr=None), "a")
        self.assertEqual(got, {"tok": "b", "side": "changed", "appr": None})

    def test_changed_messages_are_not_dropped(self):
        delta.pack("p1", self.feed())
        msgs = [{"id": "1", "html": "stream grew", "v": "v2"}]
        self.assertEqual(delta.pack("p1", self.feed("b", msgs=msgs), "a"), {"tok": "b", "msgs": msgs})

    def test_unknown_since_and_other_pane_return_full(self):
        delta.pack("p1", self.feed())
        for pane, since in (("p1", "unknown"), ("p2", "a")):
            with self.subTest(pane=pane):
                data = self.feed("b")
                self.assertEqual(delta.pack(pane, data, since), data)

    def test_evicted_snapshot_returns_full(self):
        with mock.patch.object(delta, "_LIMIT", 2):
            for token in ("a", "b", "c"):
                delta.pack("p1", self.feed(token))
            data = self.feed("d")
            self.assertEqual(delta.pack("p1", data, "a"), data)
            self.assertLessEqual(len(delta._CACHE), 2)

    def test_same_token_collision_stays_ambiguous_after_restore(self):
        original = self.feed()
        delta.pack("p1", original)
        changed = self.feed(side="changed")
        self.assertEqual(delta.pack("p1", changed, "a"), changed)
        self.assertEqual(delta.pack("p1", original, "a"), original)
        self.assertEqual(delta.pack("p1", self.feed("b"), "a"), self.feed("b"))
        self.assertEqual(delta.pack("p1", self.feed("b"), "b"), {"tok": "b"})

    def test_cache_does_not_hold_mutable_response(self):
        data = self.feed()
        delta.pack("p1", data)
        data["msgs"][0]["html"] = "polluted"
        self.assertEqual(delta.pack("p1", self.feed("b"), "a"), {"tok": "b"})


class TestVersions(unittest.TestCase):
    def test_root_version_is_stable_and_children_untouched(self):
        raw = '<div class="b tg" data-v="old"><span data-v="child">text</span></div>'
        first = delta.messages([("id", raw)])[0]
        again = delta.messages([("id", first["html"])])[0]
        self.assertEqual(first, again)
        self.assertIn('data-v="child"', first["html"])
        self.assertIn('data-v="' + first["v"] + '"', first["html"])
        self.assertNotIn('data-v="old"', first["html"])
        self.assertEqual(raw.count('data-v="old"'), 1)

    def test_stream_and_tool_content_change_version(self):
        for role in ("ai", "tg"):
            with self.subTest(role=role):
                a = delta.messages([("id", f'<div class="b {role}">one</div>')])[0]
                b = delta.messages([("id", f'<div class="b {role}">two</div>')])[0]
                self.assertNotEqual(a["v"], b["v"])
