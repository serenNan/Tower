"""mirror_tools / mirror_diff / mirror_todo 单测：用真实结构的假 transcript（Claude 新旧任务格式、Codex rollout）。"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_diff as md  # noqa: E402
import tower_app.features.web.chat.mirror_todo as todo  # noqa: E402
from tower_app.features.web.chat.mirror_tools import Acc  # noqa: E402


def use(tid, _name, **inp):
    return {"type": "assistant", "timestamp": "t", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": tid, "name": _name, "input": inp}]}}


def res(tid, content="ok", err=None, tur=None):
    b = {"type": "tool_result", "tool_use_id": tid, "content": content}
    if err:
        b["is_error"] = True
    return {"type": "user", "message": {"role": "user", "content": [b]}, "toolUseResult": tur}


def run(objs, side=False):
    a = Acc(objs)
    tools = [t for o in objs for t in a.take(o, side)]
    return tools, a.overview()


class TestTodoItems(unittest.TestCase):
    def test_todowrite_keeps_items_for_inline_list(self):
        todos = [dict(content="读代码", status="completed", activeForm="读代码中"), dict(content="改样式", status="in_progress", activeForm="改样式中"),
                 dict(content="写测试", status="pending"), "坏数据"]
        ts, _ = run([use("a", "TodoWrite", todos=todos), res("a")])
        self.assertEqual(ts[0]["todos"], [dict(s="completed", c="读代码"), dict(s="in_progress", c="改样式"), dict(s="pending", c="写测试")])
        self.assertEqual(ts[0]["arg"], "4 项 · 完成 1")

    def test_codex_update_plan_items(self):
        pl = {"type": "response_item", "payload": {"type": "function_call", "name": "update_plan", "call_id": "c1",
              "arguments": '{"plan":[{"step":"定位","status":"completed"},{"step":"修复","status":"in_progress"}]}'}}
        ts, _ = run([pl])
        self.assertEqual(ts[0]["todos"], [dict(s="completed", c="定位"), dict(s="in_progress", c="修复")])


class TestWorktreeTools(unittest.TestCase):
    ENTER = "Created worktree at “/r/.claude/worktrees/board-tree” on branch “worktree-board-tree”. The session is now working in the worktree."
    EXIT = "Exited worktree. Your work is preserved at “/r/.claude/worktrees/board-tree” on branch “worktree-board-tree”. Session is now back in “/r/scripts”."

    def test_enter_and_exit_are_their_own_kind(self):
        ts, _ = run([use("a", "EnterWorktree", name="board-tree"), res("a", self.ENTER),
                     use("b", "ExitWorktree", action="keep"), res("b", self.EXIT)])
        self.assertEqual([t["kind"] for t in ts], ["tree", "tree"])
        self.assertEqual(ts[0]["arg"], "EnterWorktree board-tree")
        self.assertEqual(ts[1]["arg"], "ExitWorktree keep")

    def test_describe(self):
        import tower_app.features.web.chat.mirror_tree as tr
        ts, _ = run([use("a", "EnterWorktree", name="board-tree"), res("a", self.ENTER),
                     use("b", "ExitWorktree", action="keep"), res("b", self.EXIT),
                     use("c", "ExitWorktree", action="remove"), res("c", "Exited worktree. Removed worktree and branch. Session is now back in “/r/scripts”."),
                     use("d", "EnterWorktree", name="x")])
        self.assertEqual(tr.describe(ts[0]), ("进入", "worktree board-tree", "新建分支 worktree-board-tree · 目录 /r/.claude/worktrees/board-tree"))
        self.assertEqual(tr.describe(ts[1]), ("退出", "worktree", "保留 · 分支 worktree-board-tree · 回到 /r/scripts"))
        self.assertEqual(tr.describe(ts[2])[:2], ("退出", "worktree"))
        self.assertIn("已删除", tr.describe(ts[2])[2])
        self.assertEqual(tr.describe(ts[3]), ("进入", "worktree x", ""))  # 还没有结果


class TestClaude(unittest.TestCase):
    def test_pair_status_and_run_is_not_err(self):
        ts, _ = run([use("a", "Bash", command="ls", description="列目录"), res("a", "x\ny", tur={"stdout": "x\ny", "stderr": ""}),
                     use("b", "Bash", command="false"), res("b", "Exit code 1\nboom", err=True), use("c", "Bash", command="sleep 9")])
        self.assertEqual([t["status"] for t in ts], ["ok", "err", "run"])
        self.assertEqual((ts[0]["desc"], ts[0]["out"]["head"]), ("列目录", ["x", "y"]))
        self.assertNotIn("out", ts[2])

    def test_out_head_tail_only(self):
        text = "\n".join(f"line{i}" for i in range(100))
        t = run([use("a", "Bash", command="x"), res("a", text, tur={"stdout": text})])[0][0]
        self.assertEqual((t["out"]["head"][0], t["out"]["tail"][-1], t["out"]["total"], len(t["out"]["head"])), ("line0", "line99", 100, 6))

    def _bash_out(self, text):
        t = run([use("a", "Bash", command="x"), res("a", text, tur={"stdout": text})])[0][0]
        return t["out"]["head"] + t["out"]["tail"]

    def test_out_strips_real_ansi_sgr(self):
        self.assertEqual(self._bash_out("\x1b[32mok\x1b[0m done \x1b[1;31mbad\x1b[0m"), ["ok done bad"])

    def test_out_strips_orphan_sgr_when_esc_was_dropped(self):
        self.assertEqual(self._bash_out("[32m.[0m [32m.[0m [1;31mF[0m"), [". . F"])

    def test_out_keeps_ordinary_brackets_and_lone_code(self):
        keep = "see [1] and [x] and a[2m] and [32m alone"
        self.assertEqual(self._bash_out(keep), [keep])  # 只有一处、没有成对的残码：不当颜色码剥

    def test_read_never_sends_body(self):
        t = run([use("a", "Read", file_path="/a/b.py"), res("a", "SECRET BODY", tur={"type": "text", "file": {"content": "SECRET BODY", "numLines": 42}})])[0][0]
        self.assertEqual(t["out"], {"head": [], "tail": [], "total": 42})
        self.assertNotIn("SECRET", json.dumps(t))

    def test_edit_diff_and_files_summary_in_time_order(self):
        sp = lambda n, a, d: {"filePath": "/r/x.py", "structuredPatch": [{"oldStart": n, "newStart": n, "lines": [" ctx", "-old"] * d + ["+new"] * a}]}  # noqa: E731
        ts, ov = run([use("a", "Edit", file_path="/r/x.py"), res("a", tur=sp(5, 2, 1)), use("b", "Edit", file_path="/r/x.py"), res("b", tur=sp(9, 1, 1)),
                      use("c", "Write", file_path="/r/n.py"), res("c", tur={"type": "create", "filePath": "/r/n.py", "content": "a\nb\n", "structuredPatch": []})])
        self.assertEqual((ts[0]["diff"]["add"], ts[0]["diff"]["del"]), (2, 1))
        self.assertEqual([(f["path"], f["add"], f["del"], f["isNew"], len(f["hunks"])) for f in ov["files"]], [("/r/x.py", 3, 2, False, 2), ("/r/n.py", 2, 0, True, 1)])
        self.assertEqual((ov["add"], ov["del"]), (5, 2))

    def test_failed_edit_has_no_diff(self):
        t = run([use("a", "Edit", file_path="/r/x.py"), res("a", "not found", err=True, tur="Error: x")])[0][0]
        self.assertEqual((t["status"], t.get("diff")), ("err", None))

    def test_secret_file_diff_hidden_and_lines_masked(self):
        d = md.from_claude("Edit", {}, {"filePath": "/r/.env", "structuredPatch": [{"oldStart": 1, "newStart": 1, "lines": ["-A=1", "+API_TOKEN=abcdef"]}]})
        self.assertTrue(d["hidden"])
        self.assertNotIn("abcdef", json.dumps(d))
        self.assertEqual((d["add"], d["del"]), (1, 1))
        d = md.from_claude("Edit", {}, {"filePath": "/r/a.py", "structuredPatch": [{"oldStart": 1, "newStart": 1, "lines": ["+password = 'hunter2'", "+h = 'Authorization: Bearer abcdefghijkl'"]}]})
        self.assertNotIn("hunter2", json.dumps(d))
        self.assertNotIn("abcdefghijkl", json.dumps(d))
        for p in ("a/secrets.json", "x/my_credentials.txt", "k.pem", "账号.txt"):
            self.assertTrue(md.hidden(p), p)
        self.assertFalse(md.hidden("a/env.py"))

    def test_diff_truncated(self):
        d = md.build("a.py", [{"os": 1, "ns": 1, "lines": [["+", "x"]] * 1000}])
        self.assertTrue(d["trunc"])
        self.assertEqual(len(d["hunks"][0]["lines"]), md.LIMIT)

    def test_arg_and_bash_raw(self):
        """本地展示原文：参数/描述不再打星号。"""
        t = run([use("a", "Bash", command="curl -H 'Authorization: Bearer abcdefghijkl' x\nexport A_TOKEN=zzz9", description="token=qq")])[0][0]
        self.assertIn("abcdefghijkl", t["arg"])
        self.assertIn("zzz9", t["arg"])
        self.assertIn("qq", t["desc"])
        self.assertLessEqual(len(run([use("a", "Bash", command="x" * 999)])[0][0]["arg"]), 200)

    def test_hidden_and_sidechain(self):
        ts, _ = run([use("a", "Agent", description="d"), use("b", "TaskCreate", subject="s")])
        self.assertEqual(ts, [])
        o = use("c", "Bash", command="ls")
        o["isSidechain"] = True
        self.assertEqual(run([o])[0], [])
        self.assertEqual(len(run([o], side=True)[0]), 1)

    def test_duplicate_ids_once(self):
        self.assertEqual(len(run([use("a", "Bash", command="ls"), use("a", "Bash", command="ls")])[0]), 1)


class TestTodo(unittest.TestCase):
    def test_todowrite_latest_wins(self):
        _, ov = run([use("a", "TodoWrite", todos=[{"content": "A", "status": "completed"}]),
                     use("b", "TodoWrite", todos=[{"content": "B", "status": "in_progress", "activeForm": "做 B"}, {"content": "C", "status": "pending"}])])
        t = ov["todo"]
        self.assertEqual((t["total"], t["done"], t["cur"], t["partial"]), (2, 0, "做 B", False))

    def test_task_create_update_replay(self):
        _, ov = run([use("a", "TaskCreate", subject="一", activeForm="做一"), res("a", tur={"task": {"id": "1"}}),
                     use("b", "TaskCreate", subject="二", activeForm="做二"), res("b", tur={"task": {"id": "2"}}),
                     use("c", "TaskUpdate", taskId="1", status="completed"), use("d", "TaskUpdate", taskId="2", status="in_progress")])
        t = ov["todo"]
        self.assertEqual([i["status"] for i in t["items"]], ["completed", "in_progress"])
        self.assertEqual((t["done"], t["cur"]), (1, "做二"))

    def test_partial_when_start_missing(self):
        t = todo.replay([("TaskUpdate", {"taskId": "7", "status": "in_progress", "activeForm": "做七"}, None)], whole=False)
        self.assertEqual((t["items"], t["cur"], t["partial"]), ([], "做七", True))
        t = todo.replay([("TaskCreate", {"subject": "x"}, {"task": {"id": "5"}})], whole=False)
        self.assertTrue(t["partial"])
        self.assertIsNone(todo.replay([]))

    def test_raw(self):
        t = todo.replay([("TodoWrite", {"todos": [{"content": "设 password=hunter2", "status": "pending"}]}, None)])
        self.assertIn("hunter2", json.dumps(t))  # 本地展示原文


def cx(typ, **kw):
    return {"type": "response_item", "timestamp": "t", "payload": {"type": typ, **kw}}


class TestCodex(unittest.TestCase):
    def test_exec_cmd_regex_and_exit_code(self):
        js = 'const r = await tools.exec_command({"cmd":"npm test && echo \\"hi\\"","workdir":"/x"});'
        ts, _ = run([cx("custom_tool_call", call_id="1", name="exec", input=js),
                     cx("custom_tool_call_output", call_id="1", output=[{"type": "input_text", "text": "Script completed\nWall time 0.1 seconds\nOutput:\n"}, {"type": "input_text", "text": "Exit code: 2\nfail"}]),
                     cx("function_call", call_id="2", name="shell", arguments=json.dumps({"command": ["bash", "-lc", "ls -la"]})),
                     cx("function_call_output", call_id="2", output="Exit code: 0\nok")])
        self.assertEqual([(t["kind"], t["arg"], t["status"]) for t in ts], [("bash", 'npm test && echo "hi"', "err"), ("bash", "ls -la", "ok")])

    def test_exec_without_cmd_falls_back(self):
        t = run([cx("custom_tool_call", call_id="1", name="exec", input="await foo()")])[0][0]
        self.assertTrue(t["arg"].startswith("执行脚本"))
        self.assertEqual(t["status"], "run")

    def test_apply_patch_in_js_and_plain(self):
        patch = "*** Begin Patch\n*** Update File: /a/b.py\n@@\n ctx\n-old\n+new\n+new2\n*** Add File: /a/c.py\n+hello\n*** End Patch"
        ts, ov = run([cx("custom_tool_call", call_id="1", name="exec", input="const patch = " + json.dumps(patch) + ";\nawait tools.apply_patch(patch);"),
                      cx("custom_tool_call_output", call_id="1", output="Script completed\nWall time 0 seconds\nOutput:\nDone!")])
        self.assertEqual([(t["kind"], t["arg"], t["diff"]["add"], t["diff"]["del"]) for t in ts], [("edit", "/a/b.py", 2, 1), ("write", "/a/c.py", 1, 0)])
        self.assertEqual((ov["add"], ov["del"], len(ov["files"])), (3, 1, 2))
        ts, _ = run([cx("custom_tool_call", call_id="2", name="apply_patch", input=patch), cx("custom_tool_call_output", call_id="2", output="ok")])
        self.assertEqual(len(ts), 2)

    def test_update_plan_is_todo(self):
        ts, ov = run([cx("function_call", call_id="1", name="update_plan", arguments=json.dumps({"plan": [{"step": "甲", "status": "completed"}, {"step": "乙", "status": "in_progress"}]}))])
        self.assertEqual(ts[0]["kind"], "todo")
        self.assertEqual((ov["todo"]["done"], ov["todo"]["cur"]), (1, "乙"))


if __name__ == "__main__":
    unittest.main()
