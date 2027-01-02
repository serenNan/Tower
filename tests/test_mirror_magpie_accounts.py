"""mirror_magpie_accounts 单测：账号清单总数/启用数、Codex 重置卡。
只读本地 fixture（临时目录造 logins.json / quotas.json）+ mock opener，不联网、不读真账号。"""
import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_magpie_accounts as m  # noqa: E402

NOW = 1_800_000_000.0


def login(agent, user="", **kw):
    d = {"agent": agent, "user": user, "seen": "2026-11-14T00:00:00Z"}
    d.update(kw)
    return d


def quota(provider="codex", user="a@x", **kw):
    d = {"provider": provider, "user": user, "windows": []}
    d.update(kw)
    return d


class FakeResp:
    def __init__(self, raw, status=200):
        self.raw, self.status = raw.encode() if isinstance(raw, str) else raw, status

    def read(self, n=-1):
        return self.raw[:n] if (n and n > 0) else self.raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        p = mock.patch.dict(os.environ, {"TOWER_MAGPIE_DATA": str(self.d)})
        p.start()
        self.addCleanup(p.stop)
        m._reset()
        self.addCleanup(m._reset)

    def logins(self, rows):
        (self.d / "logins.json").write_text(json.dumps(rows))

    def quotas(self, rows):
        (self.d / "quotas.json").write_text(json.dumps(
            {f"{r.get('provider')}/{r.get('user')}": {"at": "2026-11-14T01:50:00+08:00", "quota": r} for r in rows}))

    def http(self, rows, status=200):
        body = json.dumps({"object": "list", "data": rows})
        op = mock.MagicMock()
        op.open.return_value = FakeResp(body, status)
        return mock.patch("urllib.request.build_opener", return_value=op), op


class TAccounts(Base):
    def test_counts_by_agent_prefix(self):
        self.logins([login("plugin:workbuddy", "139****9002", on=True),
                     login("plugin:workbuddy", "139****9001", on=False),
                     login("plugin:workbuddy", "139****9003", on=True),
                     login("plugin:workbuddy", "139****9004", on=False),
                     login("plugin:workbuddy-ai", "a@b.c", on=True),
                     login("codex", "x@y.z"), login("claude", "c@d.e"), login("plugin:grok", "g@h.i")])
        a = m.accounts(NOW)
        self.assertEqual((a["total"], a["enabled"]), (5, 3))
        self.assertEqual((a["domestic"]["total"], a["domestic"]["enabled"]), (4, 2))
        self.assertEqual((a["intl"]["total"], a["intl"]["enabled"]), (1, 1))
        # on 字段缺省按 false（Go 零值），与显式 false 同义
        self.assertEqual(a["codex"]["enabled"], 0)

    def test_missing_file_is_unknown_not_zero(self):
        a = m.accounts(NOW)
        self.assertIsNone(a["total"])
        self.assertIsNone(a["enabled"])
        self.assertIsNone(a["domestic"]["total"])

    def test_bad_json_is_unknown(self):
        (self.d / "logins.json").write_text("{not json")
        self.assertIsNone(m.accounts(NOW)["total"])
        (self.d / "logins.json").write_text('{"a":1}')
        self.assertIsNone(m.accounts(NOW)["total"])

    def test_real_zero_accounts_is_zero(self):
        self.logins([login("codex", "x@y.z")])
        a = m.accounts(NOW)
        self.assertEqual((a["total"], a["enabled"]), (0, 0))

    def test_lapsed_counted(self):
        self.logins([login("codex", "x@y.z", lapsed="sign-in expired"),
                     login("codex", "p@q.r", lapsed=""),
                     login("codex", "s@t.u")])
        a = m.accounts(NOW)
        self.assertEqual(a["codex"]["total"], 3)
        self.assertEqual(a["codex"]["lapsed"], 1)

    def test_never_falls_back_to_quota_rows(self):
        self.quotas([quota("workbuddy", "one"), quota("workbuddy", "two")])
        self.assertIsNone(m.accounts(NOW)["total"])

    def test_cache_serves_second_read(self):
        self.logins([login("plugin:workbuddy", "a", on=True)])
        self.assertEqual(m.accounts(NOW)["total"], 1)
        self.logins([login("plugin:workbuddy", "a", on=True), login("plugin:workbuddy", "b", on=True)])
        self.assertEqual(m.accounts(NOW + 5)["total"], 1)     # 60 秒内读缓存
        self.assertEqual(m.accounts(NOW + 120)["total"], 2)   # 过期后重读


