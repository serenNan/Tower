"""mirror_codex_pool 单测：取数只读、密钥不出云端、解析脱敏、卡片渲染与过期降级。"""
import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.quota.mirror_codex_pool as p  # noqa: E402

NOW = 1_796_180_000.0

RAW = {"current": "a1", "strategy": "drain", "fallback": {"name": "azure", "requests": 1},
       "accounts": [
           {"name": "a1", "state": "in_use", "plan": "prolite", "available": True, "needsRelogin": False,
            "usedPercent": 3, "windowMinutes": 10080, "resetAt": "2026-12-09T03:01:00.000Z",
            "resetCredits": 1, "checkedAt": "2026-12-02T03:47:21.719Z", "email": "x@y.z"},
           {"name": "a2", "state": "relogin", "plan": "prolite", "available": False, "needsRelogin": True,
            "usedPercent": None, "resetCredits": 2},
       ]}


class Cmd(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = mock.patch.dict(os.environ, {
            "TOWER_LOCAL_ENV": str(Path(self.tmp.name) / "tower.env"),
            "TOWER_CODEX_POOL_SSH": "root@pool.example",
        })
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_disabled_via_local_env_file(self):
        env_file = Path(self.tmp.name) / "tower.env"
        env_file.write_text("TOWER_CODEX_POOL_SSH=off\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TOWER_CODEX_POOL_SSH", None)
            self.assertTrue(p.disabled())
            self.assertIsNone(p._command())
            self.assertEqual(p.current(), {"disabled": True})

    def test_not_configured_means_disabled(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("TOWER_CODEX_POOL_SSH", None)
            self.assertTrue(p.disabled())

    def test_remote_command_is_read_only_and_keeps_key_on_server(self):
        cmd = p._command()
        self.assertEqual(cmd[0], "ssh")
        self.assertIn("-n", cmd)
        remote = cmd[-1]
        self.assertIn("docker exec", remote)
        self.assertIn("/v1/pool", remote)
        self.assertIn("CXP_API_KEYS", remote)          # 密钥在容器里现读
        self.assertNotIn("sk-", remote)
        for w in ("/pool/refresh", "/pool/switch", "POST", "redeem", "consume"):
            self.assertNotIn(w, remote)

    def test_remote_command_survives_shell_parsing(self):
        import shlex
        argv = shlex.split(p._command()[-1])
        self.assertEqual(argv[:4], ["docker", "exec", "codex-pool", "node"])
        self.assertEqual(argv[-1], p._JS)

    def test_disabled_by_env(self):
        with mock.patch.dict(os.environ, {"TOWER_CODEX_POOL_SSH": "off"}):
            self.assertIsNone(p._command())


class Parse(unittest.TestCase):
    def test_keeps_only_whitelisted_fields(self):
        d = p.parse(json.dumps(RAW))
        self.assertEqual(d["current"], "a1")
        self.assertEqual(d["accounts"][0]["used"], 3)
        self.assertNotIn("email", json.dumps(d))

    def test_garbage_is_none(self):
        self.assertIsNone(p.parse("not json"))
        self.assertIsNone(p.parse(json.dumps({"accounts": "x"})))
        self.assertIsNone(p.parse(json.dumps({"accounts": []})))   # 网关报错时的空号池

    def test_js_fails_on_http_error(self):
        self.assertIn("r.ok", p._JS)


class Refresh(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "TOWER_CODEX_POOL_SSH": "root@pool.example",
            "TOWER_LOCAL_ENV": str(Path(self.tmp.name) / "tower.env"),
            "TOWER_CODEX_POOL_FILE": str(Path(self.tmp.name) / "pool.json"),
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_off_switch_skips_refresh_and_returns_disabled(self):
        with mock.patch.dict(os.environ, {"TOWER_CODEX_POOL_SSH": "off"}), \
                mock.patch.object(p.subprocess, "run") as run:
            self.assertFalse(p.refresh())
            self.assertEqual(p.current(), {"disabled": True})
            run.assert_not_called()

    def test_ok_writes_cache(self):
        out = subprocess.CompletedProcess([], 0, stdout=json.dumps(RAW), stderr="")
        with mock.patch.object(p.subprocess, "run", return_value=out):
            self.assertTrue(p.refresh())
        cur = p.current()
        self.assertEqual(cur["data"]["accounts"][1]["credits"], 2)
        self.assertFalse(cur["stale"])

    def test_failure_keeps_old_cache(self):
        p._cache().write_text(json.dumps(p.parse(json.dumps(RAW))))
        bad = subprocess.CompletedProcess([], 255, stdout="", stderr="timeout")
        with mock.patch.object(p.subprocess, "run", return_value=bad):
            self.assertFalse(p.refresh())
        self.assertEqual(p.current()["data"]["current"], "a1")

    def test_start_idempotent_and_off_switch(self):
        with mock.patch.object(p, "_started", False), mock.patch.object(p.threading, "Thread") as th:
            p.start(); p.start()
            self.assertEqual(th.call_count, 1)
        with mock.patch.object(p, "_started", False), mock.patch.object(p.threading, "Thread") as th, \
                mock.patch.dict(os.environ, {"TOWER_CODEX_POOL_SSH": "off"}):
            p.start()
            th.assert_not_called()

    def test_timeout_does_not_raise(self):
        with mock.patch.object(p.subprocess, "run", side_effect=subprocess.TimeoutExpired("ssh", 1)):
            self.assertFalse(p.refresh())


class Card(unittest.TestCase):
    def cur(self, age=60):
        return {"data": p.parse(json.dumps(RAW)), "age": age, "stale": age > p.STALE, "at": NOW - age}

    def test_card_shows_usage_credits_and_relogin(self):
        html = p.card(self.cur(), NOW)
        self.assertIn("Codex 号池", html)
        self.assertIn("a1", html)
        self.assertIn("3%", html)
        self.assertIn("重置卡 3 张", html)
        self.assertIn("需重新登录", html)
        self.assertIn("在用 a1", html)

    def test_account_name_is_escaped(self):
        cur = self.cur()
        cur["data"]["accounts"][0]["name"] = "<script>x</script>"
        html = p.card(cur, NOW)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_earliest_reset_parsed_not_string_sorted(self):
        cur = self.cur()
        cur["data"]["accounts"][0]["reset_at"] = "2026-12-09T03:00:00+08:00"   # 实际早于下一条
        cur["data"]["accounts"][1]["reset_at"] = "2026-12-08T20:00:00Z"
        import tower_plugins.quota.mirror_quota as q
        self.assertIn(q._when(p._ts("2026-12-09T03:00:00+08:00"), NOW), p.card(cur, NOW))

    def test_missing_cache_is_unknown(self):
        html = p.card(None, NOW)
        self.assertIn("Codex 号池", html)
        self.assertIn("未读到", html)

    def test_stale_marked(self):
        html = p.card(self.cur(age=p.STALE + 10), NOW)
        self.assertIn('class="qc st"', html)
        self.assertIn("前的数", html)

    def test_disabled_card_shows_stopped(self):
        html = p.card({"disabled": True}, NOW)
        self.assertIn("Codex 号池", html)
        self.assertIn("已停用", html)
        self.assertNotIn('class="qc st"', html)


if __name__ == "__main__":
    unittest.main()
