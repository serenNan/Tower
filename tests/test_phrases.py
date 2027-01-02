"""常用词：没存过有现成的，增改删都落盘，坏文件不许盖，接口只认该有的字段。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_app.features.web.chat.mirror_ui_input import INP_JS  # noqa: E402
from tower_app.plugin_api import Refused, Request  # noqa: E402
from tower_plugins.phrases import store, ui, web  # noqa: E402


class Phrases(unittest.TestCase):
    def setUp(self):
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "p.json"
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_PHRASES_FILE": str(self.file)}))

    def test_seed_then_edit(self):
        seed = store.load()
        self.assertEqual(len(seed), len(store.SEED))
        self.assertFalse(self.file.exists())
        rows = store.save("  看 日志 ", " 先看日志\n再动手 ")
        self.assertEqual((rows[0]["name"], rows[0]["text"], len(rows)), ("看 日志", "先看日志\n再动手", len(seed) + 1))
        store.save("看日志", "改了", rows[0]["id"])
        self.assertEqual(store.load()[0]["text"], "改了")
        self.assertEqual(store.delete(rows[0]["id"]), seed)
        for r in seed:
            store.delete(r["id"])
        self.assertEqual(store.load(), [])  # 全删光就是空的，不把现成的又塞回来

    def test_refusals(self):
        for args in (("", "字"), ("名", " "), ("收尾", "重名"), ("长" * 13, "字"), ("名", "字" * 4001), ("名", "字", "没有这条")):
            with self.assertRaises(Refused, msg=args[0]):
                store.save(*args)
        self.assertFalse(self.file.exists())
        with mock.patch.object(store, "COUNT_MAX", len(store.SEED)), self.assertRaises(Refused):
            store.save("多一条", "字")

    def test_broken_file_is_kept(self):
        for bad in ("{坏", '{"a":1}', '[{"id":"x"}]'):
            self.file.write_text(bad, encoding="utf-8")
            self.assertEqual(web.listing(Request("/phrases/list")).status, 409)
            self.assertEqual(web.save(Request("", data={"id": "", "name": "名", "text": "字"})).status, 409)
            self.assertEqual(self.file.read_text(encoding="utf-8"), bad)

    def test_routes_check_fields(self):
        for d in (None, [], {"name": "a", "text": "b"}, {"id": 1, "name": "a", "text": "b"}):
            self.assertEqual(web.save(Request("", data=d)).status, 400)
        for d in (None, {}, {"id": ""}, {"id": 3}):
            self.assertEqual(web.delete(Request("", data=d)).status, 400)
        got = web.save(Request("", data={"id": "", "name": "名", "text": "字"}))
        self.assertEqual((got.status, json.loads(got.body)["rows"][0]["name"]), (200, "名"))

    def test_page_has_both_triggers(self):
        self.assertIn("inMore=", ui.JS)
        self.assertIn("/^、", INP_JS)


if __name__ == "__main__":
    unittest.main()
