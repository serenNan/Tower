"""mirror_workbuddy_quota 单测：只走本机 Magpie HTTP 合成 fixture，不联网、不读凭据、不启服务。
只 patch 最底层 build_opener / opener.open，真跑模块 _fetch 的超时、状态码、体积、代理、重定向分支。
覆盖单一时钟、多账号/多窗口、amount 缺省与显式 null、未来时间、失败保留与恢复、异常数值与外泄。"""
import json, os, sys, unittest, urllib.request
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_workbuddy_quota as q  # noqa: E402

NOW = datetime(2030, 1, 1, 8, 1, 0, tzinfo=timezone.utc).timestamp()
READ = "2030-01-01T08:00:00Z"
RESET = "2030-02-01T00:00:00Z"
RUNS = "2030-01-15T00:00:00Z"

def iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def window(**kw):
    w = {"unit": "credits", "used": 25, "remaining": 75, "amount": 50, "limit": 200}
    w.update(kw)
    return dict(w)

def account(**kw):
    a = {"provider": "workbuddy-ai", "kind": "subscription", "readAt": READ, "asOf": READ,
         "windows": [window(resetsAt=RESET, runsOutAt=RUNS, runsOut=30)]}
    a.update(kw)
    return {k: v for k, v in a.items() if v is not None}

def body(*accounts):
    return json.dumps({"object": "list", "data": list(accounts)})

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
        q._reset()
        self.addCleanup(q._reset)
        saved = {k: os.environ.pop(k) for k in list(os.environ)
                 if k.lower().startswith("http_") or k.lower() in ("all_proxy", "no_proxy")}
        self.addCleanup(os.environ.update, saved)
        p = mock.patch("tower_plugins.quota.mirror_workbuddy_quota.time.time", return_value=NOW)
        p.start()
        self.addCleanup(p.stop)

    def fetch(self, raw, status=200, now=NOW):
        op = mock.MagicMock()
        op.open.return_value = FakeResp(raw, status)
        with mock.patch("urllib.request.build_opener", return_value=op) as build:
            ok = q.refresh(now)
        return ok, op, build

    def ok_fetch(self, raw, now=NOW):
        ok, op, _ = self.fetch(raw, now=now)
        self.assertTrue(ok)
        return q.current(now)

class TCurrent(Base):
    def test_no_data_is_safe_unknown(self):
        c = q.current(NOW)
        self.assertEqual((c["value"], c["available"], c["stale"], c["reason"]),
                         ("", None, True, "unknown"))
        self.assertEqual(c["source"], "workbuddy-proxy")
        self.assertIsNone(c["read_at"])

    def test_current_never_http(self):
        with mock.patch("urllib.request.build_opener", side_effect=AssertionError("http")):
            q.current(NOW)

    def test_start_idempotent_daemon(self):
        with mock.patch.object(q, "refresh", side_effect=AssertionError("sync")), \
                mock.patch.object(q.threading, "Thread") as th:
            q.start()
            q.start()  # 幂等，且不同步抓取
        th.assert_called_once()
        self.assertTrue(th.call_args.kwargs.get("daemon"))
        th.return_value.start.assert_called_once()

    def test_defaults(self):
        self.assertEqual((q.URL, q.TIMEOUT, q.EVERY, q.STALE, q.MAX_BYTES),
                         ("http://127.0.0.1:3425/v1/magpie/quotas", 2, 60, 300, 1 << 20))
        self.assertEqual(q.FUTURE, 60)

    def test_reason_enum(self):
        self.assertEqual(q.REASONS, ("ok", "unknown", "ambiguous", "parse_failed"))

