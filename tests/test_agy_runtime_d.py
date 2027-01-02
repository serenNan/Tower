"""Antigravity（agy）接入 D 步：MCP env 占位符、pane 回落、清单图标、上下文圆环、模型显示名、本轮耗时/词数、工具映射。

agy 不展开 ${VAR} 占位符：配置里写 env.HERDR_PANE_ID='${HERDR_PANE_ID}' 会把继承来的真 pane 盖成字面量，
所以装机时不写这类项，读环境时也只认真值。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))

import tower_app.features.web.chat.mirror_status_fill as fill  # noqa: E402
import tower_app.features.web.chat.mirror_ctx as ctx  # noqa: E402
import tower_app.features.web.chat.mirror_ui_ring as ring  # noqa: E402
import tower_app.features.web.chat.mirror_ui_todopanel as todopanel  # noqa: E402
import tower_plugins.live_progress.mirror_todo_tail as tail  # noqa: E402
from tower_plugins.ai_agy import records as mirror_agy, tool  # noqa: E402
from tower_app.features.web.core import step_rows as parse  # noqa: E402
from tower_app.features.sessions.todo import setup_mcp as mcp  # noqa: E402

VALUES = {"repo": "/r", "python": "/py", "script": ""}


def L(o):
    return json.dumps(o, ensure_ascii=False)


def step(i, source, type_, **o):
    return {"step_index": i, "source": source, "type": type_, "status": "DONE",
            "created_at": f"2026-11-21T07:2{i % 10}:05Z", **o}


def sample():
    """真实 agy transcript 的形状：输入带 USER_REQUEST 壳、回复一步一行、token 在顶层。"""
    return [
        step(0, "USER_EXPLICIT", "USER_INPUT",
             content="<USER_REQUEST>\n列一下当前目录\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\n"
                     "The current local time is: 2026-11-21T13:50:22+08:00.\n</ADDITIONAL_METADATA>"),
        step(1, "MODEL", "PLANNER_RESPONSE", model="gemini-3.8-flash-high", content="好的。",
             input_tokens=10, cache_read_tokens=20, output_tokens=2,
             tool_calls=[{"name": "edit_file", "args": {"path": "/tmp/a.py"}},
                         {"name": "call_mcp_tool", "args": {}},
                         {"name": "invoke_subagent", "args": {}}]),
        step(2, "MODEL", "GENERIC", content="Created At: t\nCompleted At: t\nok"),
        step(3, "SYSTEM", "SYSTEM_MESSAGE", content="系统注入的提醒"),
        step(4, "MODEL", "PLANNER_RESPONSE", model="gemini-3.8-flash-high", content="有 a.py。",
             input_tokens=2487, cache_read_tokens=16863, output_tokens=351),
    ]


class TestAgyEnvNotOverwritten(unittest.TestCase):
    """P0-1：占位符 env 不许写进 agy 的 mcp_config.json，真路径要留着。"""

    def test_placeholder_env_is_dropped_for_agy(self):
        server = {"name": "tower-todo", "command": "/py", "args": ["-c", "x"],
                  "env": {"HERDR_PANE_ID": "${HERDR_PANE_ID}"}, "description": "待办"}
        entry = mcp.entry_of("agy", server, VALUES)
        self.assertNotIn("env", entry)  # 过滤后为空就整个去掉（agy 给空 env 也无意义）
        self.assertEqual(entry, {"command": "/py", "args": ["-c", "x"], "disabled": False})

    def test_real_paths_survive_family_ed_placeholders(self):
        server = {"name": "tower-messages", "command": "/py",
                  "env": {"TOWER_AGENT_MESSAGES_DB": "{repo}/.local/agent-messages.sqlite3",
                          "HERDR_PANE_ID": "${HERDR_PANE_ID}"}}
        entry = mcp.entry_of("agy", server, VALUES)
        self.assertEqual(entry["env"], {"TOWER_AGENT_MESSAGES_DB": "/r/.local/agent-messages.sqlite3"})

    def test_other_hosts_keep_placeholder(self):
        server = {"name": "tower-todo", "command": "/py", "env": {"HERDR_PANE_ID": "${HERDR_PANE_ID}"}}
        for host in ("claude", "pi"):
            with self.subTest(host=host):
                self.assertEqual(mcp.entry_of(host, server, VALUES)["env"], {"HERDR_PANE_ID": "${HERDR_PANE_ID}"})

    def test_setup_items_agy_entries_have_no_placeholder_env(self):
        """真清单过一遍装机：agy 那条不许留 ${...}，其他宿主的照旧。"""
        items = json.loads((ROOT / "tower_app/features/sessions/setup/setup_items.json").read_text(encoding="utf-8"))
        for item in items["items"]:
            host = (item.get("per_host") or {}).get("agy")
            if not host or item.get("kind") != "mcp":
                continue
            with self.subTest(item=item["id"]):
                entry = mcp.entry_of("agy", item["server"], {"repo": "/r", "python": "/py", "script": ""})
                self.assertNotIn("${", json.dumps(entry, ensure_ascii=False))

    def test_pane_env_ignores_placeholder(self):
        from tower_app import agent_message_mcp as m
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": "${HERDR_PANE_ID}"}):
            self.assertIsNone(m.pane_env())
            self.assertIsNone(m.pane_env("TOWER_NOPE"))
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": "w3J:p12J"}):
            self.assertEqual(m.pane_env(), "w3J:p12J")

    def test_todo_and_goal_mcp_fall_back_when_placeholder(self):
        """占位符不算 pane：入口要回落到 host_pane_id 去问宿主进程。"""
        from tower_plugins.live_progress import todo_mcp
        from tower_plugins.task_list import goal_mcp
        calls = []

        def host(*_a):
            calls.append(1)
            return "w3J:p1"

        for mod in (todo_mcp, goal_mcp):
            got = []

            def server(resolve, *_a):
                got.append(resolve)  # 入口拿到的解析器：真正解析身份时才去问宿主
                return mock.Mock(run=lambda **kw: None)

            with self.subTest(module=mod.__name__), \
                    mock.patch.dict(os.environ, {"HERDR_PANE_ID": "${HERDR_PANE_ID}"}), \
                    mock.patch.object(mod, "host_pane_id", host), \
                    mock.patch.object(mod, "session_of", lambda *a: "sid1", create=True), \
                    mock.patch.object(mod, "create_server", server):
                self.assertEqual(mod.main([]), 0)
                self.assertEqual(len(got), 1)
                got[0]()  # 身份解析发生在首次工具调用时：那时才去问宿主
        self.assertEqual(len(calls), 2)  # todo / goal 各回落一次

    def test_todo_mcp_uses_real_pane_when_present(self):
        from tower_plugins.live_progress import todo_mcp
        calls, got = [], []
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": "w3J:p12J"}), \
                mock.patch.object(todo_mcp, "host_pane_id", lambda *a: calls.append(1) or "别的pane"), \
                mock.patch.object(todo_mcp, "session_of", lambda *a: "sid1"), \
                mock.patch.object(todo_mcp, "create_server", lambda r: got.append(r) or mock.Mock(run=lambda **kw: None)):
            self.assertEqual(todo_mcp.main([]), 0)
            got[0]()
        self.assertEqual(calls, [])  # 环境里有真 pane 就不去问宿主进程


class TestIconsAndModelName(unittest.TestCase):
    def test_todo_panel_js_has_agy(self):
        self.assertIn('agy:"◇"', todopanel.JS)

    def test_model_name_families(self):
        cases = {
            "gemini-4-neon-medium": "Gemini 4 Neon",
            "gemini-4-neon-xhigh": "Gemini 4 Neon",
            "gemini-4-argon-high": "Gemini 4 Argon",
            "gemini-4-hydrogen-low": "Gemini 4 Hydrogen",
            "gemini-3.8-flash-medium": "Gemini 3.8 Flash",
            "gemini-pro-orchestrator-neon": "Orchestrator (Neon)",
            "gemini-pro-orchestrator-g1-pro": "Orchestrator (Argon)",
            "claude-opus-5-5-high": "Claude Opus 5.5",
            "claude-sonnet-5-5-low": "Claude Sonnet 5.5",
            "gpt-oss-120b-medium": "GPT-OSS 120B",
            "gemini-2.5-pro-exp": "Gemini 2.5 Pro Exp",  # 通用 gemini 规则
            "claude-3-7-sonnet": "Claude 3.7 Sonnet",  # 通用 claude 规则
            "": "",
            "who-knows": "who-knows",  # 认不出原样返回
        }
        for slug, want in cases.items():
            with self.subTest(slug=slug):
                self.assertEqual(mirror_agy.model_name(slug), want)

    def test_window_by_family(self):
        self.assertEqual(mirror_agy.window("gemini-4-neon-medium"), 1_000_000)
        self.assertEqual(mirror_agy.window("claude-opus-5-5-high"), 200_000)
        self.assertEqual(mirror_agy.window("gpt-oss-120b-medium"), 128_000)

    def test_status_fill_uses_readable_name(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "transcript_full.jsonl"
            path.write_text("\n".join(L(o) for o in sample()), encoding="utf-8")
            st = fill.fill({"model": None, "effort": None, "five": None, "seven": None, "source": "unknown"},
                           {"agent": "agy"}, str(path))
            self.assertEqual((st["model"], st["effort"]), ("Gemini 3.8 Flash", "high"))
            self.assertEqual(st["source"], "record")


class TestLatestAndCard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "transcript_full.jsonl"
        self.path.write_text("\n".join(L(o) for o in sample()), encoding="utf-8")

    def test_latest_carries_used_and_at(self):
        info = mirror_agy.latest(str(self.path))
        self.assertEqual(info["model"], "gemini-3.8-flash-high")
        self.assertEqual(info["effort"], "high")
        self.assertEqual(info["text"], "有 a.py。")
        self.assertEqual(info["used"], 2487 + 16863)  # 只算输入三项里的 two 项（input + cache_read），不含 output
        self.assertIsNotNone(info["at"])
        self.assertAlmostEqual(info["at"], mirror_agy._epoch("2026-11-21T07:24:05Z"))

    def test_latest_without_tokens_gives_none(self):
        path = self.dir / "plain.jsonl"
        path.write_text("\n".join(L(o) for o in [
            step(0, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-low", content="hi"),
        ]), encoding="utf-8")
        info = mirror_agy.latest(str(path))
        self.assertIsNone(info["used"])
        self.assertIsNone(info["at"])
        self.assertEqual(info["model"], "gemini-4-neon-low")

    def test_card_has_no_fake_quota(self):
        with mock.patch.object(mirror_agy, "_git", lambda path: None):
            c = mirror_agy.card({"agent": "agy"}, str(self.path), 1000)
        self.assertEqual(c["used"], 2487 + 16863)
        self.assertEqual(c["win"], 1_000_000)
        self.assertEqual(c["model"], "Gemini 3.8 Flash")
        self.assertEqual(c["effort"], "high")
        self.assertEqual(c["pct"], round((2487 + 16863) * 100 / 1_000_000))
        self.assertIsNotNone(c["model_at"])
        for key in ("five", "seven", "balance"):
            self.assertNotIn(key, c)

    def test_card_without_model_is_none(self):
        empty = self.dir / "empty.jsonl"
        empty.write_text("", encoding="utf-8")
        self.assertIsNone(mirror_agy.card({"agent": "agy"}, str(empty), 1))
        self.assertIsNone(mirror_agy.card({"agent": "agy"}, None, 1))

    def test_ctx_card_routes_agy(self):
        seen = []
        with mock.patch.object(tool, "card", lambda pane, path, now: seen.append((path, now)) or {"pct": 7}):
            self.assertEqual(ctx.card({"agent": "agy"}, "/x", 5), {"pct": 7})
        self.assertEqual(seen, [("/x", 5)])


class TestRingNoQuotaRows(unittest.TestCase):
    def js(self, data):
        script = ("const hooks=[],mounts=[];const document={addEventListener(){}};"
                  "const r={dataset:{},hidden:false,classList:{contains(){return false}},setAttribute(){}};"
                  "function $(id){return id==='ctxr'?r:null}" + ring.RING_JS
                  + f";ring({json.dumps(data)});console.log(JSON.stringify(r.innerHTML))")
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    @unittest.skipUnless(shutil.which("node"), "需要 Node 验证实际 JS")
    def test_agy_like_card_draws_no_seven_row(self):
        html = self.js({"pct": 31, "used": 310000, "win": 1000000, "model": "Gemini 4 Neon", "effort": "medium"})
        self.assertIn("上下文", html)
        self.assertNotIn("7d", html)
        self.assertNotIn("5h", html)
        self.assertNotIn("剩余额度", html)

    @unittest.skipUnless(shutil.which("node"), "需要 Node 验证实际 JS")
    def test_five_only_still_draws_no_seven(self):
        html = self.js({"pct": 10, "used": 100, "win": 1000, "five": {"pct": 20, "left": "2h"}})
        self.assertIn("5h", html)
        self.assertNotIn("7d", html)


class TestTurn(unittest.TestCase):
    """P1-2：agy transcript 本轮用时/词数/起点。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "transcript_full.jsonl"
        tail._TURN.clear()

    def write(self, rows):
        self.path.write_text("\n".join(L(o) for o in rows) + "\n", encoding="utf-8")
        return self.path

    def test_running_turn_counts_from_last_user_input(self):
        got = tail.turn(self.write(sample()))
        self.assertEqual(got["tokens"], 2 + 351)  # 只算 PLANNER_RESPONSE 的输出 token
        self.assertIsNone(got["dur"])  # agy 没有 turn_duration
        self.assertEqual(got["since"], int(mirror_agy._epoch("2026-11-21T07:20:05Z")))
        self.assertEqual(got["user_at"], int(mirror_agy._epoch("2026-11-21T07:20:05Z")))
        self.assertEqual(tail.turn(self.path), got)  # 缓存

    def test_second_turn_only_counts_its_own_output(self):
        rows = sample() + [
            step(5, "USER_EXPLICIT", "USER_INPUT", content="<USER_REQUEST>\n再看 mtime\n</USER_REQUEST>"),
            step(6, "MODEL", "PLANNER_RESPONSE", model="gemini-4-neon-medium",
                 input_tokens=5, cache_read_tokens=6, output_tokens=42),
        ]
        got = tail.turn(self.write(rows))
        self.assertEqual(got["tokens"], 42)
        self.assertEqual(got["since"], int(mirror_agy._epoch("2026-11-21T07:25:05Z")))
        self.assertEqual(got["user_at"], int(mirror_agy._epoch("2026-11-21T07:25:05Z")))

    def test_system_message_and_empty_request_are_not_user_input(self):
        rows = [
            step(0, "USER_EXPLICIT", "USER_INPUT", content="<USER_REQUEST>\n   \n</USER_REQUEST>"),
            step(1, "SYSTEM", "SYSTEM_MESSAGE", content="提醒"),
            step(2, "MODEL", "PLANNER_RESPONSE", output_tokens=9),
        ]
        got = tail.turn(self.write(rows))
        self.assertIsNone(got["since"])  # 认不出起点：整段窗口的合计不代表本轮
        self.assertIsNone(got["tokens"])
        self.assertIsNone(got["user_at"])

    def test_peer_envelope_is_not_user_input(self):
        envelope = "来自 w3J:p1（w3J:p1）：\n派个活\n\n— 回复：python3 msg.py say w3J:p1 \"<正文>\""
        rows = [
            step(0, "USER_EXPLICIT", "USER_INPUT", content=f"<USER_REQUEST>\n{envelope}\n</USER_REQUEST>"),
            step(1, "MODEL", "PLANNER_RESPONSE", output_tokens=30),
        ]
        got = tail.turn(self.write(rows))
        self.assertIsNone(got["since"])
        self.assertIsNone(got["tokens"])

    def test_tokens_read_from_top_level_output_field(self):
        self.assertEqual(tail._tokens(L(step(1, "MODEL", "PLANNER_RESPONSE", input_tokens=1000,
                                           cache_read_tokens=2000, output_tokens=77))), 77)
        self.assertEqual(tail._tokens(L(step(1, "MODEL", "PLANNER_RESPONSE", content="无 token"))), 0)


