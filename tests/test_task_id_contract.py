"""同一组真实契约样本同时约束CLI和脚本，防混合ID串号。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.coordination.ledger.task_id as script
from tower_plugins.hub.ledger import task_ids as core


class TaskIdContractTest(unittest.TestCase):
    def test_parse_and_reject(self):
        for raw, wanted in ((7, 7), ("7", 7), ("g", "G"), ("AA", "AA")):
            for parse in (script.normalize, core.parse_id):
                with self.subTest(raw=raw, parse=parse):
                    self.assertEqual(parse(raw), wanted)
        for raw in (True, False, 0, -1, "", "7G", "0", "../G"):
            for parse in (script.normalize, core.parse_id):
                with self.subTest(raw=raw, parse=parse):
                    with self.assertRaises(ValueError):
                        parse(raw)

    def test_hub_fallback(self):
        for task, hub in (({}, "work"), ({"space": "w3R"}, "personal"),
                          ({"space": "w3J", "hub": "work"}, "work")):
            self.assertEqual(script.hub_of(task), hub)
            self.assertEqual(core.effective_hub(task), hub)

    def test_order_is_numeric_and_excel(self):
        values = ["AA", 10, "Z", 7, "G", "A"]
        wanted = [7, 10, "A", "G", "Z", "AA"]
        self.assertEqual(sorted(values, key=script.sort_key), wanted)
        self.assertEqual(sorted(values, key=core.id_order), wanted)

    def test_legacy_personal_integer_never_matches_work(self):
        rows = [{"id": 7, "hub": "personal", "state": "closed"},
                {"id": 7, "hub": "work"}, {"id": "G", "hub": "personal"}]
        self.assertEqual([r for r in rows if script.matches(r, "7")], [rows[1]])
        self.assertEqual([r for r in rows if script.matches(r, "G")], [rows[2]])
