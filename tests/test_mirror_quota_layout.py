"""额度布局静态合同；不替代真实浏览器的尺寸与视觉验收。"""
import re
import sys
import unittest
from html.parser import HTMLParser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_quota as quota
import tower_plugins.quota.mirror_quota_workbuddy as wb
from tests.test_mirror_quota_workbuddy import NOW, acct, counts, q


class RowParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields = []
        self.in_row = False

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get("class", "")
        if cls == "wb-r":
            self.in_row = True
        elif self.in_row and cls in ("wb-n", "wb-m", "wb-b", "wb-u", "wb-v", "wb-t"):
            self.fields.append(cls)

    def handle_endtag(self, tag):
        if tag == "div":
            self.in_row = False


class TestQuotaLayout(unittest.TestCase):
    def rule(self, selector, css=None):
        match = re.search(re.escape(selector) + r"\{([^}]+)\}", quota.CSS if css is None else css)
        self.assertIsNotNone(match, selector)
        return match.group(1)

    def test_providers_always_take_full_rows_without_equal_heights(self):
        rule = self.rule(".qsum")
        self.assertIn("grid-template-columns:minmax(0,1fr)", rule)
        self.assertIn("align-items:start", rule)
        self.assertNotRegex(rule, r"(?:min-)?height:")
        self.assertNotIn(".qc{display:grid", quota.CSS)

    def test_seven_long_accounts_keep_six_explicit_fields(self):
        name = "very.long.account.for.layout.regression@example.invalid"
        accounts = [acct(name=f"{i}.{name}", provider="workbuddy-ai" if i % 2 else "workbuddy",
                         reset_at=NOW + 3600, expires_at=NOW + 86400, expiring_credits=1500)
                    for i in range(7)]
        h = wb.card(q(accounts=accounts), counts(), NOW)
        parser = RowParser()
        parser.feed(h)
        self.assertEqual(parser.fields, ["wb-n", "wb-m", "wb-b", "wb-u", "wb-v", "wb-t"] * 7)
        self.assertEqual(h.count('class="wb-list"'), 1)
        self.assertIn(name, h)
        self.assertIn("1500 将到期", h)

    def test_missing_mode_and_dates_keep_their_columns(self):
        parser = RowParser()
        parser.feed(wb._row(acct(), 1, NOW))
        self.assertEqual(parser.fields, ["wb-n", "wb-m", "wb-b", "wb-u", "wb-v", "wb-t"])

    def test_long_names_cannot_steal_progress_track_width(self):
        self.assertIn("display:grid", self.rule(".wb-r"))
        self.assertIn("minmax(80px,", self.rule(".wb-r"))
        self.assertIn("overflow-wrap:anywhere", self.rule(".wb-n"))
        self.assertIn("min-width:0", self.rule(".wb-r>*"))
        self.assertIn("display:block", self.rule(".wb-list"))

    def test_narrow_screens_use_explicit_two_and_three_line_areas(self):
        tablet = quota.CSS.split("@media (max-width:900px)")[-1].split("@media")[0]
        phone = quota.CSS.split("@media (max-width:600px)")[-1]
        self.assertIn('grid-template-areas:"name name name mode" "bar used balance dates"', tablet)
        self.assertIn('grid-template-areas:"name name name mode" "bar bar bar used" "balance balance dates dates"', phone)
        self.assertIn("minmax(64px,1fr)", phone)
        for selector in (".wb-u,.wb-v,.wb-t", ".wb-r>*"):
            self.assertNotIn("nowrap", self.rule(selector))
        self.assertIn("overflow-wrap:anywhere", self.rule(".wb-r>*"))


if __name__ == "__main__":
    unittest.main()
