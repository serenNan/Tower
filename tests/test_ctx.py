"""ctx.py 的单测: 用临时假 jsonl 跑,不碰真实 transcript。"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from tower_app import ctx


def _asst(inp, create, read, sidechain=False):
    return {"type": "assistant", "isSidechain": sidechain,
            "message": {"usage": {"input_tokens": inp,
                                  "cache_creation_input_tokens": create,
                                  "cache_read_input_tokens": read}}}


def _jsonl(records):
    f = tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8")
    for r in records:
        f.write(json.dumps(r) + "\n")
    f.close()
    return f.name


class TestLastUsage(unittest.TestCase):
    def setUp(self):
        self.paths = []

    def tearDown(self):
        for p in self.paths:
            os.unlink(p)

    def _write(self, records):
        p = _jsonl(records)
        self.paths.append(p)
        return p

    def test_takes_the_last_assistant_message(self):
        p = self._write([_asst(1, 1, 1), {"type": "user", "message": {}}, _asst(9, 9, 9)])
        self.assertEqual(ctx.last_usage(p)["input_tokens"], 9)

    def test_skips_subagent_and_non_assistant(self):
        p = self._write([_asst(5, 5, 5), _asst(7, 7, 7, sidechain=True),
                         {"type": "user", "message": {"usage": {"input_tokens": 8}}}])
        self.assertEqual(ctx.last_usage(p)["input_tokens"], 5)

    def test_survives_partial_json_lines(self):
        p = self._write([_asst(3, 3, 3)])
        with open(p, "a", encoding="utf-8") as f:
            f.write('{"type":"assistant","message":{"usa\n')   # 写了一半的行
        self.assertEqual(ctx.last_usage(p)["input_tokens"], 3)

    def test_returns_none_when_no_usage(self):
        p = self._write([{"type": "user", "message": {}}])
        self.assertIsNone(ctx.last_usage(p))

    def test_finds_usage_beyond_first_chunk(self):
        """首块读不到就要往前扩,不能直接放弃。"""
        filler = [{"type": "user", "message": {}, "pad": "x" * 4000} for _ in range(200)]
        p = self._write([_asst(4, 4, 4)] + filler)
        self.assertGreater(os.path.getsize(p), 256 << 10)
        self.assertEqual(ctx.last_usage(p)["input_tokens"], 4)


class TestLine(unittest.TestCase):
    """只测上下文那半句:把额度缓存指到不存在的路径,免得读到本机真实额度。"""

    def setUp(self):
        os.environ["TOWER_USAGE_CACHE"] = os.path.join(tempfile.gettempdir(), "no-such-usage.json")

    def tearDown(self):
        os.environ.pop("TOWER_USAGE_CACHE", None)

    def test_percent(self):
        # 32 + 658 + 104783 = 105473 ≈ 10.5% of 1M → 已用 11%
        u = _asst(32, 658, 104783)["message"]["usage"]
        self.assertEqual(ctx.line(u), "_上下文已用 11%_")

    def test_narrow_window(self):
        u = _asst(0, 0, 100_000)["message"]["usage"]
        self.assertEqual(ctx.line(u, 200_000), "_上下文已用 50%_")

    def test_red_dot_only_when_nearly_full(self):
        self.assertTrue(ctx.line(_asst(0, 0, 900_000)["message"]["usage"]).startswith("🔴 "))
        self.assertFalse(ctx.line(_asst(0, 0, 500_000)["message"]["usage"]).startswith("🔴 "))

    def test_never_negative(self):
        u = _asst(0, 0, 3_000_000)["message"]["usage"]
        self.assertIn("已用 100%", ctx.line(u))

    def test_output_is_markdownv2_safe(self):
        """整行只允许出现斜体标记,不能有未转义的保留字符。"""
        text = ctx.line(_asst(32, 658, 104783)["message"]["usage"])
        body = text.strip("_")
        self.assertFalse(set(body) & set(r"_*[]()~`>#+-=|{}.!\\"))

    def test_missing_keys_count_as_zero(self):
        self.assertEqual(ctx.line({"input_tokens": 500_000}), "_上下文已用 50%_")


class TestQuota(unittest.TestCase):
    """周额度: 从 claude-hud 的 usage 缓存读, 读不到就当没有, 绝不阻断上下文那行。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, ".usage-cache.json")
        os.environ["TOWER_USAGE_CACHE"] = self.path

    def tearDown(self):
        os.environ.pop("TOWER_USAGE_CACHE", None)

    def _write(self, obj):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def test_reads_seven_day_and_returns_remaining(self):
        self._write({"data": {"sevenDay": 35}})
        self.assertEqual(ctx.quota_used(), 35)

    def test_falls_back_to_last_good_data(self):
        self._write({"data": None, "lastGoodData": {"sevenDay": 20}})
        self.assertEqual(ctx.quota_used(), 20)

    def test_missing_file_returns_none(self):
        os.environ["TOWER_USAGE_CACHE"] = os.path.join(self.dir, "nope.json")
        self.assertIsNone(ctx.quota_used())

    def test_corrupt_file_returns_none(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertIsNone(ctx.quota_used())

    def test_line_appends_quota_when_available(self):
        self._write({"data": {"sevenDay": 35}})
        u = _asst(0, 0, 500_000)["message"]["usage"]
        self.assertEqual(ctx.line(u), "_上下文已用 50% · 周额度已用 35%_")

    def test_line_omits_quota_when_unavailable(self):
        os.environ["TOWER_USAGE_CACHE"] = os.path.join(self.dir, "nope.json")
        u = _asst(0, 0, 500_000)["message"]["usage"]
        self.assertEqual(ctx.line(u), "_上下文已用 50%_")

    def test_line_stays_markdownv2_safe_with_quota(self):
        self._write({"data": {"sevenDay": 35}})
        body = ctx.line(_asst(0, 0, 500_000)["message"]["usage"]).strip("_")
        self.assertFalse(set(body) & set(r"_*[]()~`>#+-=|{}.!\\"))

    def test_red_dot_when_quota_nearly_gone(self):
        self._write({"data": {"sevenDay": 92}})   # 只剩 8% 可用
        self.assertTrue(ctx.line(_asst(0, 0, 100)["message"]["usage"]).startswith("🔴 "))


class TestFindTranscript(unittest.TestCase):
    def test_cwd_maps_to_dashed_project_dir(self):
        got = ctx.find_transcript(session="abc", cwd="/Users/x/Projects/Tower")
        self.assertTrue(got.endswith("/-Users-x-Projects-Tower/abc.jsonl"), got)


def _model_record(model):
    return {"type": "assistant", "isSidechain": False,
            "message": {"model": model, "usage": {"input_tokens": 1}}}


class TestModelDisplay(unittest.TestCase):
    def test_known_prefixes(self):
        self.assertEqual(ctx._model_display("claude-opus-5"), "Opus 5")
        self.assertEqual(ctx._model_display("claude-sonnet-5"), "Sonnet 5")
        self.assertEqual(ctx._model_display("claude-fable-5-1"), "Fable 5.1")
        self.assertEqual(ctx._model_display("claude-haiku-4-5-20260101"), "Haiku 4.5")

    def test_strips_bracket_suffix(self):
        self.assertEqual(ctx._model_display("claude-opus-5[1m]"), "Opus 5")

    def test_opus_5_5_not_swallowed_by_opus_5_prefix(self):
        self.assertEqual(ctx._model_display("claude-opus-5-5"), "Opus 5.5")
        self.assertEqual(ctx._model_display("claude-opus-5-5[1m]"), "Opus 5.5")

    def test_5_5_family_and_fable_5_2_not_swallowed_by_shorter_prefix(self):
        for raw, want in (("claude-fable-5-2", "Fable 5.2"), ("claude-fable-5-2[1m]", "Fable 5.2"),
                          ("claude-sonnet-5-5", "Sonnet 5.5"), ("claude-haiku-5-5", "Haiku 5.5"),
                          ("claude-opus-5-5", "Opus 5.5")):
            self.assertEqual(ctx._model_display(raw), want)

    def test_unknown_model_returned_as_is(self):
        self.assertEqual(ctx._model_display("claude-something-new"), "claude-something-new")

    def test_none_or_empty_returns_none(self):
        self.assertIsNone(ctx._model_display(None))
        self.assertIsNone(ctx._model_display(""))


class TestLastModel(unittest.TestCase):
    def setUp(self):
        self.paths = []

    def tearDown(self):
        for p in self.paths:
            os.unlink(p)

    def _write(self, records):
        p = _jsonl(records)
        self.paths.append(p)
        return p

    def test_reads_last_main_assistant_model(self):
        p = self._write([_model_record("claude-sonnet-5"), _model_record("claude-opus-5")])
        self.assertEqual(ctx._last_model(p), "claude-opus-5")

    def test_skips_sidechain(self):
        p = self._write([_model_record("claude-opus-5"),
                          {**_model_record("claude-sonnet-5"), "isSidechain": True}])
        self.assertEqual(ctx._last_model(p), "claude-opus-5")

    def test_none_path_returns_none(self):
        self.assertIsNone(ctx._last_model(None))


class TestEffort(unittest.TestCase):
    def _ps_out(self, ppid, args):
        return f"{ppid} {args}\n"

    def test_finds_effort_on_direct_claude_ancestor(self):
        with mock.patch.object(ctx.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout=self._ps_out(1, "claude --effort medium"))
            self.assertEqual(ctx._effort(123), "medium")

    def test_parses_equals_sign_form(self):
        with mock.patch.object(ctx.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout=self._ps_out(1, "claude --effort=high"))
            self.assertEqual(ctx._effort(123), "high")

    def test_climbs_multiple_hops_to_find_claude(self):
        outs = [self._ps_out(50, "python3 tg_topic_push.py"),
                self._ps_out(1, "claude --effort low")]
        with mock.patch.object(ctx.subprocess, "run", side_effect=[
                mock.Mock(stdout=outs[0]), mock.Mock(stdout=outs[1])]):
            self.assertEqual(ctx._effort(999), "low")

    def test_no_claude_ancestor_falls_back_to_settings(self):
        with mock.patch.object(ctx.subprocess, "run",
                                return_value=mock.Mock(stdout="")), \
             mock.patch.object(ctx, "_settings_effort", return_value="medium"):
            self.assertEqual(ctx._effort(123), "medium")

    def test_claude_ancestor_without_effort_flag_falls_back_to_settings(self):
        with mock.patch.object(ctx.subprocess, "run") as run:
            run.return_value = mock.Mock(stdout=self._ps_out(1, "claude"))
            with mock.patch.object(ctx, "_settings_effort", return_value="high"):
                self.assertEqual(ctx._effort(123), "high")

    def test_ps_exception_falls_back_to_settings(self):
        with mock.patch.object(ctx.subprocess, "run", side_effect=OSError("no ps")), \
             mock.patch.object(ctx, "_settings_effort", return_value="low"):
            self.assertEqual(ctx._effort(123), "low")

    def test_nothing_found_returns_none(self):
        with mock.patch.object(ctx.subprocess, "run",
                                return_value=mock.Mock(stdout="")), \
             mock.patch.object(ctx, "_settings_effort", return_value=None):
            self.assertIsNone(ctx._effort(123))


class TestSettingsEffort(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "settings.json")
        os.environ["TOWER_CLAUDE_SETTINGS"] = self.path

    def tearDown(self):
        os.environ.pop("TOWER_CLAUDE_SETTINGS", None)

    def test_reads_top_level_effort_level(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"effortLevel": "medium"}, f)
        self.assertEqual(ctx._settings_effort(), "medium")

    def test_missing_file_returns_none(self):
        os.environ["TOWER_CLAUDE_SETTINGS"] = os.path.join(self.dir, "nope.json")
        self.assertIsNone(ctx._settings_effort())

    def test_corrupt_file_returns_none(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertIsNone(ctx._settings_effort())


class TestFolder(unittest.TestCase):
    def test_basename_of_cwd(self):
        self.assertEqual(ctx._folder("/Users/x/Projects/Tower"), "Tower")

    def test_trailing_slash_stripped(self):
        self.assertEqual(ctx._folder("/Users/x/Projects/Tower/"), "Tower")

    def test_none_returns_none(self):
        self.assertIsNone(ctx._folder(None))
        self.assertIsNone(ctx._folder(""))


class TestStatusLine(unittest.TestCase):
    def setUp(self):
        self.paths = []

    def tearDown(self):
        for p in self.paths:
            os.unlink(p)

    def _write(self, records):
        p = _jsonl(records)
        self.paths.append(p)
        return p

    def test_all_parts_present(self):
        p = self._write([_model_record("claude-opus-5")])
        with mock.patch.object(ctx, "_effort", return_value="medium"), \
            mock.patch.object(ctx, "quota_used", return_value=82):
            got = ctx.status_line(p, "/Users/x/Projects/Tower", pid=1)
        self.assertEqual(got, "🤖 Opus 5  🧠 medium  📁 Tower  ⚡ 0%  📅 82%")

    def test_low_left_keeps_red_dot_in_front(self):
        p = self._write([_model_record("claude-opus-5")])
        with mock.patch.object(ctx, "_effort", return_value="medium"), \
             mock.patch.object(ctx, "quota_used", return_value=90):
            got = ctx.status_line(p, "/Users/x/Projects/Tower", pid=1)
        self.assertEqual(got, "🔴 🤖 Opus 5  🧠 medium  📁 Tower  ⚡ 0%  📅 90%")

    def test_missing_effort_omits_that_segment(self):
        p = self._write([_model_record("claude-opus-5")])
        with mock.patch.object(ctx, "_effort", return_value=None), \
             mock.patch.object(ctx, "quota_used", return_value=None):
            got = ctx.status_line(p, "/Users/x/Projects/Tower", pid=1)
        self.assertEqual(got, "🤖 Opus 5  📁 Tower  ⚡ 0%")

    def test_missing_model_omits_that_segment(self):
        with mock.patch.object(ctx, "_effort", return_value="high"):
            got = ctx.status_line(None, "/Users/x/Projects/Tower", pid=1)
        self.assertEqual(got, "🧠 high  📁 Tower")

    def test_all_missing_returns_empty_string(self):
        with mock.patch.object(ctx, "_effort", return_value=None):
            got = ctx.status_line(None, None, pid=1)
        self.assertEqual(got, "")

    def test_default_pid_is_getppid(self):
        p = self._write([_model_record("claude-opus-5")])
        with mock.patch.object(ctx, "_effort", return_value=None) as eff, \
             mock.patch.object(ctx.os, "getppid", return_value=4242):
            ctx.status_line(p, "/x/Tower")
        eff.assert_called_once_with(4242)

    def test_never_raises(self):
        with mock.patch.object(ctx, "_last_model", side_effect=RuntimeError("boom")):
            self.assertEqual(ctx.status_line("/nope.jsonl", "/x/Tower"), "")


class TestOpenCodeStatusLine(unittest.TestCase):
    """OpenCode 会话：--sid 直接查 SQLite，不依赖 Claude JSONL。"""

    def setUp(self):
        import sqlite3, tempfile
        from pathlib import Path
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        root = Path(self.dir.name)
        (root / "data").mkdir(); (root / "cache").mkdir()
        db = root / "data" / "opencode.db"
        with sqlite3.connect(db) as c:
            c.execute("CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT)")
            row = {"role": "assistant", "providerID": "wb-local", "modelID": "workbuddy-ai/deepseek-v4.1-flash",
                   "tokens": {"total": 72601, "input": 1365, "output": 68, "cache": {"read": 71168, "write": 0}},
                   "time": {"created": 1000, "completed": 1001}, "model": {"limit": {"context": 1000000}}}
            c.execute("INSERT INTO message VALUES ('m1','ses_ctx',1000,0,?)", (json.dumps(row),))
        (root / "cache" / "magpie-models.json").write_text(json.dumps({"data": [
            {"id": "workbuddy-ai/deepseek-v4.1-flash", "display_name": "DeepSeq V4", "context_length": 1000000,
             "reasoning_levels": ["low", "high"], "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}]}]}))
        env = {"TOWER_OPENCODE_DATA": str(root / "data"), "TOWER_OPENCODE_CACHE": str(root / "cache"),
               "TOWER_MAGPIE_MODELS": str(root / "cache" / "magpie-models.json")}
        p = mock.patch.dict(os.environ, env); p.start(); self.addCleanup(p.stop)
        scripts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "central-hub", "scripts")
        self.enterContext(mock.patch.object(sys, "path", [*sys.path, scripts]))  # 进程内用例不靠别的用例碰巧加过路径；真入口见 test_root_entry_*

    def test_root_entry_finds_opencode_card_without_extra_path(self):
        """生产走 `python3 bin/ctx.py`：入口自己得把 scripts 目录放进 sys.path，否则 OpenCode 状态行静默为空。"""
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = subprocess.run([sys.executable, os.path.join(root, "bin/ctx.py"), "--status", "--sid", "ses_ctx", "--cwd", "/x/Tower"],
                           capture_output=True, text=True, timeout=30, cwd=self.dir.name)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "🤖 DeepSeq V4  🧠 high  📁 Tower  ⚡ 7%")

    def test_status_line_from_sid(self):
        got = ctx.status_line(None, "/Users/x/Projects/Tower", sid="ses_ctx")
        self.assertEqual(got, "🤖 DeepSeq V4  🧠 high  📁 Tower  ⚡ 7%")

    def test_unknown_sid_keeps_folder_only(self):
        self.assertEqual(ctx.status_line(None, "/x/Tower", sid="ses_none"), "📁 Tower")

    def test_low_left_gets_red_dot(self):
        import sqlite3
        db = os.path.join(os.environ["TOWER_OPENCODE_DATA"], "opencode.db")
        row = {"role": "assistant", "providerID": "wb-local", "modelID": "workbuddy-ai/deepseek-v4.1-flash",
               "tokens": {"input": 960000, "cache": {"read": 0}}, "time": {"created": 2000, "completed": 2001}}
        with sqlite3.connect(db) as c:
            c.execute("INSERT INTO message VALUES ('m2','ses_ctx',2000,0,?)", (json.dumps(row),))
        self.assertTrue(ctx.status_line(None, "/x/Tower", sid="ses_ctx").startswith("🔴 "))

    def test_cli_accepts_sid(self):
        import io, contextlib
        out = io.StringIO()
        with mock.patch.object(ctx.sys, "argv", ["ctx.py", "--status", "--sid", "ses_ctx", "--cwd", "/x/Tower"]), \
             contextlib.redirect_stdout(out):
            ctx.main()
        self.assertIn("⚡ 7%", out.getvalue())


if __name__ == "__main__":
    unittest.main()
