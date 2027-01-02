"""mirror_quota_refresh 单测：只收空对象、三个采集器各自成败、都失败时 503。
refresh 全部 mock，不真跑 bunx / agy。"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills/central-hub/scripts"))

import tower_plugins.quota.mirror_quota_refresh as r


class FakeAgy:
    def __init__(self, ok=True, boom=False):
        self.ok, self.boom, self.calls = ok, boom, 0

    def refresh(self, now=None):
        self.calls += 1
        if self.boom:
            raise RuntimeError("boom")
        return self.ok


class QuotaRefreshTest(unittest.TestCase):
    def setUp(self):
        self.agy = FakeAgy()
        self.old = r.mirror_agy_quota
        self.addCleanup(setattr, r, "mirror_agy_quota", self.old)
        r.mirror_agy_quota = self.agy

    def call(self, data, cost, daily, sessions=False):
        with mock.patch.object(r.mirror_usage, "refresh", return_value=cost) as cu, \
                mock.patch.object(r.mirror_daily_usage, "refresh", return_value=daily) as du, \
                mock.patch.object(r.mirror_session_days, "refresh", return_value=sessions):
            code, body = r.post(data)
        return code, body, cu, du

    def test_rejects_non_empty_payload(self):
        code, body, cu, du = self.call({"x": 1}, True, True)
        self.assertEqual((code, body), (400, "bad request"))
        cu.assert_not_called(), du.assert_not_called()

    def test_rejects_non_dict(self):
        self.assertEqual(r.post([1]), (400, "bad request"))

    def test_both_ok(self):
        code, body, cu, du = self.call({}, True, True)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"cost": True, "daily": True, "agy": True, "sessions": False})
        self.assertEqual(self.agy.calls, 1)
        cu.assert_called_once(), du.assert_called_once()

    def test_partial_ok_still_200(self):
        code, body, _, _ = self.call({}, True, False)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"cost": True, "daily": False, "agy": True, "sessions": False})

    def test_both_failed_is_503(self):
        self.agy.ok = False
        self.assertEqual(self.call({}, False, False)[0], 503)

    def test_agy_alone_ok_is_200(self):
        code, body, _, _ = self.call({}, False, False)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"cost": False, "daily": False, "agy": True, "sessions": False})

    def test_agy_exception_does_not_5xx(self):
        self.agy.boom = True
        code, body, _, _ = self.call({}, True, True)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"cost": True, "daily": True, "agy": False, "sessions": False})

    def test_agy_module_missing_is_skipped(self):
        r.mirror_agy_quota = None
        code, body, _, _ = self.call({}, True, False)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"cost": True, "daily": False, "agy": False, "sessions": False})

    def test_exception_in_one_collector_does_not_5xx(self):
        with mock.patch.object(r.mirror_usage, "refresh", side_effect=RuntimeError("boom")), \
                mock.patch.object(r.mirror_daily_usage, "refresh", return_value=True), \
                mock.patch.object(r.mirror_session_days, "refresh", side_effect=RuntimeError("boom")):
            code, body = r.post({})
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"cost": False, "daily": True, "agy": True, "sessions": False})


    def test_sessions_alone_ok_is_200(self):
        self.agy.ok = False
        code, body, _, _ = self.call({}, False, False, sessions=True)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["sessions"], True)


if __name__ == "__main__":
    unittest.main()
