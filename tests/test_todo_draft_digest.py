"""轮摘要：按轮切、工具摘要、AWAITING 拆出、旧清单调用与系统通知不入素材、长度受控。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tower_plugins.live_progress import draft_digest as dd


def user(text):
    return dict(type="user", uuid="u", timestamp="t", message=dict(role="user", content=text))


def asst(*blocks):
    return dict(type="assistant", uuid="a", timestamp="t", message=dict(role="assistant", content=list(blocks)))


def tool(name, **inp):
    return dict(type="tool_use", id="x", name=name, input=inp)


def text(s):
    return dict(type="text", text=s)


def lines(*objs):
    return [json.dumps(o) for o in objs]


class TestDigest(unittest.TestCase):
    def test_turns_split_tools_and_awaiting(self):
        turns = dd.parse_turns(lines(
            user("加个按钮"),
            asst(tool("Read", file_path="/a/b/foo.py"), tool("Read", file_path="/a/b/foo.py")),
            asst(tool("mcp__tower-todo__todo_write", todos=[]), tool("TodoWrite", todos=[])),
            asst(text("按钮加好了，测试过了。\nAWAITING:\n1. 你拍 合并：合/不合")),
            user("合"), asst(text("已合"))))
        self.assertEqual([t["user"] for t in turns], ["加个按钮", "合"])
        self.assertEqual(turns[0]["tools"], ["Read foo.py", "Read foo.py"])  # 旧清单调用不入素材
        self.assertEqual(turns[0]["reply"], "按钮加好了，测试过了。")
        self.assertIn("你拍 合并", turns[0]["await"])
        self.assertNotIn("AWAITING", turns[0]["await"])
        self.assertEqual(turns[1]["await"], "")

    def test_tool_result_and_system_notice_are_not_turns_or_replies(self):
        turns = dd.parse_turns(lines(
            user("干活"),
            asst(text("A process claiming the address uds:/tmp/x asked to be told")),
            dict(type="user", uuid="r", message=dict(role="user", content=[dict(type="tool_result", tool_use_id="x", content="out")])),
            asst(text("真正的回复"))))
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0]["reply"], "真正的回复")

    def test_build_window_and_budget(self):
        objs = []
        for i in range(10):
            objs += [user(f"需求{i}" + "长" * 500), asst(tool("Bash", description=f"步骤{i}"), text("回复" + "字" * 900))]
        turns = dd.parse_turns(lines(*objs))
        out = dd.build(turns, 9, "最初" * 400)
        self.assertEqual(out.count("【第"), 4)  # 只带最近 4 轮
        self.assertIn("←最新一轮", out.split("【第4轮")[1])
        self.assertIn("需求9", out)
        self.assertNotIn("需求5", out)
        self.assertLess(len(out), 3000)
        self.assertEqual(dd.build(turns, 1).count("【第"), 2)  # upto 前不足 4 轮就有几轮带几轮

    def test_digest_from_file_uses_head_for_first_request(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write("\n".join(lines(user("最初要做A"), asst(text("好")), user("再做B"), asst(text("好的")))) + "\n")
        out = dd.digest(f.name)
        self.assertIn("【最初需求】最初要做A", out)
        self.assertIn("再做B", out)
        self.assertEqual(dd.digest(f.name, 0).count("【第"), 1)

    def test_empty_transcript(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write("not json\n")
        self.assertEqual(dd.digest(f.name), "")


if __name__ == "__main__":
    unittest.main()
