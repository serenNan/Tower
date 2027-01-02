"""会话图片插件（tower_plugins/image_gallery）：清单和对话里看到的一致，读坏了不影响会话页。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "skills/central-hub/scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

from tower_app.features.web.chat import mirror_bubbles, mirror_img
from tower_app.features.web.core import mirror_ui_viewer
from tower_plugins.image_gallery import gallery, hooks, ui, web

PANE = {"id": "w1:p1", "agent": "claude"}
PNG = ("image/png", "aGk=")


class Handler:
    def __init__(self, body):
        self.body = body

    def _json(self, _limit):
        return self.body

    def reply(self, code, body, ctype):
        return code, json.loads(body)


class GalleryTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.log = self.dir / "ig.log"
        self.enterContext(mock.patch.dict(os.environ, {
            "TOWER_IMAGE_GALLERY_LOG": str(self.log), "TOWER_CHAT_IMG_ROOTS": json.dumps({"tmp": str(self.dir)})}))
        gallery._CACHE.clear()

    def picture(self, name):
        path = self.dir / name
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 40)
        return os.path.realpath(path)

    def test_same_pictures_as_the_chat_newest_first(self):
        shot = self.picture("页面.png")
        rows = [("me", "", "看这两张", "2030-01-01T01:00:00Z", [PNG, PNG]),
                ("ai", "", "没图的回答", "2030-01-01T01:01:00Z", []),
                ("tools", [{"id": "x", "kind": "read", "name": "Read", "arg": shot, "desc": "", "status": "ok"}], "t1", "2030-01-01T01:02:00Z", [PNG]),
                ("ai", "", f"改好了：\n\n{shot}（浅色）\n\n不存在的 /private/tmp/没有.png", "2030-01-02T01:00:00Z", [])]
        items, cut = gallery.collect(rows, PANE)
        self.assertFalse(cut)
        self.assertEqual([x["who"] for x in items], ["ai", "me", "me"])
        self.assertEqual(items[0]["cap"], "浅色")
        me = mirror_bubbles.message_id("me", "看这两张", rows[0][3])
        self.assertEqual([x["src"].rsplit("/", 2)[1:] for x in items[1:]], [[me, "1"], [me, "0"]])
        for x in items[1:]:  # 出缩略图时不用再翻记录
            bid, n = x["src"].rsplit("/", 2)[1:]
            self.assertEqual(mirror_img.recall(mirror_img.url("w1:p1"), None, bid, int(n)), (200, "image/png", b"hi"))
        page = "".join(h for _, h in mirror_bubbles._bubbles(rows, PANE))
        for x in items:
            self.assertIn(f'href="{x["src"]}"', page)
            self.assertIn(f'data-id="{x["id"]}"', page)

    def test_repeated_picture_listed_once_at_its_latest_place(self):
        shot = self.picture("a.png")
        rows = [("ai", "", f"第一次 {shot}", "2030-01-01T01:00:00Z", []), ("ai", "", f"再发 {shot}", "2030-01-03T01:00:00Z", [])]
        items, _ = gallery.collect(rows, PANE)
        self.assertEqual([x["id"] for x in items], [mirror_bubbles.message_id("ai", rows[1][2], rows[1][3])])

    def test_stops_at_the_limit_and_says_so(self):
        rows = [("me", "", f"第{i}张", f"2030-01-01T01:00:0{i}Z", [PNG]) for i in range(5)]
        with mock.patch.object(gallery, "MAX_IMAGES", 3):
            items, cut = gallery.collect(rows, PANE)
        self.assertTrue(cut)
        self.assertEqual(len(items), 3)

    def test_file_read_once_until_it_grows(self):
        talk = self.dir / "talk.jsonl"
        row = {"type": "user", "uuid": "u1", "timestamp": "2030-01-01T01:00:00Z", "message": {"role": "user", "content": [
            {"type": "text", "text": "看图"}, {"type": "image", "source": {"type": "base64", "media_type": PNG[0], "data": PNG[1]}}]}}
        talk.write_text(json.dumps(row) + "\n")
        with (mock.patch.object(gallery.sess, "sessions", return_value=[("组", [PANE])]),
              mock.patch.object(gallery.sess, "transcript_path", return_value=str(talk)),
              mock.patch.object(gallery, "_read", side_effect=gallery._read) as read):
            code, got = web.post_list(Handler({"pane": "w1:p1"}), "", None)
            self.assertEqual((code, len(got["items"]), got["partial"]), (200, 1, False))
            gallery.listing("w1:p1")
            self.assertEqual(read.call_count, 1)
            talk.write_text(json.dumps(row) + "\n" + json.dumps({**row, "uuid": "u2", "parentUuid": "u1", "timestamp": "2030-01-01T02:00:00Z"}) + "\n")
            self.assertEqual(len(gallery.listing("w1:p1")["items"]), 2)
            self.assertEqual(gallery.listing("别的")["items"], [])
        self.assertNotIn("看图", self.log.read_text())

    def test_same_talk_in_another_window_gets_its_own_links(self):
        talk = self.dir / "talk.jsonl"
        talk.write_text("{}\n")
        rows = [("me", "", "看图", "2030-01-01T01:00:00Z", [PNG])]
        with (mock.patch.object(gallery.sess, "sessions", return_value=[("组", [PANE, {**PANE, "id": "w1:p2"}])]),
              mock.patch.object(gallery.sess, "transcript_path", return_value=str(talk)),
              mock.patch.object(gallery, "_read", return_value=(rows, True))):
            for pane in ("w1:p1", "w1:p2"):
                self.assertTrue(gallery.listing(pane)["items"][0]["src"].startswith(mirror_img.url(pane) + "/"))

    def test_newest_pictures_are_remembered_longest(self):
        rows = [("me", "", f"第{i}张", f"2030-01-01T01:00:0{i}Z", [PNG]) for i in range(4)]
        with mock.patch.object(mirror_img, "KEEP", len(PNG[1]) * 2), mock.patch.dict(mirror_img._seen, clear=True):
            items, _ = gallery.collect(rows, PANE)
            got = [mirror_img.recall(mirror_img.url("w1:p1"), None, x["id"], 0) is not None for x in items]
        self.assertEqual(got, [True, True, False, False])

    def test_bad_input_and_broken_history(self):
        for body in (None, {}, {"pane": "x" * 200}):
            self.assertEqual(web.post_list(Handler(body), "", None)[0], 400)
        with mock.patch.object(gallery.sess, "sessions", side_effect=OSError("坏了")):
            code, got = web.post_list(Handler({"pane": "w1:p1"}), "", None)
        self.assertEqual((code, got["ok"]), (502, False))
        self.assertIn("失败", self.log.read_text())

    def test_button_tile_and_manifest(self):
        self.assertEqual(hooks.chat_buttons("w1:p1", "tok", True), "")
        self.assertEqual(hooks.chat_buttons("w1:p1", "", False), "")
        self.assertIn(" hidden>", hooks.chat_buttons("w1:p1", "tok", False)[1])
        self.assertIn(hooks.more_tiles()["for"][1:], ui.button())
        self.assertIn(hooks.more_tiles()["count"][1:], ui.button())
        self.assertEqual(hooks.menu_items("w1:p1", ""), "")
        self.assertIn("ig-mi", hooks.menu_items("w1:p1", "tok"))
        manifest = json.loads((ROOT / "tower_plugins/image_gallery/plugin.json").read_text(encoding="utf-8"))
        self.assertFalse(manifest["guest"])

    def test_viewer_offers_a_place_for_extra_buttons(self):
        self.assertIn("window.tnViewerActs||[]", mirror_ui_viewer.JS)
        self.assertIn("x.act.show(cur)", mirror_ui_viewer.JS)

    @unittest.skipUnless(shutil.which("node"), "没有 node")
    def test_script_parses(self):
        js = self.dir / "a.js"
        js.write_text(ui.JS, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(js)], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