class TCodexResets(Base):
    def future(self, days=20):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW + days * 86400))

    def past(self, days=1):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - days * 86400))

    def run_with(self, rows):
        m._reset()   # 每次换数据源，绕开 60 秒进程内缓存
        p, _op = self.http(rows)
        with p:
            return m.codex_resets(NOW)

    def test_two_live_cards(self):
        out = self.run_with([quota("codex", "andy", resets={"count": 2, "until": self.future(17),
                                                            "each": [{"until": self.future(17)},
                                                                     {"until": self.future(28)}]})])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["count"], 2)
        self.assertEqual(out[0]["available"], 2)
        self.assertEqual(out[0]["expired"], 0)
        self.assertEqual(out[0]["until"], self.future(17))

    def test_missing_resets_is_unknown(self):
        out = self.run_with([quota("codex", "agentironman", error="Unauthorized")])
        self.assertFalse(out[0]["known"])
        self.assertIsNone(out[0]["count"])
        self.assertIsNone(out[0]["available"])

    def test_zero_count_is_zero_not_unknown(self):
        out = self.run_with([quota("codex", "a", resets={"count": 0})])
        self.assertTrue(out[0]["known"])
        self.assertEqual(out[0]["count"], 0)
        self.assertEqual(out[0]["available"], 0)

    def test_expired_card_not_available(self):
        out = self.run_with([quota("codex", "a", resets={"count": 2, "until": self.past(1),
                                                         "each": [{"until": self.past(1)},
                                                                  {"until": self.future(9)}]})])
        self.assertEqual(out[0]["available"], 1)
        self.assertEqual(out[0]["expired"], 1)

    def test_each_absent_falls_back_to_count_and_until(self):
        out = self.run_with([quota("codex", "a", resets={"count": 3, "until": self.future(5)})])
        self.assertEqual(out[0]["count"], 3)
        self.assertEqual(out[0]["available"], 3)
        out = self.run_with([quota("codex", "a", resets={"count": 3})])
        self.assertEqual(out[0]["count"], 3)
        self.assertIsNone(out[0]["available"])   # 到期未知 → 可用未知，不写 0

    def test_per_account_not_summed(self):
        out = self.run_with([quota("codex", "a", resets={"count": 2, "each": [{"until": self.future(2)}]}),
                             quota("codex", "b", resets={"count": 1, "each": [{"until": self.future(3)}]})])
        self.assertEqual([x["count"] for x in out], [2, 1])
        self.assertNotIn(3, [x["available"] for x in out])

    def test_http_failure_falls_back_to_local_cache(self):
        self.quotas([quota("codex", "a", resets={"count": 4, "until": self.future(3)})])
        p, _op = self.http("boom", status=500)
        with p:
            out = m.codex_resets(NOW)
        self.assertEqual(out[0]["count"], 4)

    def test_read_time_from_row_readAt_preferred(self):
        row = quota("codex", "a", resets={"count": 1, "until": self.future(3)},
                    readAt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - 30)))
        out = self.run_with([row])
        self.assertAlmostEqual(out[0]["read_at_ts"], int(NOW - 30), delta=2)

    def test_unknown_keeps_read_time_for_stale_label(self):
        row = quota("codex", "a", error="Unauthorized",
                    readAt=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - 9 * 86400)))
        out = self.run_with([row])
        self.assertFalse(out[0]["known"])
        self.assertAlmostEqual(out[0]["read_at_ts"], int(NOW - 9 * 86400), delta=2)

    def test_no_source_at_all_is_none(self):
        with mock.patch("urllib.request.build_opener", side_effect=OSError("down")):
            self.assertIsNone(m.codex_resets(NOW))


if __name__ == "__main__":
    unittest.main()