class TRefresh(Base):
    def test_real_sample(self):
        c = self.ok_fetch(body(account()))
        self.assertEqual(c["value"], "150 credits")  # 200-50，不是 remaining 75
        self.assertEqual((c["total"], c["used"], c["remaining"]), (200, 50, 150))
        self.assertEqual((c["unit"], c["available"], c["reason"]), ("credits", True, "ok"))
        self.assertEqual(c["source"], "workbuddy-proxy")
        self.assertEqual((c["reset_at"], c["expires_at"], c["read_at"]), (RESET, RUNS, READ))
        self.assertEqual(c["expiring_credits"], 30)
        self.assertFalse(c["stale"])
        self.assertAlmostEqual(c["age"], 60, delta=1)

    def test_zero_balance_and_missing_amount(self):
        c = self.ok_fetch(body(account(windows=[window(used=100, remaining=0, amount=200, limit=200)])))
        self.assertEqual((c["value"], c["remaining"], c["reason"]), ("0 credits", 0, "ok"))
        self.assertTrue(c["available"])
        w = window()
        del w["amount"]
        c = self.ok_fetch(body(account(windows=[w])))
        self.assertEqual((c["value"], c["remaining"], c["used"]), ("200 credits", 200, 0))

    def test_explicit_null_amount_rejected(self):
        ok, _, _ = self.fetch(body(account(windows=[window(amount=None)])))
        self.assertFalse(ok)
        self.assertEqual(q.current(NOW)["reason"], "parse_failed")

    def test_amount_over_limit_rejected(self):
        ok, _, _ = self.fetch(body(account(windows=[window(amount=250)])))
        self.assertFalse(ok)
        self.assertEqual(q.current(NOW)["reason"], "parse_failed")

    def test_missing_limit_parse_failed(self):
        w = window()
        del w["limit"]
        self.assertFalse(self.fetch(body(account(windows=[w])))[0])
        self.assertEqual((q.current(NOW)["value"], q.current(NOW)["reason"]), ("", "parse_failed"))

    def test_multiple_accounts_summed(self):  # 多账号各自成条，合计剩余/总量
        other = account(user="b", windows=[window(amount=10, limit=100)])
        self.assertTrue(self.fetch(body(account(), other))[0])
        c = q.current(NOW)
        self.assertEqual(c["reason"], "ok")
        self.assertEqual(c["remaining"], 150 + 90)
        self.assertEqual(c["total"], 200 + 100)
        self.assertEqual(len(c["accounts"]), 2)
        self.assertEqual([a["account"] for a in c["accounts"]], ["", "b"])

    def test_cn_provider_counted(self):
        self.assertTrue(self.fetch(body(account(provider="workbuddy"), account(provider="workbuddy-ai")))[0])
        c = q.current(NOW)
        self.assertEqual((c["reason"], len(c["accounts"]), c["total"]), ("ok", 2, 400))

    def test_multiple_credits_windows_parse_failed(self):
        self.assertFalse(self.fetch(body(account(windows=[window(), window(amount=1)])))[0])
        self.assertEqual(q.current(NOW)["reason"], "parse_failed")

    def test_non_workbuddy_ignored(self):
        self.assertFalse(self.fetch(body(account(provider="other")))[0])
        self.assertEqual(q.current(NOW)["reason"], "unknown")

    def test_account_error_not_masked_by_sibling(self):  # 一个号坏数据整体失败，不静默丢号
        ok, _, _ = self.fetch(body(account(error="x"), account(readAt=iso(NOW - 120))))
        self.assertFalse(ok)
        self.assertEqual(q.current(NOW)["reason"], "parse_failed")

    def test_signed_out_accounts_do_not_hide_the_rest(self):
        """9 个号掉了 5 个，另外 4 个的积分以前也跟着读不到。"""
        out = account(readAt=None, windows=[], error="WorkBuddy refused this account's sign-in (401); it refused the refresh token too "
                      "(refresh token revoked). Sign in to it again in magpie: Providers → WorkBuddy → this account's Sign in again.")
        self.assertTrue(self.fetch(body(out, account(user="a"), out, account(user="b")))[0])
        c = q.current(NOW)
        self.assertEqual((c["reason"], c["remaining"], c["total"], [a["account"] for a in c["accounts"]]), ("ok", 300, 400, ["a", "b"]))
        for error in ("timeout", "WorkBuddy refused this account's sign-in (401); renewing it failed: timeout. Sign in to it again in magpie: Providers → WorkBuddy → this account's Sign in again."):
            self.assertFalse(self.fetch(body(out, account(error=error), account()))[0], error)  # 还登着、只是这次没读到：不能悄悄少算
        q._reset()
        self.assertFalse(self.fetch(body(out))[0])  # 全掉了：没有积分可说，不写 0
        self.assertIsNone(q.current(NOW)["remaining"])

    def test_single_account_error_parse_failed(self):
        self.assertFalse(self.fetch(body(account(error="x")))[0])
        self.assertEqual(q.current(NOW)["reason"], "parse_failed")

