import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
import base64
from unittest import mock  # noqa: E402
import tower_app.features.web.chat.mirror_sessions as sess  # noqa: E402
import tower_app.features.web.chat.mirror_agent_page as agent_page  # noqa: E402
import tower_app.features.web.chat.mirror_img as im  # noqa: E402

B = base64.b64encode(b"\x89PNGdata").decode()
IMG = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": B}}


class TestImg(unittest.TestCase):
    def test_extract_shapes(self):
        self.assertEqual(im.extract([IMG, {"type": "text", "text": "x"}]), [("image/png", B)])
        self.assertEqual(im.extract([{"type": "tool_result", "content": [IMG]}]), [("image/png", B)])  # tool_result 里的图
        self.assertEqual(im.extract([{"type": "input_image", "image_url": f"data:image/jpeg;base64,{B}"}]), [("image/jpeg", B)])  # codex

    def test_extract_rejects(self):
        svg = {"type": "image", "source": {"type": "base64", "media_type": "image/svg+xml", "data": B}}
        url = {"type": "image", "source": {"type": "url", "url": "http://x/a.png"}}
        for c in ("纯文字", None, [svg], [url], [{"type": "input_image", "image_url": "http://x/a.png"}], ["x"]):
            self.assertEqual(im.extract(c), [], c)

    def test_pick(self):
        ms = [("ai", "", "", "t1", [("image/png", B)])]
        i = im.bid("ai", "", "t1")
        self.assertEqual(im.pick(ms, i, 0), (200, "image/png", b"\x89PNGdata"))
        self.assertEqual(im.pick(ms, i, 1)[0], 404)
        self.assertEqual(im.pick(ms, "0" * 12, 0)[0], 404)

    def test_pick_too_big_and_bad(self):
        big = base64.b64encode(b"x" * (im.MAX + 10)).decode()
        i = im.bid("ai", "", "t")
        self.assertEqual(im.pick([("ai", "", "", "t", [("image/png", big)])], i, 0)[0], 413)
        self.assertEqual(im.pick([("ai", "", "", "t", [("image/png", "@@@@")])], i, 0)[0], 404)

    def test_pick_uses_source_id_with_optional_metadata(self):
        i = im.bid("source", "uuid:1:0", "")
        ms = [("ai", "", "", "t", [("image/png", B)], None, {"id": i})]
        self.assertEqual(im.pick(ms, i, 0), (200, "image/png", b"\x89PNGdata"))
        self.assertEqual(im.pick(ms, im.bid("ai", "", "t"), 0)[0], 404)


class TestRemember(unittest.TestCase):
    """会话在跑时记录一直在涨：画过的图要能直接给，不能每张都把整份记录重读重解析。"""
    PANE = {"id": "w1:p9", "sid": "s1", "status": "在跑", "agent": "claude"}
    ROWS = [("me", "", "看图", "2026-12-23T10:00:00Z", [("image/png", B), ("image/jpeg", B)]), ("ai", "", "没图", "2026-12-23T10:00:01Z", [])]

    def setUp(self):
        im._seen.clear()
        self.addCleanup(im._seen.clear)

    def test_drawn_picture_is_served_without_rereading_the_session(self):
        i = sess._bubbles(self.ROWS, self.PANE)[0][0]
        with mock.patch.object(sess, "transcript_path", return_value="/x.jsonl"), mock.patch.object(sess, "_messages", side_effect=AssertionError("又读了一遍记录")):
            self.assertEqual(sess.image(self.PANE, i, 0), (200, "image/png", b"\x89PNGdata"))
            self.assertEqual(sess.image(self.PANE, i, 1), (200, "image/jpeg", b"\x89PNGdata"))

    def test_falls_back_when_not_drawn_or_session_changed(self):
        i = sess._bubbles(self.ROWS, self.PANE)[0][0]
        for pane, bid, n in (({**self.PANE, "sid": "s2"}, i, 0), ({**self.PANE, "id": "w1:p8"}, i, 0), (self.PANE, "0" * 12, 0), (self.PANE, i, 2)):
            with mock.patch.object(sess, "transcript_path", return_value=None):
                self.assertEqual(sess.image(pane, bid, n)[0], 404)

    def test_subagent_page_remembers_its_own(self):
        base = agent_page._base(self.PANE, "a1")
        i = sess._bubbles(self.ROWS, self.PANE, True, base)[0][0]
        self.assertEqual(agent_page.image(self.PANE, "a1", i, 0)[0], 200)
        with mock.patch.object(sess, "transcript_path", return_value=None):
            self.assertEqual(sess.image(self.PANE, i, 0)[0], 404)

    def test_forgets_the_oldest_when_full(self):
        with mock.patch.object(im, "KEEP", 2 * len(B)):
            for k in "abc":
                im.remember("/x", "s", k, [("image/png", B)])
                im.recall("/x", "s", "a", 0)  # 一直在用的留着
            self.assertEqual([k[2] for k in im._seen], ["c", "a"])
            im.remember("/x", "s", "big", [("image/png", B * 3)])
            self.assertNotIn(("/x", "s", "big"), im._seen)


if __name__ == "__main__":
    unittest.main()
