import re
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "central-hub" / "scripts"))
import json, os, tempfile, time
import tower_app.features.web.chat.mirror_subagents as sa  # noqa: E402


def lines(*objs):
    return "".join(json.dumps(o) + "\n" for o in objs)


def tool(name, **inp):
    return {"type": "assistant", "isSidechain": True, "message": {"role": "assistant", "content": [{"type": "tool_use", "name": name, "input": inp}]}}


class Fix(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.main = self.d / "s1.jsonl"
        self.sub = self.d / "s1" / "subagents"
        self.sub.mkdir(parents=True)

    def agent(self, aid, desc="任务", tid=None, age=0, rows=None, model="claude-opus", **extra):
        f = self.sub / f"agent-{aid}.jsonl"
        f.write_text(lines(*(rows or [{"type": "user", "isSidechain": True, "message": {"role": "user", "content": "干活"}}])))
        (self.sub / f"agent-{aid}.meta.json").write_text(json.dumps({"description": desc, "toolUseId": tid, "model": model, "agentType": "x", **extra}))
        os.utime(f, (time.time() - age, time.time() - age))
        return f

    def main_with_results(self, *tids):
        self.main.write_text(lines(*({"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": t, "content": "ok"}]}} for t in tids)))


class TestList(Fix):
    def test_status_and_order(self):
        self.main_with_results("tu_done")
        self.agent("a000001", "已完成的", tid="tu_done", age=5)
        self.agent("a000002", "停了的", tid="tu_x", age=600)
        self.agent("a000003", "在跑的", tid="tu_y", rows=[tool("Bash", command="npm test")], age=3)
        r = sa.list_agents(str(self.main))
        self.assertEqual([(a["desc"], a["status"]) for a in r], [("在跑的", "在跑"), ("已完成的", "完成"), ("停了的", "已停")])
        self.assertEqual(sa.step_text(r[0]), "正在执行命令：npm test")
        self.assertEqual(sa.step_text(r[1]), "已完成")
        self.assertIsNone(r[1]["step"])
        self.assertEqual(r[0]["model"], "claude-opus")

    def test_done_beats_recent_write(self):
        self.main_with_results("t1")
        self.agent("a000001", tid="t1", age=1)
        self.assertEqual(sa.list_agents(str(self.main))[0]["status"], "完成")

    def test_background_launch_ack_and_blob_not_done(self):
        ack = {"type": "user", "toolUseResult": {"isAsync": True, "status": "async_launched"},
               "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "Async agent launched"}]}}
        blob = {"type": "api-request-blob", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "x"}]}}
        self.main.write_text(lines(ack, blob))
        self.agent("a000001", tid="t1", age=3)
        self.assertEqual(sa.list_agents(str(self.main))[0]["status"], "在跑")

    def test_meta_finished_is_done(self):
        self.main.write_text("")
        self.agent("a000001", tid="t1", age=3, finished=True)
        self.assertEqual(sa.list_agents(str(self.main))[0]["status"], "完成")

    def test_quiet_background_agent_still_running(self):
        self.main.write_text("")
        self.agent("a000001", tid="t1", age=200)  # 长命令里好一阵不写记录
        self.assertEqual(sa.list_agents(str(self.main))[0]["status"], "在跑")

    def test_max_20_and_ignored_names(self):
        self.main.write_text("")
        for i in range(25):
            self.agent(f"a{i:06x}")
        (self.sub / "agent-XYZ.jsonl").write_text("{}")
        (self.sub / "notes.txt").write_text("x")
        self.assertEqual(len(sa.list_agents(str(self.main))), 20)

    def test_raw_description_and_missing_meta(self):
        self.main.write_text("")
        self.agent("a000001", desc="查 token=abc123 的来源")
        self.assertEqual(sa.list_agents(str(self.main))[0]["desc"], "查 token=abc123 的来源")  # 本地展示原文
        (self.sub / "agent-a000001.meta.json").unlink()
        self.assertEqual(sa.list_agents(str(self.main))[0]["desc"], "a000001")

    def test_no_dir_or_codex(self):
        self.assertIsNone(sa.list_agents(str(self.d / "nope.jsonl")))
        self.assertIsNone(sa.list_agents("/x/rollout-2026-abc.jsonl"))
        self.assertEqual(sa.render("w1:p1", []), None)

    def test_render(self):
        self.main.write_text("")
        self.agent("a000001", "甲", rows=[tool("Read", file_path="a.py")])
        r = sa.render("w1:p1", sa.list_agents(str(self.main)))
        self.assertEqual(r["pill"], "⧉ Subagent · 1 个在跑")
        self.assertIn('href="/s/w1%3Ap1/a/a000001"', r["list"])
        self.assertIn("正在读文件：a.py", re.sub(r"<[^>]+>", "", r["list"]))
        self.agent("a000001", "甲", age=900)
        self.assertIsNone(sa.render("w1:p1", sa.list_agents(str(self.main))))  # 全部不在跑：胶囊隐藏

    def test_render_marks_running_and_includes_codex(self):
        """在跑的实心 ●，Codex 后台任务也列出来，右侧写 codex；空闲的 Codex 是空心 ○。"""
        self.main.write_text("")
        self.agent("a000001", "甲", rows=[tool("Read", file_path="a.py")])
        cx = [dict(id="w1:p2", sid="s2", name="改样式", status="在跑", agent="codex", model="gpt-6.1-sol"), dict(id="w1:p3", sid="s3", name="查日志", status="空闲", agent="codex")]
        r = sa.render("w1:p1", sa.list_agents(str(self.main)), cx)
        self.assertIn('class="dot run"', r["list"])
        self.assertIn('<a href="/s/w1%3Ap2"><span class="dot run" data-k="codex"></span><span class="tx"><span class="nm">改样式</span><span class="sm">codex gpt-6.1-sol · 在跑</span>', r["list"])
        self.assertIn('<span class="dot" data-k="codex"></span><span class="tx"><span class="nm">查日志</span><span class="sm">codex · 空闲</span>', r["list"])
        self.assertEqual(r["pill"], "⧉ Subagent · 2 个在跑")
        only = sa.render("w1:p1", [], cx)  # 没有 subagent 只有 Codex 也要出列表
        self.assertIn("改样式", only["list"])
        self.assertIsNone(sa.render("w1:p1", [], []))

    def test_render_only_running(self):
        self.agent("a000001", "已完成的", tid="tu_done", age=5)
        self.main_with_results("tu_done")
        self.agent("a000003", "在跑的", tid="tu_y", rows=[tool("Bash", command="npm test")], age=3)
        r = sa.render("w1:p1", sa.list_agents(str(self.main)))
        self.assertEqual(r["pill"], "⧉ Subagent · 1 个在跑")
        self.assertIn("在跑的", r["list"])
        self.assertNotIn("已完成的", r["list"])
        self.assertEqual(len(sa.list_agents(str(self.main))), 2)  # 只读页、卡片仍能找到完成的


