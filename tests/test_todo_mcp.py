"""todo MCP 的校验、原子写、会话 id 防护、入口错误话术与工具元数据；不启 MCP 进程、不查真实 Herdr。"""
import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_plugins.live_progress import todo_mcp  # noqa: E402


class _ToolCall(unittest.IsolatedAsyncioTestCase):
    """真 MCP 工具调用（不出进程），用来验入口层的错误话术。"""

    def server(self, resolve):
        return todo_mcp.create_server(resolve)

    async def call(self, name, arguments):
        server = self.server(lambda: None)
        return await server.call_tool(name, arguments)


class TestMissingSessionMessage(_ToolCall):
    async def test_write_says_missing_session_not_bad_id(self):
        with self.assertRaises(Exception) as caught:
            await self.call("todo_write", {"todos": [{"content": "x", "status": "pending"}]})
        text = str(caught.exception)
        self.assertIn("拿不到会话 id", text)
        self.assertNotIn("不合法", text)

    async def test_read_says_missing_session_not_bad_id(self):
        with self.assertRaises(Exception) as caught:
            await self.call("todo_read", {})
        text = str(caught.exception)
        self.assertIn("拿不到会话 id", text)
        self.assertNotIn("不合法", text)

    def test_require_passes_through_real_id_and_rejects_empty(self):
        self.assertEqual(todo_mcp.require("sid1"), "sid1")
        for empty in (None, "", "   "):
            with self.subTest(empty=empty), self.assertRaises(ValueError) as caught:
                todo_mcp.require(empty)
            self.assertIn("拿不到会话 id", str(caught.exception))


class TestTodoStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        patcher = patch.dict(os.environ, {"TOWER_TODOS_DIR": self.dir.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def path(self, sid="s1"):
        return Path(self.dir.name) / f"{sid}.json"

    def test_write_then_read_round_trip(self):
        payload = todo_mcp.save("s1", todo_mcp.normalize([{"content": "读代码", "status": "completed"},
                                                          {"content": "改样式", "status": "in_progress",
                                                           "activeForm": "改样式中"}]))
        self.assertEqual(todo_mcp.summary(payload), "ok 1/2")
        data = todo_mcp.load("s1")
        self.assertEqual(data["session"], "s1")
        self.assertEqual([t["content"] for t in data["todos"]], ["读代码", "改样式"])
        self.assertEqual(data["todos"][1]["activeForm"], "改样式中")

    def test_load_missing_or_broken_returns_none(self):
        self.assertIsNone(todo_mcp.load("nope"))
        self.path("bad").write_text("{ 不是 json", encoding="utf-8")
        self.assertIsNone(todo_mcp.load("bad"))

    def test_replace_is_atomic_and_leaves_no_temp_file(self):
        todo_mcp.save("s1", todo_mcp.normalize([{"content": "一", "status": "pending"}]))
        before = self.path().read_text(encoding="utf-8")
        todo_mcp.save("s1", todo_mcp.normalize([{"content": "二", "status": "pending"}]))
        self.assertEqual([t["content"] for t in json.loads(before)["todos"]], ["一"])
        self.assertEqual([t["content"] for t in todo_mcp.load("s1")["todos"]], ["二"])
        self.assertEqual([p.name for p in Path(self.dir.name).rglob("*.tmp")], [])

    def test_failed_replace_keeps_old_file_and_drops_temp(self):
        """os.replace 失败时必须删临时文件、原清单一个字不动（不能留半份或残留 .todo-*）。"""
        todo_mcp.save("s1", todo_mcp.normalize([{"content": "一", "status": "pending"}]))
        before = self.path().read_text(encoding="utf-8")
        with patch.object(todo_mcp.os, "replace", side_effect=OSError("盘满了")):
            with self.assertRaises(OSError):
                todo_mcp.save("s1", todo_mcp.normalize([{"content": "二", "status": "pending"}]))
        self.assertEqual(self.path().read_text(encoding="utf-8"), before)
        self.assertEqual(todo_mcp.load("s1")["todos"][0]["content"], "一")
        self.assertEqual([p.name for p in Path(self.dir.name).rglob("*.tmp")], [])

    def test_failed_write_also_drops_temp(self):
        """写内容就炸（不是 replace）同样不留临时文件、不动原文件。"""
        todo_mcp.save("s1", todo_mcp.normalize([{"content": "一", "status": "pending"}]))
        before = self.path().read_text(encoding="utf-8")
        with patch.object(todo_mcp.safe_save.os, "fsync", side_effect=OSError("写不动")):
            with self.assertRaises(OSError):
                todo_mcp.save("s1", todo_mcp.normalize([{"content": "二", "status": "pending"}]))
        self.assertEqual(self.path().read_text(encoding="utf-8"), before)
        self.assertEqual([p.name for p in Path(self.dir.name).rglob("*.tmp")], [])

    def test_illegal_session_id_is_rejected(self):
        for sid in ("../etc/passwd", "a/b", "", ".", "..", "x" * 201, "s 1", None):
            with self.subTest(sid=sid), self.assertRaises(ValueError):
                todo_mcp.todo_path(sid)

    def test_session_id_shape_allows_real_ids(self):
        for sid in ("922840fb-3d95-4092", "abc_def.1:2", "A" * 200):
            with self.subTest(sid=sid):
                self.assertEqual(todo_mcp.todo_path(sid).name, f"{sid}.json")

    def test_env_override_read_at_call_time(self):
        with tempfile.TemporaryDirectory() as other, patch.dict(os.environ, {"TOWER_TODOS_DIR": other}):
            self.assertEqual(todo_mcp.todos_dir(), Path(other))


class TestTodoValidate(unittest.TestCase):
    def test_accepts_three_statuses_and_trims(self):
        items = todo_mcp.normalize([{"content": "  读代码  ", "status": "pending"},
                                    {"content": "改", "status": "in_progress"},
                                    {"content": "测", "status": "completed"}])
        self.assertEqual([i["status"] for i in items], ["pending", "in_progress", "completed"])
        self.assertEqual(items[0]["content"], "读代码")
        self.assertIsNone(items[0]["activeForm"])

    def test_rejects_bad_status_empty_content_and_wrong_shape(self):
        for todos in ([{"content": "x", "status": "doing"}], [{"content": " ", "status": "pending"}],
                      [{"status": "pending"}], [{"content": "x"}], ["字符串"], {"content": "x"}, None):
            with self.subTest(todos=todos), self.assertRaises(ValueError):
                todo_mcp.normalize(todos)

    def test_rejects_multiple_in_progress(self):
        """不带 owner 时同时只能 1 条 in_progress（多人并行要写 owner）。"""
        with self.assertRaises(ValueError):
            todo_mcp.normalize([{"content": "a", "status": "in_progress"}, {"content": "b", "status": "in_progress"}])

    def test_parallel_in_progress_needs_one_owner_each(self):
        """带 owner 就能并行，但同一个 owner 只能挂 1 条 in_progress。"""
        items = todo_mcp.normalize([{"content": "a", "status": "in_progress", "owner": "todo-card"},
                                    {"content": "b", "status": "in_progress", "owner": "todo-fix"},
                                    {"content": "c", "status": "pending"}])
        self.assertEqual([i.get("owner") for i in items], ["todo-card", "todo-fix", None])
        with self.assertRaises(ValueError):
            todo_mcp.normalize([{"content": "a", "status": "in_progress", "owner": "todo-card"},
                                {"content": "b", "status": "in_progress", "owner": "todo-card"}])
        # 一条带 owner 一条不带：允许（不带 owner 的那条仍只有 1 条），但两条都不带就不行
        self.assertEqual(len(todo_mcp.normalize([{"content": "a", "status": "in_progress", "owner": "todo-card"},
                                                 {"content": "b", "status": "in_progress"}])), 2)

    def test_owner_shape_is_validated_and_optional(self):
        """owner 可以不给；给了只能是 herdr agent 名那种形状（字母数字 . _ : -，≤64）。"""
        self.assertIsNone(todo_mcp.normalize([{"content": "a", "status": "pending"}])[0]["owner"])
        for bad in ("有中文", "带空格 的", "x" * 65, 123, ["a"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                todo_mcp.normalize([{"content": "a", "status": "in_progress", "owner": bad}])
        self.assertEqual(todo_mcp.normalize([{"content": "a", "status": "in_progress", "owner": "w3J:pRP"}])[0]["owner"],
                         "w3J:pRP")

    def test_single_in_progress_is_fine(self):
        items = todo_mcp.normalize([{"content": "a", "status": "in_progress"}, {"content": "b", "status": "pending"}])
        self.assertEqual([i["status"] for i in items], ["in_progress", "pending"])

    def test_rejects_more_than_limit_and_truncates_long_text(self):
        ok = [{"content": "x" * 400, "status": "pending"}] * todo_mcp.LIMIT
        self.assertEqual(len(todo_mcp.normalize(ok)[0]["content"]), todo_mcp.CUT)
        with self.assertRaises(ValueError):
            todo_mcp.normalize(ok + [{"content": "多一条", "status": "pending"}])

    def test_summary_counts_completed_only(self):
        items = todo_mcp.normalize([{"content": "a", "status": "completed"},
                                    {"content": "b", "status": "in_progress"},
                                    {"content": "c", "status": "pending"}])
        self.assertEqual(todo_mcp.summary({"todos": items}), "ok 1/3")


class TestSessionResolution(unittest.TestCase):
    def test_explicit_session_wins_without_asking_herdr(self):
        with patch.object(todo_mcp, "parent_session_id", side_effect=AssertionError("不该问 pane")):
            self.assertEqual(todo_mcp.session_of("real-sid"), "real-sid")

    def test_inherited_session_used_when_no_explicit(self):
        with patch.object(todo_mcp, "parent_session_id", return_value="inherited") as call:
            self.assertEqual(todo_mcp.session_of(None, parent_pid=4321), "inherited")
        call.assert_called_once_with(4321)

    def test_no_session_at_all_raises(self):
        with patch.object(todo_mcp, "parent_session_id", return_value=None):
            with self.assertRaises(ValueError):
                todo_mcp.session_of(None, pane_id=None, parent_pid=4321)

    def test_claude_session_id_used_when_parent_is_claude(self):
        """claude 的 MCP 子进程带 CLAUDE_CODE_SESSION_ID（等于它自己的 transcript 名），不必再猜 pane。"""
        with patch.dict(os.environ, {todo_mcp.CLAUDE_SID: "2f485fb9-5b96-4587-9d5e-22a62e8af874"}), \
                patch.object(todo_mcp, "_ps_argv", return_value=(1, "claude -p ...")), \
                patch.object(todo_mcp, "parent_session_id", return_value=None), \
                patch.object(todo_mcp, "Transport", create=True) as transport:
            self.assertEqual(todo_mcp.session_of(None, pane_id="w3J:pQG", parent_pid=4321),
                             "2f485fb9-5b96-4587-9d5e-22a62e8af874")
        transport.assert_not_called()

    def test_claude_session_id_ignored_when_parent_is_another_host(self):
        """变量会被子进程继承：在 claude 的 shell 里起的 codex/pi 也带着它，不能认。"""
        for argv, pane_sid in ((("1", "codex exec -c ..."), "codex-sid"),
                               (("1", "/opt/homebrew/bin/pi -p ..."), "pi-sid"),
                               (("1", "-zsh"), "claude-sid-of-that-pane")):
            with self.subTest(argv=argv[1]), patch.dict(os.environ, {todo_mcp.CLAUDE_SID: "inherited-claude-sid"}), \
                    patch.object(todo_mcp, "_ps_argv", return_value=argv), \
                    patch.object(todo_mcp, "parent_session_id", return_value=None):
                with patch("tower_plugins.messages.transport.Transport") as transport:
                    transport.return_value.snapshot.return_value = [
                        {"runtime": "codex", "pane": "w3J:pEW", "session_id": pane_sid, "name": "n"}]
                    self.assertEqual(todo_mcp.session_of(None, pane_id="w3J:pEW", parent_pid=4321), pane_sid)

    def test_parent_probe_accepts_paths_and_dash_argv(self):
        for command, want in (("claude -p", True), ("/usr/local/bin/claude", True),
                              ("-claude", True), ("claude-code", True), ("codex", False),
                              ("pi", False), ("/bin/zsh", False), ("node .../claude", False)):
            with self.subTest(command=command), patch.object(todo_mcp, "_ps_argv", return_value=(1, command)):
                self.assertIs(todo_mcp._parent_is_claude(4321), want)

    def test_parent_probe_survives_ps_failure(self):
        with patch.object(todo_mcp, "_ps_argv", return_value=None):
            self.assertFalse(todo_mcp._parent_is_claude(4321))

    def test_explicit_session_still_beats_claude_env(self):
        with patch.dict(os.environ, {todo_mcp.CLAUDE_SID: "from-env"}):
            self.assertEqual(todo_mcp.session_of("explicit"), "explicit")

    def test_illegal_claude_session_id_falls_through_to_pane(self):
        """形状不合法就当没设，继续走后面的分支（不拿它当文件名）。"""
        for bad in ("../etc/passwd", "a/b", "x" * 201, "s 1"):
            with self.subTest(bad=bad), patch.dict(os.environ, {todo_mcp.CLAUDE_SID: bad}), \
                    patch.object(todo_mcp, "_ps_argv", return_value=(1, "claude -p ...")), \
                    patch.object(todo_mcp, "parent_session_id", return_value=None):
                with patch("tower_plugins.messages.transport.Transport") as transport:
                    transport.return_value.snapshot.return_value = [
                        {"runtime": "claude", "pane": "w3J:pQG", "session_id": "pane-sid", "name": "n"}]
                    self.assertEqual(todo_mcp.session_of(None, pane_id="w3J:pQG", parent_pid=4321), "pane-sid")


class TestToolMetadata(unittest.TestCase):
    def test_tools_declare_always_load(self):
        """tools/list 里每个工具都带 anthropic/alwaysLoad，claude 才会常驻加载（不靠 ToolSearch）。"""
        server = todo_mcp.create_server(lambda: "sid")
        tools = asyncio.run(server.list_tools())  # 走 FastMCP -> mcp.types.Tool 的真实转换
        self.assertEqual(sorted(t.name for t in tools), ["todo_read", "todo_write"])
        for tool in tools:
            with self.subTest(tool=tool.name):
                self.assertEqual(tool.model_dump(by_alias=True, exclude_none=True).get("_meta"),
                                 {"anthropic/alwaysLoad": True})



if __name__ == "__main__":
    unittest.main()
