"""回放评测台：逐轮写、相邻差异、汇总统计（写手 HTTP 全 mock）。"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_plugins.live_progress import draft_replay as rp


def jl(*objs):
    return "\n".join(json.dumps(o) for o in objs) + "\n"


def msgs(n):
    out = []
    for i in range(n):
        out += [dict(type="user", message=dict(role="user", content=f"需求{i}")),
                dict(type="assistant", message=dict(role="assistant", content=[dict(type="text", text=f"回复{i}")]))]
    return out


def caller(m):  # 每轮多一项，第 2 轮起把上一项标 completed
    n = m[1]["content"].count("需求") + 1
    todos = [{"content": f"项{i}", "status": "completed" if i < n - 1 else "in_progress"} for i in range(n)]
    return json.dumps({"todos": todos, "status": f"第{n}步", "next": "继续"}), {"prompt_tokens": 1000, "completion_tokens": 100}, 2.0


class TestReplay(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "s.jsonl")
        Path(self.path).write_text(jl(*msgs(6)), encoding="utf-8")

    def test_last_k_turns_each_calls_writer_once(self):
        rows = rp.replay(self.path, 3, "v1", caller)
        self.assertEqual([r["i"] for r in rows], [3, 4, 5])
        self.assertTrue(all(r["meta"]["ok"] for r in rows))
        self.assertTrue(all(r["digest_len"] > 0 for r in rows))

    def test_first_n_cold_start_replays_from_turn_one(self):
        rows = rp.replay(self.path, 3, "v4", caller, first_n=2)
        self.assertEqual([r["i"] for r in rows], [0, 1])

    def test_tasks_passed_to_every_turn(self):
        seen = []
        rp.replay(self.path, 2, "v4", lambda m: seen.append(m[1]["content"]) or ("{}", {}, 0), tasks=["大事A"])
        self.assertEqual(len(seen), 2)
        self.assertTrue(all("- 大事A" in x for x in seen))

    def test_final_items_filters_wrapup_and_label_dirs(self):
        snap = Path(self.tmp) / "tower-todo-ds" / "demo-v3"
        snap.mkdir(parents=True)
        for n, todos in (("001.json", ["旧"]), ("002.json", ["交付物A", "合并重启", "决定去留"])):
            (snap / n).write_text(json.dumps({"panel": {"todos": [{"content": c, "status": "pending"} for c in todos]}}), encoding="utf-8")
        self.assertEqual(rp.final_items(snap), ["交付物A"])
        self.assertIsNone(rp.final_items(Path(self.tmp) / "不存在"))
        rows = rp.replay(self.path, 2, "v4", caller)
        with mock.patch.dict(os.environ, {"TMPDIR": self.tmp}), mock.patch.object(rp, "replay", return_value=rows) as r, \
                contextlib.redirect_stdout(io.StringIO()):
            rp.main([self.path, "--name", "demo", "--label", "v4t", "--tasks-from", "v3"])
        self.assertEqual(r.call_args.kwargs["tasks"], ["交付物A"])
        self.assertTrue((Path(self.tmp) / "tower-todo-ds" / "demo.v4t.md").exists())

    def test_changes_between_versions(self):
        a, b = {"todos": [{"content": "A", "status": "in_progress"}, {"content": "X", "status": "pending"}], "status": "s", "next": "n"}, \
               {"todos": [{"content": "A", "status": "completed"}, {"content": "B", "status": "pending"}], "status": "s2", "next": "n"}
        self.assertEqual(rp.changes(a, b), ["+ B", "- X", "~ A：in_progress → completed", "≠ 现状/下一步更新"])
        self.assertEqual(rp.changes(a, a), [])

    def test_summary_stats_and_todo_file(self):
        rows = rp.replay(self.path, 4, "v1", caller)
        tf = os.path.join(self.tmp, "t.json")
        Path(tf).write_text(json.dumps({"todos": [{"content": "会话自写项", "status": "completed"}]}), encoding="utf-8")
        md = rp.summary("样本", "v1", rows, tf)
        self.assertIn("平均每轮：输入 1000 token / 输出 100 token / 2.0 秒；合计 4000/400 token", md)
        self.assertIn("模型回复不合规 0 轮", md)
        self.assertIn("会话自写项", md)
        self.assertEqual(md.count("## 第"), 4)

    def test_main_writes_snapshots_and_md_only_under_tmpdir(self):
        rows = rp.replay(self.path, 2, "v1", caller)
        with mock.patch.dict(os.environ, {"TMPDIR": self.tmp}), mock.patch.object(rp, "replay", return_value=rows), \
                contextlib.redirect_stdout(io.StringIO()):
            rp.main([self.path, "--name", "demo", "--turns", "2"])
        root = Path(self.tmp) / "tower-todo-ds"
        self.assertTrue((root / "demo.v4.md").exists())
        self.assertEqual(sorted(p.name for p in (root / "demo-v4").iterdir()), ["005.json", "006.json"])


if __name__ == "__main__":
    unittest.main()
