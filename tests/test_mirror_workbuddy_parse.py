"""mirror_workbuddy_parse：Magpie 额度 JSON 纯解析（时间校验、窗口校验、多账号合计）。"""
import unittest

from tower_plugins.quota import mirror_workbuddy_parse as wp

NOW = 1_800_000_000.0
READ = "2027-01-15T08:00:00Z"  # 早于 NOW


def window(limit=100, amount=30, **extra):
    return {"unit": "credits", "limit": limit, "amount": amount, **extra}


def row(user="a@x", provider="workbuddy-ai", windows=None, **extra):
    return {"user": user, "provider": provider, "readAt": READ,
            "windows": [window()] if windows is None else windows, **extra}


class WindowTest(unittest.TestCase):
    def test_valid_and_missing_amount_is_zero(self):
        self.assertEqual(wp._window(window(100, 30)), (100, 70, 30))
        self.assertEqual(wp._window({"unit": "credits", "limit": 50}), (50, 50, 0))

    def test_bad_windows_rejected(self):
        bad = [None, {"unit": "tokens", "limit": 1}, {"unit": "credits"},
               window(limit=-1, amount=0), window(100, -1), window(100, 101),
               window(limit=True), window(limit=float("nan")), window(100, "3")]
        for w in bad:
            with self.subTest(w=w):
                self.assertIsNone(wp._window(w))


class TimeTest(unittest.TestCase):
    def test_epoch_and_iso(self):
        self.assertEqual(wp._epoch("1970-01-01T00:00:10Z"), 10.0)
        for bad in (None, "", "  ", "nope", 5):
            self.assertIsNone(wp._epoch(bad))
        self.assertEqual(wp._iso(0), "1970-01-01T00:00:00Z")
        self.assertIsNone(wp._iso(float("inf")))
        self.assertIsNone(wp._iso("x"))

    def test_source_time_requires_read_at_and_rejects_future(self):
        now = wp._epoch(READ)
        self.assertIsNone(wp._source_time({}, now))
        self.assertIsNone(wp._source_time({"readAt": READ, "asOf": "garbage"}, now))
        self.assertEqual(wp._source_time({"readAt": READ}, now), now)
        self.assertEqual(wp._source_time({"readAt": READ, "asOf": "2027-01-15T07:00:00Z"}, now),
                         wp._epoch("2027-01-15T07:00:00Z"))  # 取更早的
        self.assertEqual(wp._source_time({"readAt": READ}, now - wp.FUTURE), now)  # 容差内
        self.assertIsNone(wp._source_time({"readAt": READ}, now - wp.FUTURE - 1))
        self.assertIsNone(wp._source_time({"readAt": READ, "asOf": "2099-01-01T00:00:00Z"}, now))


class ParseTest(unittest.TestCase):
    def test_unknown_inputs_return_none(self):
        for data in (None, [], {"readDeferred": True, "data": []}, {"error": "x", "data": []},
                     {"data": "no"}, {"data": []}, {"data": [row(provider="other")]}):
            with self.subTest(data=data):
                self.assertIsNone(wp._parse(data, NOW))

    def test_two_accounts_summed_and_sorted_by_total_then_account(self):
        data = {"data": [row("b@x", "workbuddy", [window(50, 10, runsOut=5, resetsAt="2027-02-01T00:00:00Z")]),
                         row("a@x", "workbuddy-ai", [window(200, 50, runsOut=7)]),
                         row("skip@x", "other")]}
        got = wp._parse(data, NOW)
        self.assertEqual(got["reason"], "ok")
        self.assertEqual((got["total"], got["remaining"], got["used"]), (250, 190, 60))
        self.assertEqual([a["account"] for a in got["accounts"]], ["a@x", "b@x"])
        self.assertEqual(got["expiring_credits"], 12)
        self.assertEqual(got["reset_at"], "2027-02-01T00:00:00Z")
        self.assertIsNone(got["expires_at"])
        self.assertEqual(got["read_at"], READ)

    def test_one_bad_account_fails_whole_parse(self):
        data = {"data": [row("a@x"), row("b@x", windows=[window(10, 20)])]}
        self.assertEqual(wp._parse(data, NOW), "parse_failed")

    def test_row_level_rejections(self):
        for bad in (row(error="boom"), row(readDeferred=True), row(windows="x"),
                    row(windows=[window(), window()]), row(windows=[{"unit": "tokens"}]),
                    {**row(), "readAt": None}, {**row(), "readAt": "2099-01-01T00:00:00Z"}):
            with self.subTest(bad=bad):
                self.assertEqual(wp._parse({"data": [bad]}, NOW), "parse_failed")

    def test_negative_or_bool_expiring_credits_become_none(self):
        for v in (-1, True, "3", None):
            got = wp._parse({"data": [row(windows=[window(runsOut=v)])]}, NOW)
            self.assertIsNone(got["expiring_credits"], v)
        got = wp._parse({"data": [row(windows=[window(runsOut=0)])]}, NOW)
        self.assertIsNone(got["expiring_credits"])  # 0 合计当 None（没有即将过期的额度）


if __name__ == "__main__":
    unittest.main()