class TestParseAndLocate(unittest.TestCase):
    def test_tool_map_has_new_agy_tools(self):
        self.assertEqual(parse.TOOLS["edit_file"], "Edit")
        self.assertEqual(parse.TOOLS["call_mcp_tool"], "MCP")
        self.assertEqual(parse.TOOLS["invoke_subagent"], "Task")

    def test_locate_cache_key_includes_agy_home(self):
        """TOWER_AGY_HOME 换了就是另一个 transcript 根：TTL 缓存不能串。"""
        import tower_app.features.web.core.mirror_locate as locate
        sid = "3d032b17-7824-455e-8e41-f0245ab6f5cb"
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            for home in (a, b):
                logs = Path(home) / "brain" / sid / ".system_generated" / "logs"
                logs.mkdir(parents=True)
                (logs / "transcript_full.jsonl").write_text(L(sample()[0]), encoding="utf-8")
            locate._TP.clear()
            with mock.patch.dict(os.environ, {"TOWER_AGY_HOME": a, "TOWER_TRANSCRIPT_TTL": "600"}):
                first = locate.transcript_path({"agent": "agy", "sid": sid})
            with mock.patch.dict(os.environ, {"TOWER_AGY_HOME": b, "TOWER_TRANSCRIPT_TTL": "600"}):
                second = locate.transcript_path({"agent": "agy", "sid": sid})
        self.assertNotEqual(first, second)
        self.assertTrue(first.startswith(a))
        self.assertTrue(second.startswith(b))


