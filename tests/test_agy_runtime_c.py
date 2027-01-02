"""Antigravity（agy）接入 C 步：一轮结束入口（Stop hook -> 看板）、SessionStart 记映射、hooks/MCP 注入。"""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skills/central-hub/scripts"))
sys.path.insert(0, str(ROOT / "tests"))
from tower_plugins.ai_agy import records as mirror_agy

SID = "3d032b17-7824-455e-8e41-f0245ab6f5cb"


def transcript(**over):
    lines = [
        {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "status": "DONE",
         "created_at": "t", "content": "<USER_REQUEST>\n做点事\n</USER_REQUEST>"},
        {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE",
         "created_at": "t", "model": "gemini-3.8-flash-high", "content": "做完了。\n\nAWAITING: 无"},
    ]
    lines.extend(over.get("extra") or [])
    return "\n".join(json.dumps(x, ensure_ascii=False) for x in lines)


class TestBoardStatusAgy(unittest.TestCase):
    """Stop hook 的入参是 agy 的形状（conversationId/transcriptPath），不是 Claude 的 session_id。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        home = self.dir / "home"
        logs = home / "brain" / SID / ".system_generated" / "logs"
        logs.mkdir(parents=True)
        self.tp = logs / "transcript_full.jsonl"
        self.tp.write_text(transcript(), encoding="utf-8")
        patches = [
            mock.patch.dict(os.environ, {
                "TOWER_AGY_HOME": str(home),
                "TOWER_AGY_PANES": str(self.dir / "agy-panes.json"),
                "TOWER_BOARD_STATUS_DIR": str(self.dir / "board-status"),
                "TOWER_NOTIFY_SCRIPT": str(self.dir / "noop_notify.py"),
                "HERDR_PANE_ID": "w3J:p12B",
            }),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        mirror_agy._MAP.clear()
        (self.dir / "noop_notify.py").write_text("import sys; sys.stdin.read()\n", encoding="utf-8")
        import board_status as bs
        sys.modules.setdefault("board_status", bs)

    def run_from_agy(self, ev):
        from tower_plugins.ai_agy import board as board_status_agy
        buf = io.StringIO(json.dumps(ev))
        with mock.patch("sys.stdin", buf):
            board_status_agy.from_agy()

    def test_writes_board_state_and_pane_map(self):
        self.run_from_agy({"conversationId": SID, "transcriptPath": str(self.tp), "cwd": "/tmp/x"})
        st = json.loads((self.dir / "board-status" / f"{SID}.json").read_text(encoding="utf-8"))
        self.assertEqual(st["backend"], "agy")
        self.assertEqual(st["session_id"], SID)
        self.assertIn("做完了", st["last_line"])
        self.assertEqual(st["awaiting"], "")
        self.assertEqual(mirror_agy.pane_sid("w3J:p12B"), SID)  # 顺手补记映射

    def test_ignores_missing_sid_or_text(self):
        self.run_from_agy({"transcriptPath": str(self.tp)})
        self.assertFalse((self.dir / "board-status" / f"{SID}.json").exists())
        self.tp.unlink()
        self.run_from_agy({"conversationId": SID, "transcriptPath": str(self.dir / "无")})
        self.assertFalse((self.dir / "board-status" / f"{SID}.json").exists())

    def test_survives_bad_stdin(self):
        from tower_plugins.ai_agy import board as board_status_agy
        with mock.patch("sys.stdin", io.StringIO("不是 json")):
            board_status_agy.from_agy()  # 不抛

    def test_snake_case_sid_also_accepted(self):
        self.run_from_agy({"conversation_id": SID, "transcriptPath": str(self.tp), "cwd": ""})
        self.assertTrue((self.dir / "board-status" / f"{SID}.json").exists())


class TestBoardStatusDispatch(unittest.TestCase):
    def test_from_agy_flag_routed(self):
        import board_status as bs
        with mock.patch("tower_plugins.ai_agy.board.from_agy") as fake, \
                mock.patch.object(sys, "argv", ["board_status.py", "--from-agy"]):
            bs.main(["--from-agy"])
            fake.assert_called_once()

    def test_agy_session_flag_records_pane(self):
        import board_status as bs
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"TOWER_AGY_PANES": str(Path(d) / "p.json"),
                                             "HERDR_PANE_ID": "w3J:p9"}):
            mirror_agy._MAP.clear()
            with mock.patch("sys.stdin", io.StringIO(json.dumps({"conversationId": SID}))):
                bs.main(["--agy-session"])
            self.assertEqual(mirror_agy.pane_sid("w3J:p9"), SID)


class TestSetupItems(unittest.TestCase):
    def setUp(self):
        self.items = json.loads((ROOT / "tower_app/features/sessions/setup/setup_items.json").read_text(encoding="utf-8"))

    def by_id(self, name):
        return next(i for i in self.items["items"] if i["id"] == name)

    def test_mcp_items_cover_agy(self):
        for name in ("tower",):
            conf = self.by_id(name)["per_host"]["agy"]
            self.assertEqual(conf["type"], "mcp-json")
            self.assertEqual(conf["file"], "~/.gemini/config/mcp_config.json")
            self.assertEqual(conf["path"], ["mcpServers"])
            self.assertEqual(conf["style"], "agy")

    def test_board_hook_covers_agy_with_two_events(self):
        conf = self.by_id("tower-board")["per_host"]["agy"]
        self.assertEqual(conf["type"], "hooks-agy")
        self.assertEqual(conf["file"], "~/.gemini/config/hooks.json")
        self.assertEqual(conf["group"], "tower-board")
        events = {e["event"]: e["args"] for e in conf["entries"]}
        self.assertEqual(events["SessionStart"], ["--agy-session"])  # 记 pane -> 会话号
        self.assertEqual(events["Stop"], ["--from-agy"])  # 一轮结束交看板


class TestHooksAgy(unittest.TestCase):
    """agy 的 hooks.json 形状是「组名 -> 事件 -> handler」，和其他宿主不同，要单独合并不覆盖别人的组。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "hooks.json"
        self.path.write_text(json.dumps({"clawd": {"PreInvocation": [
            {"type": "command", "command": "clawd-hook --x", "timeout": 5}]}}), encoding="utf-8")
        self.conf = {"file": str(self.path), "group": "tower-board", "timeout": 10,
                     "entries": [{"event": "SessionStart", "args": ["--agy-session"]},
                                 {"event": "Stop", "args": ["--from-agy"]}]}
        self.item = {"id": "tower-board", "script": "skills/central-hub/scripts/board_status.py"}
        self.values = {"script": "/repo/skills/central-hub/scripts/board_status.py", "python": "/usr/bin/python3"}

    def test_apply_merges_and_preserves_other_groups(self):
        from tower_app.features.sessions.todo import setup_hooks_agy as ha
        changes, _ = ha.apply("agy", self.item, self.conf, self.values, False)
        self.assertEqual(len(changes), 2)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertIn("clawd", data)  # 别人的组一个字不动
        self.assertEqual(data["clawd"]["PreInvocation"][0]["command"], "clawd-hook --x")
        stop = data["tower-board"]["Stop"]
        self.assertEqual(len(stop), 1)
        self.assertEqual(stop[0]["type"], "command")
        self.assertIn("--from-agy", stop[0]["command"])
        self.assertEqual(stop[0]["timeout"], 10)

    def test_apply_is_idempotent(self):
        from tower_app.features.sessions.todo import setup_hooks_agy as ha
        ha.apply("agy", self.item, self.conf, self.values, False)
        before = self.path.read_text(encoding="utf-8")
        changes, _ = ha.apply("agy", self.item, self.conf, self.values, False)
        self.assertEqual(changes, [])  # 已经装过：不再写
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_installed_state(self):
        from tower_app.features.sessions.todo import setup_hooks_agy as ha
        ok, desc = ha.installed("agy", self.item, self.conf)
        self.assertFalse(ok)
        self.assertEqual(desc, "0/2")
        ha.apply("agy", self.item, self.conf, self.values, False)
        ok, desc = ha.installed("agy", self.item, self.conf)
        self.assertTrue(ok)
        self.assertEqual(desc, "2/2")

    def test_remove_only_ours(self):
        from tower_app.features.sessions.todo import setup_hooks_agy as ha
        ha.apply("agy", self.item, self.conf, self.values, False)
        changes, _ = ha.remove("agy", self.item, self.conf, False)
        self.assertEqual(len(changes), 2)
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertNotIn("tower-board", data)
        self.assertIn("clawd", data)

    def test_dry_run_does_not_write(self):
        from tower_app.features.sessions.todo import setup_hooks_agy as ha
        before = self.path.read_text(encoding="utf-8")
        changes, _ = ha.apply("agy", self.item, self.conf, self.values, True)
        self.assertEqual(len(changes), 2)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_registered_in_dispatch_table(self):
        from tower_app.features.sessions.todo import setup_hosts as hosts
        self.assertIn("hooks-agy", hosts.KINDS)
        self.assertIn("agy", hosts.HOSTS)

    def test_weird_shapes_do_not_crash(self):
        from tower_app.features.sessions.todo import setup_hooks_agy as ha
        # 顶层不是对象：跟其他宿主一样报 ConfigError（不静默覆盖用户文件）
        from tower_app.features.sessions.todo import setup_files as files
        self.path.write_text("null", encoding="utf-8")
        with self.assertRaises(files.ConfigError):
            ha.apply("agy", self.item, self.conf, self.values, False)
        self.path.write_text(json.dumps({"tower-board": "不是对象"}), encoding="utf-8")
        changes, _ = ha.apply("agy", self.item, self.conf, self.values, False)
        self.assertEqual(len(changes), 2)  # 坏形状被当成空的，重建


class TestMcpEntry(unittest.TestCase):
    def test_agy_entry_shape(self):
        from tower_app.features.sessions.todo import setup_mcp as mcp
        server = {"name": "tower-todo", "command": "/py", "args": ["-c", "x"],
                  "env": {"HERDR_PANE_ID": "${HERDR_PANE_ID}"}, "description": "待办"}
        values = {"python": "/py", "repo": "/r"}
        entry = mcp.entry_of("agy", server, values)
        self.assertEqual(entry["command"], "/py")
        self.assertEqual(entry["args"], ["-c", "x"])
        self.assertNotIn("env", entry)  # ${HERDR_PANE_ID} 不展开，写进去会盖掉继承的真值（见 test_agy_runtime_d）
        self.assertNotIn("description", entry)  # agy 只认 command/args/env
        self.assertFalse(entry["disabled"])
        # 其他宿主保持原样
        self.assertIn("description", mcp.entry_of("claude", server, values))


if __name__ == "__main__":
    unittest.main()
