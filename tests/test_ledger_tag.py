"""POST /ledger/tag：三元身份核验、非法输入拒绝、标签落到台账 quadrant。"""
import json
import os
import tempfile
import unittest
from unittest import mock

import tower_plugins.hub.web_ledger.mirror_ledger_tag_api as api
from tower_app.features.web.core import session_meta

LEDGER = {"next_id": 6, "id_schema_version": 2, "tasks": [
    {"id": 3, "title": "t", "state": "running", "pane": "w3J:pT3", "created": "2026-11-15T10:00", "quadrant": "q2",
     "updated": "2026-11-15T11:00", "hub": "work", "space": "w3J", "session": "sess-1", "agent": "a"},
]}
GOOD = {"id": "3", "pane": "w3J:pT3", "created": "2026-11-15T10:00", "tag": "urgent"}


class TestTag(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = os.path.join(d.name, "tasks.json")
        self.meta_path = os.path.join(d.name, "session-meta.json")
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(LEDGER, f)
        p = mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": self.path, "TOWER_SESSION_META_FILE": self.meta_path,
                                         "TOWER_PREVIEW": "1", "TOWER_TG_CHAT": "", "TOWER_PIN_CMD": ""})
        p.start()
        self.addCleanup(p.stop)
        session_meta.reset()
        self.addCleanup(session_meta.reset)

    def quadrant(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)["tasks"][0]["quadrant"]

    def test_tags_map_to_quadrant(self):
        for tag, q in (("urgent", "q1"), ("later", "q4"), ("normal", "q2")):
            code, text = api.post(dict(GOOD, tag=tag))
            self.assertEqual((code, json.loads(text)["ok"]), (200, True))
            self.assertEqual(self.quadrant(), q)

    def test_identity_mismatch_refused(self):
        code, _ = api.post(dict(GOOD, created="2026-01-01T00:00"))
        self.assertEqual(code, 409)
        self.assertEqual(self.quadrant(), "q2")

    def test_bad_body_refused(self):
        for body in (None, dict(GOOD, tag="q1"), dict(GOOD, extra="x"), {k: v for k, v in GOOD.items() if k != "tag"}, dict(GOOD, id=3)):
            self.assertEqual(api.post(body)[0], 400, body)
        self.assertEqual(self.quadrant(), "q2")


if __name__ == "__main__":
    unittest.main()
