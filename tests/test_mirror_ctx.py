import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
import tower_app.features.web.chat.mirror_ctx as ctx  # noqa: E402
import tower_app.features.web.chat.mirror_sessions_ui as ui  # noqa: E402


def line(i, c, r, side=False, role="assistant"):
    o = {"type": role, "message": {"usage": {"input_tokens": i, "cache_creation_input_tokens": c, "cache_read_input_tokens": r, "output_tokens": 999}}}
    if side:
        o["isSidechain"] = True
    return json.dumps(o)


class CtxTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.f = os.path.join(self.d.name, "t.jsonl")
        self.settings = os.path.join(self.d.name, "settings.json")
        self.enterContext(mock.patch.dict(os.environ, {"TOWER_CLAUDE_SETTINGS": self.settings}))
        if hasattr(ctx, "_PW"):
            ctx._PW.clear()

    def write(self, *ls):
        Path(self.f).write_text("\n".join(ls) + "\n")

    def test_used_sums_three_inputs_of_latest_main_assistant(self):
        self.write(line(1, 2, 3), line(10, 20, 30), line(500, 500, 500, side=True), json.dumps({"type": "user", "message": {"content": "x"}}))
        self.assertEqual(ctx.used(self.f), 60)  # 不含 output_tokens；subagent 行和 user 行不算

    def test_used_cache_follows_file_change(self):
        self.write(line(1, 1, 1))
        self.assertEqual(ctx.used(self.f), 3)
        time.sleep(0.01)
        self.write(line(1, 1, 1), line(5, 5, 5))
        self.assertEqual(ctx.used(self.f), 15)

    def test_card_model_and_effort(self):
        o = json.loads(line(0, 0, 10))
        o["message"]["model"], o["effort"] = "claude-opus-5-5", "medium"
        self.write(json.dumps(o))
        with mock.patch.dict(os.environ, {"TOWER_USAGE_CACHE": os.path.join(self.d.name, "none.json")}):
            c = ctx.card({"agent": "claude", "name": "总管"}, self.f)
        self.assertEqual((c["model"], c["effort"]), ("Opus 5.5", "medium"))
        self.assertEqual((ctx.model_name("claude-fable-5-1"), ctx.model_name("sonnet"), ctx.model_name("")), ("Fable 5.1", "sonnet", ""))
        self.assertIn("function md(d)", ui.page_js() if hasattr(ui, "page_js") else __import__("importlib").import_module("tower_app.features.web.chat.mirror_ui_ring").RING_JS)

    def test_used_missing_or_no_usage(self):
        self.assertIsNone(ctx.used(self.f))
        self.write("not json", json.dumps({"type": "user"}))
        self.assertIsNone(ctx.used(self.f))

    def test_window_not_hardcoded_by_name_and_follows_settings_env(self):
        o = json.loads(line(0, 0, 166_000))
        o["message"]["model"] = "claude-opus-5-5"
        self.write(json.dumps(o))
        with mock.patch.dict(os.environ, {"TOWER_USAGE_CACHE": os.path.join(self.d.name, "none.json")}):
            c_res = ctx.card({"agent": "claude", "name": "总管"}, self.f)
            c_work = ctx.card({"agent": "claude", "name": "#14 丙方寅方"}, self.f)
            self.assertEqual((c_res["win"], c_res["pct"]), (1_000_000, 17))
            self.assertEqual((c_work["win"], c_work["pct"]), (1_000_000, 17))
            self.assertNotIn("win_estimated", c_work)

            # 改全局 settings.json 的 env.CLAUDE_CODE_AUTO_COMPACT_WINDOW，同一会话分母随之变
            Path(self.settings).write_text(json.dumps({"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "350000"}}))
            c_env1 = ctx.card({"agent": "claude", "name": "#14 丙方寅方"}, self.f)
            self.assertEqual((c_env1["win"], c_env1["pct"]), (350_000, 47))
            self.assertNotIn("win_estimated", c_env1)

            Path(self.settings).write_text(json.dumps({"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": 500000}}))
            c_env2 = ctx.card({"agent": "claude", "name": "#14 丙方寅方"}, self.f)
            self.assertEqual((c_env2["win"], c_env2["pct"]), (500_000, 33))

    def test_window_pane_settings_overrides_global_and_supports_file(self):
        Path(self.settings).write_text(json.dumps({"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "500000"}}))
        inline = {"result": {"process_info": {"foreground_processes": [
            {"argv": ["/usr/local/bin/claude", "--model", "sonnet", "--settings",
                      json.dumps({"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "300000"}})], "cwd": self.d.name}
        ]}}}
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout=json.dumps(inline))):
            self.assertEqual(ctx.window({"id": "w1:p1", "name": "个人总管"}, "claude-sonnet-5-5", now=100), 300_000)

        # --settings=<文件路径> 同样支持
        sf = os.path.join(self.d.name, "pane-settings.json")
        Path(sf).write_text(json.dumps({"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "250000"}}))
        by_file = {"result": {"process_info": {"foreground_processes": [
            {"argv": ["/usr/local/bin/claude", f"--settings={sf}"], "cwd": self.d.name}
        ]}}}
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout=json.dumps(by_file))):
            self.assertEqual(ctx.window({"id": "w1:p2", "name": "#9 x"}, "claude-opus-5-5", now=100), 250_000)

        # 非法值回落到全局 settings
        bad = {"result": {"process_info": {"foreground_processes": [
            {"argv": ["/usr/local/bin/claude", "--settings", '{"env":{"CLAUDE_CODE_AUTO_COMPACT_WINDOW":"0"}}'], "cwd": self.d.name}
        ]}}}
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout=json.dumps(bad))):
            self.assertEqual(ctx.window({"id": "w1:p3", "name": "#9 x"}, "claude-opus-5-5", now=100), 500_000)

    def test_window_pane_cache_ttl_and_herdr_errors_degrade(self):
        import subprocess
        inline = {"result": {"process_info": {"foreground_processes": [
            {"argv": ["/usr/local/bin/claude", "--settings", '{"env":{"CLAUDE_CODE_AUTO_COMPACT_WINDOW":"300000"}}']}
        ]}}}
        # 命中会话 --settings 时短路，不读全局 settings；PROC_CACHE_TTL 内命中缓存，过期或换 sid 后重查
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout=json.dumps(inline))) as run, \
                mock.patch.object(ctx, "_global_settings_window", side_effect=AssertionError("should short-circuit")):
            self.assertEqual(ctx.window({"id": "w1:cache", "sid": "s1"}, "claude-opus-5-5", now=100), 300_000)
            self.assertEqual(ctx.window({"id": "w1:cache", "sid": "s1"}, "claude-opus-5-5", now=210), 300_000)
            self.assertEqual(run.call_count, 1)
            self.assertEqual(ctx.window({"id": "w1:cache", "sid": "s1"}, "claude-opus-5-5", now=221), 300_000)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(ctx.window({"id": "w1:cache", "sid": "s2"}, "claude-opus-5-5", now=222), 300_000)
            self.assertEqual(run.call_count, 3)

        # herdr 超时 / 非 0 / 畸形 JSON（null / [] / 非法串）安全降级到模型窗口
        for idx, effect in enumerate((
            subprocess.TimeoutExpired(["herdr"], 2),
            mock.Mock(returncode=1, stdout=""),
            mock.Mock(returncode=0, stdout="null"),
            mock.Mock(returncode=0, stdout="[]"),
            mock.Mock(returncode=0, stdout='{"result": []}'),
            mock.Mock(returncode=0, stdout="not-json"),
        )):
            side = effect if isinstance(effect, Exception) else None
            ret = None if side else effect
            with mock.patch("subprocess.run", side_effect=side, return_value=ret):
                self.assertEqual(ctx.window({"id": f"w1:err{idx}"}, "claude-opus-5-5", now=200), 1_000_000)

    def test_window_model_1m_vs_standard_and_fallback_estimated(self):
        for model, want in (
            ("claude-opus-4-6[1m]", 1_000_000),
            ("claude-sonnet-4-6[1m]", 1_000_000),
            ("claude-opus-5-5", 1_000_000),
            ("claude-sonnet-5-5", 1_000_000),
            ("claude-fable-5-1", 1_000_000),
            ("claude-opus-4-6", 200_000),
            ("claude-sonnet-4-6", 200_000),
            ("claude-haiku-4-5", 200_000),
            ("claude-haiku-5-5", 200_000),
        ):
            self.assertEqual(ctx.window_info({"name": "x"}, model), (want, False), model)
        # 未知模型或无模型 -> 兜底 200K 且标记估算
        self.assertEqual(ctx.window_info({"name": "x"}, ""), (200_000, True))
        self.assertEqual(ctx.window_info({"name": "x"}, "claude-unknown-x"), (200_000, True))

        self.write(line(0, 0, 100_000))  # 无 model 字段 -> 兜底估算
        with mock.patch.dict(os.environ, {"TOWER_USAGE_CACHE": os.path.join(self.d.name, "none.json")}):
            c = ctx.card({"agent": "claude", "name": "#14 x"}, self.f)
        self.assertEqual((c["used"], c["win"], c["pct"], c.get("win_estimated")), (100_000, 200_000, 50, True))
        ring_js = __import__("importlib").import_module("tower_app.features.web.chat.mirror_ui_ring").RING_JS
        self.assertIn("win_estimated", ring_js)
        self.assertIn("估算", ring_js)

    def test_card_pct_and_missing_quota(self):
        o = json.loads(line(0, 0, 212_000))
        o["message"]["model"] = "claude-opus-5-5"
        self.write(json.dumps(o))
        Path(self.settings).write_text(json.dumps({"env": {"CLAUDE_CODE_AUTO_COMPACT_WINDOW": "400000"}}))
        with mock.patch.dict(os.environ, {"TOWER_USAGE_CACHE": os.path.join(self.d.name, "none.json")}):
            c = ctx.card({"agent": "claude", "name": "#14 x"}, self.f)
        self.assertEqual((c["used"], c["win"], c["pct"]), (212_000, 400_000, 53))
        self.assertIsNone(c["five"])  # Claude 额度缓存没有 -> 保留键，前端显示「—」
        self.assertIsNone(c["seven"])

    def test_card_with_quota(self):
        self.write(line(0, 0, 1000))
        cache = os.path.join(self.d.name, "u.json")
        Path(cache).write_text(json.dumps({"timestamp": time.time() * 1000, "data": {
            "fiveHour": 37, "sevenDay": 59, "sevenDayResetAt": "2099-10-21T00:00:00Z"}}))
        with mock.patch.dict(os.environ, {"TOWER_USAGE_CACHE": cache}):
            c = ctx.card({"agent": "claude", "name": "总管"}, self.f)
        self.assertEqual((c["five"]["pct"], c["seven"]["pct"], c["pct"]), (37, 59, 0))
        self.assertRegex(c["seven"]["left"], r"^\d+d( \d+h)?$")  # 写法同 claude-hud：剩余时间
        self.assertEqual(c["five"]["left"], "")  # 5 小时重置时间缓存里没有 -> 空，只显示百分比

    def test_left_matches_hud_format(self):
        iso = lambda sec: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(1_000_000 + sec))
        for sec, want in ((60 * 42, "42m"), (3600 * 2 + 60 * 42, "2h 42m"), (3600 * 2, "2h"), (86400 + 3600 * 5, "1d 5h"), (86400, "1d"), (-5, "")):
            self.assertEqual(ctx._left(iso(sec), 1_000_000), want)

    def test_other_agents_have_no_ring(self):
        self.write(line(1, 1, 1))
        self.assertIsNone(ctx.card({"agent": "opencode", "name": "x"}, self.f))
        self.assertIsNone(ctx.card({"agent": "claude", "name": "x"}, None))

    def test_card_includes_transcript_git_and_hides_failed_lookup(self):
        self.write(line(1, 1, 1))
        git = {"branch": "main", "dirty": False, "stats": {}, "text": "main"}
        with mock.patch("tower_plugins.git_changes.mirror_git.info", return_value=git) as info:
            self.assertEqual(ctx.card({"agent": "claude", "name": "x"}, self.f)["git"], git)
            info.assert_called_once_with(self.f)
        with mock.patch("tower_plugins.git_changes.mirror_git.info", return_value=None):
            self.assertIsNone(ctx.card({"agent": "claude", "name": "x"}, self.f)["git"])

    def test_pct_capped_and_ui_wired(self):
        self.write(line(0, 0, 900_000))
        self.assertEqual(ctx.card({"agent": "claude", "name": "总管"}, self.f)["pct"], 100)
        self.assertIn('id="ctxr"', ui.SAY)
        self.assertIn("hooks.push(function(d){if(\"ring\" in d)ring(d.ring)})", ui.JS)
        self.assertIn(".ctxr.hi{--rc:var(--old)}", ui.CSS)
        self.assertIn("white-space:nowrap", ui.CSS)  # 卡片标签不许被挤成竖排
        self.assertIn("min-width:230px", ui.CSS)
        self.assertIn("p>=90?\"hi\":p>=50?\"mid\"", ui.JS)  # 阈值同 claude-hud


class CodexCtxTest(unittest.TestCase):
    write = CtxTest.write

    def setUp(self):
        CtxTest.setUp(self)
        self.pane = dict(agent="codex", sid="test-sid", name="Codex")
        self.turn = dict(type="turn_context", payload=dict(model="gpt-6.1-sol", effort="high", cwd=self.d.name))
        self.info = dict(last_token_usage=dict(total_tokens=142_000),
                         total_token_usage=dict(total_tokens=9_000_000), model_context_window=272_000)
        self.limits = dict(primary=dict(used_percent=37, window_minutes=10080, resets_at=1_007_200), secondary=None)
        import tower_plugins.quota.mirror_usage as _usage
        self.enterContext(mock.patch.object(_usage, "quota", side_effect=AssertionError("Claude quota")))

    def rollout(self, info=True, limits=True, *extra):
        token = dict(type="event_msg", payload=dict(type="token_count", info=self.info if info else None,
                                                   rate_limits=self.limits if limits else None))
        self.write(*(json.dumps(x) for x in (self.turn, token, *extra)))

    def test_codex_card_uses_last_usage_and_weekly_quota(self):
        self.rollout()
        with mock.patch("tower_plugins.git_changes.mirror_git.info", return_value={"text": "current-branch"}):
            c = ctx.card(self.pane, self.f, now=1_000_000)
        self.assertIsNotNone(c)
        self.assertEqual((c["pct"], c["used"], c["win"]), (50, 142_000, 272_000))
        self.assertEqual((c["model"], c["effort"]), ("GPT-6.1-Sol", "high"))
        self.assertEqual(c["seven"], dict(pct=37, left="2h"))
        self.assertNotIn("five", c)
        self.assertEqual(c["git"], {"text": "current-branch"})

    def test_codex_null_info_and_partial_tail_fall_back(self):
        self.rollout(True, True, dict(type="event_msg", payload=dict(type="token_count", info=None)),
                     dict(type="response_item", payload=dict(text="x" * (ctx.TAIL + 1))))
        with open(self.f, "a") as f:
            f.write('{"type":')
        self.assertEqual(ctx.card(self.pane, self.f, now=1_000_000)["pct"], 50)

    def test_codex_no_quota_or_non_weekly_primary(self):
        for limits in (None, dict(primary=None, secondary=None),
                       dict(primary=dict(used_percent=20, window_minutes=300))):
            self.limits = limits
            self.rollout()
            c = ctx.card(self.pane, self.f)
            self.assertIsNotNone(c)
            self.assertNotIn("five", c)
            self.assertIsNone(c["seven"])

    def test_codex_context_bounds_and_missing_usage(self):
        for total, win, expected in ((0, 272_000, 0), (900_000, 272_000, 100), (1, 12_000, None)):
            self.info.update(last_token_usage=dict(total_tokens=total), model_context_window=win)
            self.rollout()
            c = ctx.card(self.pane, self.f)
            self.assertEqual(c["pct"] if c else None, expected)
        self.rollout(False)
        self.assertIsNone(ctx.card(self.pane, self.f))

    def canonical_rollout(self):
        root = Path(self.d.name) / "2026/10/26"
        root.mkdir(parents=True)
        self.f = str(root / "rollout-test-test-sid.jsonl")
        self.rollout()

    def test_codex_canonical_and_desktop_paths(self):
        self.canonical_rollout()
        with mock.patch.dict(os.environ, TOWER_CODEX_SESSIONS=self.d.name):
            for pane in (self.pane, dict(self.pane, source="desktop", transcript=self.f)):
                c = ctx.card(pane, "codex-canonical:test-sid")
                self.assertIsNotNone(c)
                self.assertEqual(c["pct"], 50)
            self.assertIsNone(ctx.card(dict(self.pane, sid="missing"), "codex-canonical:missing"))

    def test_codex_git_uses_latest_turn_cwd_and_resolves_canonical(self):
        from tower_plugins.git_changes import mirror_git

        self.canonical_rollout()
        later = dict(type="turn_context", payload=dict(cwd="/tmp/latest-codex-worktree"))
        with open(self.f, "a") as f:
            f.write(json.dumps(later) + "\n")
            f.write(json.dumps(dict(type="response_item", payload=dict(text="x" * (ctx.TAIL + 1)))) + "\n")
        with mock.patch.dict(os.environ, TOWER_CODEX_SESSIONS=self.d.name), \
                mock.patch.object(mirror_git, "_read", return_value={"text": "live"}) as read:
            self.assertEqual(mirror_git.info("codex-canonical:test-sid"), {"text": "live"})
            read.assert_called_once_with("/tmp/latest-codex-worktree")

    def test_codex_canonical_evidence_keeps_written_files(self):
        import tower_plugins.git_changes.mirror_git as mirror_git
        self.canonical_rollout()
        code = 'tools.apply_patch("*** Begin Patch\\n*** Update File: /tmp/latest-codex-worktree/a.py\\n@@\\n-1\\n+2\\n*** End Patch")'
        with open(self.f, "a") as f:
            f.write(json.dumps(dict(type="turn_context", payload=dict(cwd="/tmp/latest-codex-worktree"))) + "\n")
            f.write(json.dumps(dict(type="response_item", payload=dict(
                type="custom_tool_call", call_id="c1", name="exec", status="completed", input=code))) + "\n")
        with mock.patch.dict(os.environ, TOWER_CODEX_SESSIONS=self.d.name):
            cwd, strong, _weak = mirror_git.evidence("codex-canonical:test-sid")
        self.assertEqual(cwd, "/tmp/latest-codex-worktree")
        self.assertIn("/tmp/latest-codex-worktree/a.py", [p for p, _ in strong])

    def test_git_path_object_and_malformed_turn_remain_safe(self):
        from tower_plugins.git_changes import mirror_git

        self.rollout(True, True, dict(type="turn_context", payload=["broken"]))
        self.assertEqual(mirror_git._cwd(Path(self.f)), self.d.name)
        self.assertEqual(mirror_git._cwd(self.f), self.d.name)
        self.assertEqual(ctx.card(self.pane, Path(self.f))["pct"], 50)

    def test_codex_cache_refreshes_and_zero_quota_has_no_expired_reset(self):
        self.rollout()
        self.assertEqual(ctx.card(self.pane, self.f, now=1_000_000)["pct"], 50)
        self.info["last_token_usage"]["total_tokens"] = 38_000
        self.limits["primary"].update(used_percent=0, resets_at=999_999)
        self.rollout()
        c = ctx.card(self.pane, self.f, now=1_000_000)
        self.assertEqual(c["pct"], 10)
        self.assertEqual(c["seven"], dict(pct=0, left=""))


if __name__ == "__main__":
    unittest.main()
