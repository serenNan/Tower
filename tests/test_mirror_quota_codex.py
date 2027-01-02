"""mirror_quota_codex 单测：Codex 重置卡行——未知/0/有卡/读数过期降级。"""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_quota_codex as c  # noqa: E402

NOW = 1_800_000_000.0


def live(count=2, available=2, expired=0, read=NOW - 60, **kw):
    d = {"account": "user@example.com", "known": True, "count": count, "until": "2026-12-01T22:34:05Z",
         "available": available, "expired": expired, "read_at": "2026-11-14T01:55:17Z", "read_at_ts": read}
    d.update(kw)
    return d


class T(unittest.TestCase):
    def test_no_source_still_shows_unknown_row(self):
        out = c.rows(None, NOW)
        self.assertEqual(len(out), 1)
        self.assertIn("重置卡未知", out[0])

    def test_empty_list_is_unknown(self):
        self.assertIn("重置卡未知", c.rows([], NOW)[0])

    def test_zero_count(self):
        text = c.rows([live(count=0, available=0)], NOW)[0]
        self.assertIn("重置卡 0 张", text)
        self.assertNotIn("已过期", text)
        self.assertNotIn("读数过期", text)

    def test_live_cards(self):
        text = c.rows([live()], NOW)[0]
        self.assertIn("重置卡 2 张", text)
        self.assertIn("到期", text)
        self.assertIn("前读数", text)

    def test_expired_cards_not_counted(self):
        text = c.rows([live(count=2, available=1, expired=1)], NOW)[0]
        self.assertIn("重置卡 1 张", text)
        self.assertIn("1 张已过期", text)

    def test_unknown_expiry_keeps_unknown_available(self):
        text = c.rows([live(count=3, available=None, until=None)], NOW)[0]
        self.assertIn("重置卡 3 张", text)
        self.assertIn("到期未知", text)
        self.assertNotIn("0 张", text)

    def test_old_read_degrades_to_stale(self):
        text = c.rows([live(read=NOW - 7 * 86400)], NOW)[0]
        self.assertIn("重置卡读数过期", text)
        self.assertIn("上次 2 张", text)

    def test_read_failure_is_unknown_even_if_old(self):
        r = {"account": "a@b.c", "known": False, "count": None, "read_at_ts": NOW - 7 * 86400}
        text = c.rows([r], NOW)[0]
        self.assertIn("重置卡未知", text)
        self.assertIn("读数过期", text)

    def test_account_masked_only_when_many(self):
        one = c.rows([live()], NOW)[0]
        self.assertNotIn("use***", one)
        two = c.rows([live(), live(account="p@q.r")], NOW)
        self.assertIn("use***", two[0])
        self.assertNotIn("user@example.com", two[0])

    def test_no_read_time_means_no_age_claim(self):
        text = c.rows([live(read=None)], NOW)[0]
        self.assertNotIn("前读数", text)
        self.assertNotIn("读数过期", text)


if __name__ == "__main__":
    unittest.main()
