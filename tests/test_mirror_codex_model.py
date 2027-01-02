import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.ai_codex.model as cm


class TestCodexModel(unittest.TestCase):
    def setUp(self):
        cm._C.clear()
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def write(self, rows):
        p = self.tmp / "rollout.jsonl"
        p.write_text("\n".join(json.dumps(r) for r in rows))
        return str(p)

    def test_turn_context_model(self):
        p = self.write([dict(type="session_meta", payload=dict(id="x")), dict(type="turn_context", payload=dict(model="gpt-6.1-sol"))])
        self.assertEqual(cm.model(p), "gpt-6.1-sol")

    def test_session_meta_model(self):
        self.assertEqual(cm.model(self.write([dict(type="session_meta", payload=dict(model="gpt-x"))])), "gpt-x")

    def test_missing_gives_empty(self):
        self.assertEqual(cm.model(None), "")
        self.assertEqual(cm.model(str(self.tmp / "nope.jsonl")), "")
        self.assertEqual(cm.model(self.write([dict(type="event_msg", payload=dict(model="no"))])), "")

    def test_found_is_cached_by_path(self):
        p = self.write([dict(type="turn_context", payload=dict(model="m1"))])
        self.assertEqual(cm.model(p), "m1")
        Path(p).write_text("")
        self.assertEqual(cm.model(p), "m1")


if __name__ == "__main__":
    unittest.main()


class TestSubsModel(unittest.TestCase):
    def test_subs_fills_model_and_link(self):
        import tower_app.features.web.chat.mirror_sessions as mirror_sessions
        from unittest import mock
        cm._C.clear()
        card = dict(id="w1:p2", sid="s", name="统计", status="在跑", agent="codex")
        import tower_app.features.web.core.mirror_transcript as mirror_transcript
        with mock.patch.object(mirror_transcript, "transcript_path", return_value="/x/r.jsonl"), \
             mock.patch.object(cm, "_scan", return_value="gpt-6.1-sol"):
            r = mirror_sessions._subs(dict(id="w1:p1", codex=[card]), None)
        self.assertIn('href="/s/w1%3Ap2"', r["list"])
        self.assertIn("codex gpt-6.1-sol · 在跑", r["list"])
        self.assertNotIn("model", card)  # 不改原 dict