class TOld(Base):
    def test_bad_json(self):
        self.assertFalse(self.fetch("{bad")[0])
        self.assertEqual(q.current(NOW)["reason"], "unknown")
        q._reset()
        self.assertFalse(self.fetch(body(account(readAt=None, asOf=READ)))[0])

    def test_read_deferred_not_fresh(self):
        raw = json.dumps({"object": "list", "data": [account()], "readDeferred": True})
        self.assertFalse(self.fetch(raw)[0])
        c = q.current(NOW)
        self.assertEqual((c["stale"], c["reason"], c["value"]), (True, "unknown", ""))

    def test_row_level_read_deferred_not_fresh(self):
        self.assertFalse(self.fetch(body(account(readDeferred=True)))[0])
        c = q.current(NOW)
        self.assertEqual((c["value"], c["available"], c["stale"], c["reason"]),
                         ("", None, True, "parse_failed"))

    def test_single_clock_not_system_time(self):
        base = 1900000000.0  # 传 N；系统 time.time() 是 NOW，差 7200s，只认传入 now
        raw = body(account(readAt=iso(base + 3600), asOf=iso(base - 10)))
        self.assertFalse(self.fetch(raw, now=base)[0])

    def test_missing_read_at(self):
        self.assertFalse(self.fetch(body(account(readAt=None)))[0])

    def test_old_source_time_not_fresh(self):
        old = iso(NOW - 1000)
        c = self.ok_fetch(body(account(readAt=old, asOf=old)))
        self.assertTrue(c["stale"])
        self.assertGreaterEqual(c["age"], 300)

    def test_read_at_uses_oldest_valid(self):
        c = self.ok_fetch(body(account(readAt=iso(NOW - 10), asOf=iso(NOW - 50))))
        self.assertEqual(c["read_at"], iso(NOW - 50))
        self.assertAlmostEqual(c["age"], 50, delta=1)

    def test_future_read_at_rejected(self):
        self.assertFalse(self.fetch(body(account(readAt=iso(NOW + 3600), asOf=iso(NOW - 10))))[0])

    def test_future_as_of_rejected_even_if_read_at_old(self):
        self.assertFalse(self.fetch(body(account(readAt=iso(NOW - 10), asOf=iso(NOW + 3600))))[0])

    def test_failure_keeps_data_but_stale(self):
        self.ok_fetch(body(account()))
        self.assertFalse(self.fetch("{bad", now=NOW + 10)[0])
        c = q.current(NOW + 10)
        self.assertEqual(c["value"], "150 credits")
        self.assertTrue(c["stale"])
        self.assertEqual(c["reason"], "unknown")

    def test_recovers_after_failure(self):
        self.fetch("{bad")
        self.ok_fetch(body(account()))
        c = q.current(NOW)
        self.assertFalse(c["stale"])
        self.assertEqual(c["reason"], "ok")

    def test_ages_out_by_itself(self):
        self.ok_fetch(body(account()))
        c = q.current(NOW + q.STALE + 1)
        self.assertTrue(c["stale"])
        self.assertEqual(c["reason"], "unknown")

class TBad(Base):
    def test_bad_numbers(self):
        bad = [window(amount="30"), window(limit="200"), window(limit=True), window(amount=-1),
               window(limit=float("inf")), window(limit=float("nan")), window(amount=True),
               window(amount=float("inf"))]
        for w in bad:
            with self.subTest(w=w):
                q._reset()
                self.assertFalse(self.fetch(body(account(windows=[w])))[0])
                self.assertEqual(q.current(NOW)["reason"], "parse_failed")

    def test_identity_and_errors_never_leak(self):
        raw = body(account(user="a@b.com", error="SECRET"))
        self.fetch(raw)
        s = json.dumps(q.current(NOW))
        for needle in ("@", "SECRET", "note", "user", "email", "uid", "Bearer", "token"):
            self.assertNotIn(needle, s)

    def test_errors_not_logged_verbatim(self):
        with mock.patch("urllib.request.build_opener", side_effect=RuntimeError("SECRET key=abc")), \
                mock.patch("sys.stderr") as err:
            q.refresh(NOW)
        self.assertFalse(any("SECRET" in str(a) for a in err.write.call_args_list))

class TTransport(Base):
    def test_timeout(self):
        op = mock.MagicMock()
        op.open.side_effect = TimeoutError("slow")
        with mock.patch("urllib.request.build_opener", return_value=op):
            self.assertFalse(q.refresh(NOW))

    def test_http_error_status(self):
        self.assertFalse(self.fetch("{}", status=500)[0])
        self.assertFalse(self.fetch("{}", status=302)[0])
        self.assertEqual(q.current(NOW)["reason"], "unknown")

    def test_env_proxy_is_ignored(self):
        os.environ["http_proxy"] = "http://evil:1"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), q._NoRedirect())
        self.assertFalse(any(isinstance(h, urllib.request.ProxyHandler) and h.proxies
                             for h in opener.handlers))
        op = mock.MagicMock()
        op.open.return_value = FakeResp(body(account()).encode())
        with mock.patch("urllib.request.build_opener", return_value=op) as build:
            self.assertTrue(q.refresh(NOW))
        self.assertEqual(build.call_args.args[0].proxies, {})

    def test_size_cap(self):
        big = json.dumps({"object": "list", "data": [], "pad": "x" * (q.MAX_BYTES + 10)}).encode()
        self.assertFalse(self.fetch(big)[0])

    def test_fixed_url_timeout_and_no_redirect(self):
        _, op, build = self.fetch(body(account()))
        self.assertEqual(op.open.call_args.args[0].full_url, q.URL)
        self.assertEqual(op.open.call_args.kwargs["timeout"], q.TIMEOUT)
        self.assertTrue(any(isinstance(h, q._NoRedirect) for h in build.call_args.args))

    def test_loop_uses_every_and_models_are_refreshed_even_if_quota_fails(self):
        with mock.patch.object(q.background, "every") as every, mock.patch.object(q, "_started", False):
            q.start()
        step, gap = every.call_args.args
        self.assertEqual(gap, q.EVERY)
        with mock.patch.object(q, "refresh", side_effect=RuntimeError), mock.patch.object(q, "refresh_models") as models, \
                self.assertRaises(RuntimeError):
            step()
        models.assert_called_once_with()

if __name__ == "__main__":
    unittest.main()
