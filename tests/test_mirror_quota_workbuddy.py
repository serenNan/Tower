"""mirror_quota_workbuddy 单测：WorkBuddy 卡每号进度条、已用%、剩余/总量、重置/到期、国内国际、未知不伪造。"""
import sys, time, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_quota_workbuddy as w  # noqa: E402

NOW = 1_800_000_000.0


def acct(name="a@x", remaining=350, total=500, used=150, **kw):
    d = {"account": name, "remaining": remaining, "total": total, "used": used,
         "reset_at": None, "expires_at": None, "expiring_credits": None}
    d.update(kw)
    return d


def q(**kw):
    d = {"value": "350 credits", "available": True, "age": 5, "stale": False, "source": "workbuddy-proxy",
         "unit": "credits", "remaining": 350, "total": 500, "used": 150, "reason": "ok",
         "read_at": "2026-11-14T01:43:00Z", "reset_at": None, "expires_at": None,
         "expiring_credits": None, "accounts": [acct()]}
    d.update(kw)
    return d


def counts(total=7, enabled=3, dom=(6, 2), intl=(1, 1)):
    return {"total": total, "enabled": enabled,
            "domestic": {"total": dom[0], "enabled": dom[1], "lapsed": 0},
            "intl": {"total": intl[0], "enabled": intl[1], "lapsed": 0},
            "codex": {"total": 2, "enabled": 0, "lapsed": 1}}


class T(unittest.TestCase):
    def test_each_account_row_shows_bar_pct_and_totals(self):
        h = w.card(q(), counts(), NOW)
        self.assertIn("a@x", h)
        self.assertIn("已用 30%", h)          # 150/500
        self.assertIn("350/500", h)
        self.assertIn("width:30%", h)

    def test_counts_line(self):
        h = w.card(q(), counts(), NOW)
        self.assertIn("共 7 个号", h)
        self.assertIn("启用 3 个", h)
        self.assertIn("国内 6 · 2 启用", h)
        self.assertIn("国际 1 · 1 启用", h)

    def test_unknown_counts_not_zero(self):
        unknown = {"total": None, "enabled": None,
                   "domestic": {"total": None, "enabled": None, "lapsed": None},
                   "intl": {"total": None, "enabled": None, "lapsed": None},
                   "codex": {"total": None, "enabled": None, "lapsed": None}}
        h = w.card(q(), unknown, NOW)
        self.assertIn("账号数未知", h)
        self.assertNotIn("共 0 个号", h)
        self.assertNotIn("启用 0 个", h)

    def test_missing_counts_object_is_unknown(self):
        h = w.card(q(), None, NOW)
        self.assertIn("账号数未知", h)

    def test_empty_name_falls_back_to_index(self):
        h = w.card(q(accounts=[acct(name=""), acct(name="")]), counts(), NOW)
        self.assertIn("号 #1", h)
        self.assertIn("号 #2", h)

    def test_name_is_escaped(self):
        h = w.card(q(accounts=[acct(name="<img src=x>")]), counts(), NOW)
        self.assertIn("&lt;img src=x&gt;", h)
        self.assertNotIn("<img src=x>", h)

    def test_bad_numbers_do_not_fake_a_bar(self):
        h = w.card(q(accounts=[acct(total=None, remaining=None, used=None)]), counts(), NOW)
        self.assertIn("未知", h)
        self.assertNotIn("width:0%", h)
        self.assertNotIn("width:100%", h)

    def test_used_credits_without_total_is_unknown_not_percent(self):
        # used 是积分不是百分数：total 缺失时不能算成 50%
        h = w.card(q(accounts=[acct(total=None, remaining=None, used=50)]), counts(), NOW)
        self.assertNotIn("已用 50%", h)
        self.assertNotIn("width:50%", h)
        self.assertIn("已用 50（总量未知）", h)   # 已用积分照实写，不当百分比
        self.assertIn("?/?", h)

    def test_used_percent_value_alone_is_not_trusted(self):
        h = w.card(q(accounts=[acct(total=0, remaining=None, used=30)]), counts(), NOW)
        self.assertNotIn("已用 30%", h)
        self.assertNotIn("width:30%", h)
        self.assertIn("已用 30（总量未知）", h)
        self.assertIn("/?", h)

    def test_domestic_vs_intl_split_marked(self):
        h = w.card(q(accounts=[acct(name="139****9002"), acct(name="s@x", provider="workbuddy-ai")]),
                   counts(), NOW)
        self.assertIn("国内", h)
        self.assertIn("国际", h)

    def test_reset_and_expiry(self):
        h = w.card(q(accounts=[acct(reset_at="2026-11-30T15:59:59Z", expires_at="2026-12-13T12:41:57Z",
                                    expiring_credits=1500)]), counts(), NOW)
        self.assertIn("重置", h)
        self.assertIn("到期", h)
        self.assertIn("1500", h)

    def test_stale_marks_but_keeps_numbers(self):
        h = w.card(q(stale=True, available=False, reason="unknown"), counts(), NOW)
        self.assertIn("数据可能已过期", h)
        self.assertIn("350/500", h)
        self.assertIn('class="qc st"', h)

    def test_unavailable_without_data(self):
        h = w.card(q(value="", available=None, stale=True, remaining=None, total=None, used=None,
                     accounts=[], reason="unknown"), counts(), NOW)
        self.assertIn("未知", h)
        self.assertIn("共 7 个号", h)

    def test_reason_enum_is_mapped(self):
        h = w.card(q(value="", available=None, stale=True, reason="parse_failed", accounts=[]), counts(), NOW)
        self.assertIn("数据格式异常", h)
        self.assertNotIn("parse_failed", h)

    def test_partial_rows_only_reflect_read_accounts(self):
        h = w.card(q(accounts=[acct(name="one")]), counts(total=7, enabled=3), NOW)
        self.assertIn("1/7 个号读到额度", h)

    def test_all_rows_shows_no_partial_hint(self):
        rows = [acct(name=f"u{i}") for i in range(7)]
        h = w.card(q(accounts=rows), counts(total=7, enabled=3), NOW)
        self.assertNotIn("个号读到额度", h)


if __name__ == "__main__":
    unittest.main()