class TestWorkspaceCwd(unittest.TestCase):
    """agy transcript 里没有 cwd：会话工作区记在 <home>/cache/conversation_metadata.json。"""

    SID = "2744db3e-e823-48fe-9778-80c542f7fb28"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.path = self.home / "brain" / self.SID / ".system_generated" / "logs" / "transcript_full.jsonl"
        self.path.parent.mkdir(parents=True)
        self.path.write_text(L(sample()[0]) + "\n", encoding="utf-8")
        self.meta = self.home / "cache" / "conversation_metadata.json"
        self.meta.parent.mkdir(parents=True)
        mirror_agy._META.clear()
        env = mock.patch.dict(os.environ, {"TOWER_AGY_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)

    def write_meta(self, uris, sid=None):
        sid = sid or self.SID
        self.meta.write_text(json.dumps({"conversations": {
            sid: {"summary": {"ID": sid, "WorkspaceURIs": uris}}}}), encoding="utf-8")

    def test_is_transcript_by_shape(self):
        self.assertTrue(mirror_agy.is_transcript(str(self.path)))
        self.assertTrue(mirror_agy.is_transcript(self.path))
        self.assertFalse(mirror_agy.is_transcript(str(self.home / "other.jsonl")))
        self.assertFalse(mirror_agy.is_transcript("/x/brain/not-a-uuid/.system_generated/logs/transcript_full.jsonl"))
        self.assertFalse(mirror_agy.is_transcript(None))

    def test_file_uri_maps_to_absolute_path(self):
        self.write_meta(["file:///Users/tester/Projects/Tower"])
        self.assertEqual(mirror_agy.workspace_cwd(str(self.path)), "/Users/tester/Projects/Tower")

    def test_url_encoded_chinese_path_is_decoded(self):
        target = "/Users/tester/Projects/工作文件/乙方"
        self.write_meta(["file:///Users/tester/Projects/%E5%B7%A5%E4%BD%9C%E6%96%87%E4%BB%B6/%E4%B9%99%E6%96%B9"])
        self.assertEqual(mirror_agy.workspace_cwd(str(self.path)), target)

    def test_first_usable_file_uri_wins(self):
        self.write_meta(["https://example.com/x", "file:///tmp/b", "file:///tmp/c"])
        self.assertEqual(mirror_agy.workspace_cwd(str(self.path)), "/tmp/b")

    def test_missing_metadata_gives_none(self):
        self.assertIsNone(mirror_agy.workspace_cwd(str(self.path)))

    def test_broken_metadata_gives_none(self):
        self.meta.write_text("{不是 json", encoding="utf-8")
        self.assertIsNone(mirror_agy.workspace_cwd(str(self.path)))

    def test_missing_sid_gives_none(self):
        self.write_meta(["file:///tmp/a"], sid="20e87b67-3ab0-4395-81dd-a198259758ca")
        self.assertIsNone(mirror_agy.workspace_cwd(str(self.path)))

    def test_non_agy_path_gives_none(self):
        self.write_meta(["file:///tmp/a"])
        self.assertIsNone(mirror_agy.workspace_cwd("/tmp/--pi--/t_sid.jsonl"))

    def test_metadata_read_is_cached_until_file_changes(self):
        import builtins
        self.write_meta(["file:///tmp/a"])
        real, calls = builtins.open, []

        def counting(*a, **k):
            calls.append(a and a[0])
            return real(*a, **k)

        with mock.patch("builtins.open", counting):
            self.assertEqual(mirror_agy.workspace_cwd(str(self.path)), "/tmp/a")
            first = len([c for c in calls if str(c) == str(self.meta)])
            self.assertEqual(first, 1)
            self.assertEqual(mirror_agy.workspace_cwd(str(self.path)), "/tmp/a")
            self.assertEqual(len([c for c in calls if str(c) == str(self.meta)]), 1)  # 文件没变不重读
            self.write_meta(["file:///tmp/bbbbbbbb"])
            self.assertEqual(mirror_agy.workspace_cwd(str(self.path)), "/tmp/bbbbbbbb")
            self.assertEqual(len([c for c in calls if str(c) == str(self.meta)]), 2)


class TestMirrorGitCwd(unittest.TestCase):
    """Git 面板/圆环靠 mirror_git.evidence(path)[0] 取 cwd：agy 要走会话元数据。"""

    SID = "2744db3e-e823-48fe-9778-80c542f7fb28"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.path = self.home / "brain" / self.SID / ".system_generated" / "logs" / "transcript_full.jsonl"
        self.path.parent.mkdir(parents=True)
        self.path.write_text(L(sample()[0]) + "\n", encoding="utf-8")
        self.meta = self.home / "cache" / "conversation_metadata.json"
        self.meta.parent.mkdir(parents=True)
        self.meta.write_text(json.dumps({"conversations": {self.SID: {"summary": {
            "ID": self.SID, "WorkspaceURIs": ["file:///Users/tester/Projects/Tower"]}}}}), encoding="utf-8")
        from tower_plugins.git_changes import mirror_git

        for cache in (mirror_agy._META, mirror_git._PATHS, mirror_git._TAILS, mirror_git._C, mirror_git._REFRESHING):
            cache.clear()
        env = mock.patch.dict(os.environ, {"TOWER_AGY_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(lambda: [c.clear() for c in (mirror_agy._META, mirror_git._PATHS,
                                                   mirror_git._TAILS, mirror_git._C, mirror_git._REFRESHING)])

    def test_cwd_falls_back_to_agy_metadata(self):
        from tower_plugins.git_changes import mirror_git

        self.assertEqual(mirror_git._cwd(str(self.path)), "/Users/tester/Projects/Tower")

    def test_evidence_cwd_is_agy_workspace(self):
        from tower_plugins.git_changes import mirror_git

        self.assertEqual(mirror_git.evidence(str(self.path))[0], "/Users/tester/Projects/Tower")

    def test_unrelated_file_still_has_no_cwd(self):
        from tower_plugins.git_changes import mirror_git

        plain = self.home / "not-agy.jsonl"
        plain.write_text(L(sample()[0]) + "\n", encoding="utf-8")
        self.assertIsNone(mirror_git._cwd(str(plain)))

    def test_metadata_written_after_transcript_is_not_cached_as_none(self):
        """transcript 先写、元数据后写：之前按 transcript 戳缓存 None，会把 cwd 永久缓住。"""
        from tower_plugins.git_changes import mirror_git

        self.meta.unlink()  # 只剩 transcript
        self.assertIsNone(mirror_git._cwd(str(self.path)))
        self.assertIsNone(mirror_git.evidence(str(self.path))[0])
        self.meta.write_text(json.dumps({"conversations": {self.SID: {"summary": {
            "ID": self.SID, "WorkspaceURIs": ["file:///Users/tester/Projects/Tower"]}}}}), encoding="utf-8")
        self.assertEqual(mirror_git._cwd(str(self.path)), "/Users/tester/Projects/Tower")
        self.assertEqual(mirror_git.evidence(str(self.path))[0], "/Users/tester/Projects/Tower")

    def test_metadata_change_also_invalidates_evidence(self):
        from tower_plugins.git_changes import mirror_git

        self.assertEqual(mirror_git.evidence(str(self.path))[0], "/Users/tester/Projects/Tower")
        self.meta.write_text(json.dumps({"conversations": {self.SID: {"summary": {
            "ID": self.SID, "WorkspaceURIs": ["file:///tmp/moved"]}}}}), encoding="utf-8")
        self.assertEqual(mirror_git._cwd(str(self.path)), "/tmp/moved")
        self.assertEqual(mirror_git.evidence(str(self.path))[0], "/tmp/moved")

    def test_tail_cache_keeps_plain_transcript_key(self):
        """_TAILS 仍按 transcript 的 (mtime, size) 匹配，不能被元数据戳撑成不同 key。"""
        from tower_plugins.git_changes import mirror_git

        self.assertEqual(mirror_git._cwd(str(self.path)), "/Users/tester/Projects/Tower")
        st = os.stat(self.path)
        tag = mirror_git._TAILS[str(self.path)][0]
        self.assertEqual(tag[0], (st.st_mtime_ns, st.st_size))
        self.assertEqual(len(mirror_git._key(str(self.path), st)), 3)  # 只有 _PATHS 的 key 多带元数据戳
        self.assertEqual(mirror_git._key(str(self.path), st)[-1], (os.stat(self.meta).st_mtime_ns, os.stat(self.meta).st_size))


class TestGitAgent(unittest.TestCase):
    def test_agy_has_git_panel(self):
        import tower_plugins.git_changes.mirror_git_resolve as res
        self.assertTrue(res.is_git_agent({"agent": "agy"}))
        self.assertFalse(res.is_git_agent({"agent": "gemini"}))


if __name__ == "__main__":
    unittest.main()