class TestSafety(Fix):
    def test_label_uses_agent_name_then_falls_back(self):
        """子会话短名优先用 herdr agent 名（同目录两个 DS 才分得开），没有才退回会话标题，最后才是 id。"""
        from unittest import mock
        from tower_plugins.live_progress import mirror_todo_owner
        with mock.patch.object(mirror_todo_owner, "panes", return_value={"w1:p2": {"name": "todo-fix"}}):
            self.assertEqual(sa.label({"id": "w1:p2", "name": "改样式"}), "todo-fix")
        with mock.patch.object(mirror_todo_owner, "panes", return_value={}):
            self.assertEqual(sa.label({"id": "w1:p2", "name": "改样式"}), "改样式")
            self.assertEqual(sa.label({"id": "w1:p2"}), "w1:p2")

    def test_agent_file_ids(self):
        self.main.write_text("")
        self.agent("a1b2c3d4")
        self.assertIsNotNone(sa.agent_file(str(self.main), "a1b2c3d4"))
        for bad in ("", "../x", "a../../s1", "A1B2C3D4", "a12", "a" + "f" * 41, "agent-a1b2c3d4", "a1b2c3d4\n"):
            self.assertIsNone(sa.agent_file(str(self.main), bad), bad)

    def test_symlink_escape_rejected(self):
        self.main.write_text("")
        secret = self.d / "secret.jsonl"
        secret.write_text(lines({"type": "user", "isSidechain": True, "message": {"role": "user", "content": "机密"}}))
        os.symlink(secret, self.sub / "agent-a0000aa.jsonl")
        self.assertIsNone(sa.agent_file(str(self.main), "a0000aa"))
        self.assertEqual(sa.list_agents(str(self.main)), [])


if __name__ == "__main__":
    unittest.main()
