import json, os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
import tower_app.features.web.chat.mirror_ctx as ctx  # noqa: E402
import tower_app.features.web.chat.mirror_ctx_stats as st  # noqa: E402
import tower_app.features.web.chat.mirror_ui_ring as mirror_ui_ring  # noqa: E402


class FormatTest(unittest.TestCase):
    def test_duration(self):
        f = st.fmt_dur
        self.assertEqual((f(71_400_000), f(3_600_000), f(2_700_000), f(30_000), f(90_000_000)), ("19h 50m", "1h 0m", "45m", "<1m", "25h 0m"))

    def test_duration_missing_or_bad(self):
        for v in (None, "x", -5, True, float("nan")):
            self.assertEqual(st.fmt_dur(v), "")

    def test_cost_two_decimals(self):
        self.assertEqual((st.fmt_cost(22), st.fmt_cost(0.456), st.fmt_cost(1234.5)), ("$22.00", "$0.46", "$1234.50"))
        for v in (None, "x", -1, True):
            self.assertEqual(st.fmt_cost(v), "")


class ReadTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_SESSION_STATS": self.d.name}))

    def snap(self, sid, obj):
        Path(self.d.name, sid + ".json").write_text(obj if isinstance(obj, str) else json.dumps(obj))

    def test_reads_by_transcript_stem(self):
        self.snap("abc", dict(cost=22.0, ms=71_400_000))
        self.assertEqual(st.read("/p/abc.jsonl"), dict(ran="19h 50m", cost="$22.00"))

    def test_partial_and_missing_fields_omitted(self):
        self.snap("a", dict(cost=1.5, ms=None))
        self.snap("b", dict(ms=120_000))
        self.assertEqual(st.read("/p/a.jsonl"), dict(cost="$1.50"))
        self.assertEqual(st.read("/p/b.jsonl"), dict(ran="2m"))

    def test_no_file_or_garbage_gives_empty(self):
        self.assertEqual(st.read("/p/none.jsonl"), {})
        self.snap("bad", "{not json")
        self.snap("lst", "[1]")
        self.assertEqual((st.read("/p/bad.jsonl"), st.read("/p/lst.jsonl"), st.read("")), ({}, {}, {}))


class CardTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_SESSION_STATS": self.d.name, "TOWER_USAGE_CACHE": os.path.join(self.d.name, "n.json")}))
        self.enterContext(mock.patch("tower_plugins.git_changes.mirror_git.info", return_value=None))
        self.f = os.path.join(self.d.name, "sid1.jsonl")
        Path(self.f).write_text(json.dumps({"type": "assistant", "message": {"usage": {"input_tokens": 10}}}) + "\n")

    def test_claude_card_has_ran_and_cost_only_when_snapshot_exists(self):
        pane = {"agent": "claude", "name": "x"}
        c = ctx.card(pane, self.f)
        self.assertNotIn("ran", c)
        self.assertNotIn("cost", c)
        Path(self.d.name, "sid1.json").write_text(json.dumps(dict(cost=22, ms=71_400_000)))
        c = ctx.card(pane, self.f)
        self.assertEqual((c["ran"], c["cost"]), ("19h 50m", "$22.00"))

    def test_js_renders_rows_only_when_present(self):
        js = mirror_ui_ring.RING_JS
        self.assertIn("d.ran?", js)
        self.assertIn("d.cost?", js)
        self.assertIn("已开", js)
        self.assertIn("花费", js)


if __name__ == "__main__":
    unittest.main()
