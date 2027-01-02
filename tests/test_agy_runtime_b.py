"""Antigravity（agy）接入 B 步：会话号来源（hook 记映射表 + 台账优先）、会话文件定位、jsonl 解析、停放恢复。"""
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
import tower_app.features.web.core.mirror_locate as locate
import tower_app.features.web.home.mirror_session_discovery as disc
from tower_plugins.parking import park_resume
from tower_plugins.ai_agy import records as mirror_agy
from tower_app.features.web.core import step_rows as P

SID = "3d032b17-7824-455e-8e41-f0245ab6f5cb"
SID2 = "b377899e-eca9-4ae8-a88b-eceb8aa1fa12"


def L(o):
    return json.dumps(o, ensure_ascii=False)


def step(i, source, type_, **o):
    return L({"step_index": i, "source": source, "type": type_, "status": "DONE",
              "created_at": f"2026-11-21T05:5{i % 10}:00Z", **o})


def sample():
    return [
        step(0, "USER_EXPLICIT", "USER_INPUT",
             content="<USER_REQUEST>\n列一下当前目录\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\n"
                     "The current local time is: 2026-11-21T13:50:22+08:00.\n</ADDITIONAL_METADATA>\n"
                     "<USER_SETTINGS_CHANGE>\nThe user changed setting `Model Selection`.\n</USER_SETTINGS_CHANGE>"),
        step(1, "MODEL", "PLANNER_RESPONSE", model="gemini-3.8-flash-high", content="好的，我来看看。",
             thinking="thinking hard", input_tokens=10, output_tokens=2,
             tool_calls=[{"name": "run_command", "args": {"CommandLine": "ls"}}]),
        step(2, "MODEL", "GENERIC", content="Created At: 2026-11-21T13:50:42+08:00\n"
                                            "Completed At: 2026-11-21T13:50:46+08:00\na.py\nb.py"),
        step(3, "SYSTEM", "SYSTEM_MESSAGE", content="The following is a <SYSTEM_MESSAGE> not actually sent by the user."),
        step(4, "MODEL", "PLANNER_RESPONSE", model="gemini-3.8-flash-high", content="有 a.py 和 b.py。"),
        step(5, "USER_EXPLICIT", "USER_INPUT", content="<USER_REQUEST>\n再看下 mtime\n</USER_REQUEST>"),
        step(6, "MODEL", "PLANNER_RESPONSE", model="claude-sonnet-4-6",
             tool_calls=[{"name": "view_file", "args": {"Path": "/tmp/a.py"}},
                         {"name": "grep_search", "args": {"query": "x"}}]),
        step(7, "MODEL", "GENERIC", content="a.py 3m", status="ERROR"),
        "{坏行",
        L({"source": "MODEL", "type": "PLANNER_RESPONSE"}),  # 缺 step_index
    ]


def texts(msgs, role):
    return [m[2] for m in msgs if m[0] == {"user": "me", "assistant": "ai"}[role]]


def tools(msgs):
    return [t for m in msgs if m[0] == "tools" for t in m[1]]


class TestParse(unittest.TestCase):
    """解析要经 mirror_transcript_parse 的公共入口，才知道工具卡是否配对正确。"""

    def parse(self, lines):
        from tower_app.features.web.chat.mirror_transcript_parse import _parse
        from tower_app.features.web.core.step_rows import normalize
        objs = []
        for x in lines:
            try:
                objs.append(json.loads(x))
            except ValueError:
                continue  # 坏行跳过，跟线上读取一致
        return _parse([json.dumps(e, ensure_ascii=False) for e in normalize(objs)])

    def test_messages_tool_pairing_and_system_filtered(self):
        msgs = self.parse(sample())
        self.assertEqual(texts(msgs, "user"), ["列一下当前目录", "再看下 mtime"])  # 元数据与系统消息不显示
        self.assertEqual(texts(msgs, "assistant")[:2], ["好的，我来看看。", "有 a.py 和 b.py。"])
        got = tools(msgs)
        self.assertEqual(got[0]["name"], "Bash")
        self.assertEqual(got[0]["arg"], "ls")
        self.assertEqual(got[0]["status"], "ok")
        self.assertEqual(got[0]["out"]["head"], ["a.py", "b.py"])  # 时间戳前缀已剥掉
        self.assertEqual([t["name"] for t in got[1:]], ["Read", "Grep"])
        self.assertEqual(got[1]["status"], "err")  # 一步多调用：结果挂第一个，状态标错误

    def test_no_cross_step_pairing(self):
        """配对只在相邻两步之间：中间隔了别的步就不硬塞。"""
        # 工具调用后面紧跟的是不认得的记录（不是 GENERIC）：结果不能配到它头上
        for separator in (step(2, "SYSTEM", "SYSTEM_MESSAGE", content="x"),
                          step(2, "MODEL", "GENERIC", content="")):
            with self.subTest(separator=separator):
                lines = sample()[:2] + [separator, step(3, "MODEL", "GENERIC", content="不相邻的结果")]
                out = P.normalize([json.loads(line) for line in lines])
                self.assertEqual([row["type"] for row in out], ["user", "assistant"])

    def test_orphan_generic_dropped_and_unknown_skipped(self):
        lines = [step(0, "MODEL", "GENERIC", content="Created At: x\n孤立的工具结果"),
                 step(1, "MODEL", "WEIRD_TYPE", content="不知道是什么"),
                 step(2, "USER_EXPLICIT", "USER_INPUT", content="<USER_REQUEST>\nhi\n</USER_REQUEST>")]
        out = P.normalize([json.loads(x) for x in lines])
        self.assertEqual([e["type"] for e in out], ["user"])  # 孤立结果与未知类型都丢掉

    def test_other_runtime_lines_untouched(self):
        line = json.dumps({"type": "user", "uuid": "u", "message": {"role": "user", "content": "hi"}, "timestamp": "t"})
        objs = [json.loads(line)]
        self.assertIs(P.normalize(objs), objs)  # 不是 agy 的文件：原样返回同一列表

    def test_bad_rows_and_missing_fields(self):
        self.assertEqual(P.normalize([]), [])
        # 不成 record 的行原样留在输入里（normalize 只在认得 agy 记录时才重排），不报错也不变成消息
        objs = [{"step_index": 1, "source": "MODEL"}]
        self.assertIs(P.normalize(objs), objs)
        mixed = [{"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "hi"},
                 {"source": "MODEL", "type": "PLANNER_RESPONSE"}]
        self.assertEqual([e["type"] for e in P.normalize(mixed)], ["user"])

    def test_user_text_without_tags(self):
        out = P.normalize([{"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "直接说话"}])
        self.assertEqual(out[0]["message"]["content"], "直接说话")


class TestSplitModel(unittest.TestCase):
    def test_effort_split_from_model_name(self):
        self.assertEqual(mirror_agy.split_model("gemini-3.8-flash-high"), ("gemini-3.8-flash", "high"))
        self.assertEqual(mirror_agy.split_model("gemini-3.8-flash-medium"), ("gemini-3.8-flash", "medium"))
        self.assertEqual(mirror_agy.split_model("claude-sonnet-4-6"), ("claude-sonnet-4-6", ""))
        self.assertEqual(mirror_agy.split_model(""), ("", ""))


class TestLocate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        patch = mock.patch.dict(os.environ, {"TOWER_AGY_HOME": str(self.home)})
        patch.start()
        self.addCleanup(patch.stop)
        locate._TP.clear()

    def put(self, sid, body="", name="transcript_full.jsonl"):
        d = self.home / "brain" / sid / ".system_generated" / "logs"
        d.mkdir(parents=True, exist_ok=True)
        f = d / name
        f.write_text(body, encoding="utf-8")
        return str(f)

    def test_find_transcript_by_sid(self):
        f = self.put(SID, "\n".join(sample()))
        self.assertEqual(locate.find({"agent": "agy", "sid": SID}), f)
        self.assertEqual(locate.transcript_path({"agent": "agy", "sid": SID}), f)
        self.assertEqual(locate.root("agy"), str(self.home / "brain"))

    def test_bad_or_missing(self):
        self.put(SID)
        self.assertIsNone(locate.find({"agent": "agy", "sid": ""}))
        self.assertIsNone(locate.find({"agent": "agy", "sid": "not-a-uuid"}))
        self.assertIsNone(locate.find({"agent": "agy", "sid": SID2}))  # 目录不在
        self.put(SID, name="transcript.jsonl")  # 只有精简版也算没有
        self.assertIsNotNone(locate.find({"agent": "agy", "sid": SID}))

    def test_latest_model_and_text(self):
        f = self.put(SID, "\n".join(sample()))
        info = mirror_agy.latest(f)
        self.assertEqual(info["model"], "claude-sonnet-4-6")  # 最后一条带 model 的
        self.assertEqual(info["effort"], "")  # sonnet 没有档位词
        self.assertEqual(info["text"], "有 a.py 和 b.py。")  # 最后一条带文字的助手消息
        self.assertEqual(mirror_agy.latest(str(self.home / "无")),
                         {"model": "", "effort": "", "text": "", "used": None, "at": None})  # 读不到给空字段


class TestPaneMap(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.map = Path(tmp.name) / "agy-panes.json"
        patch = mock.patch.dict(os.environ, {"TOWER_AGY_PANES": str(self.map)})
        patch.start()
        self.addCleanup(patch.stop)
        mirror_agy._MAP.clear()

    def test_record_and_read_back(self):
        self.assertTrue(mirror_agy.record_pane("w3J:p12B", SID))
        self.assertEqual(mirror_agy.pane_sid("w3J:p12B"), SID)
        self.assertEqual(json.loads(self.map.read_text())["panes"], {"w3J:p12B": SID})
        # 同一 pane 换了会话：覆盖成最新的
        self.assertTrue(mirror_agy.record_pane("w3J:p12B", SID2))
        self.assertEqual(mirror_agy.pane_sid("w3J:p12B"), SID2)

    def test_rejects_bad_values(self):
        self.assertFalse(mirror_agy.record_pane("", SID))
        self.assertFalse(mirror_agy.record_pane("w3J:p1", "not-a-uuid"))
        self.assertIsNone(mirror_agy.pane_sid("w3J:没有"))

    def test_broken_map_file_is_not_fatal(self):
        self.map.write_text("{不是 json", encoding="utf-8")
        self.assertIsNone(mirror_agy.pane_sid("w3J:p1"))
        self.assertTrue(mirror_agy.record_pane("w3J:p1", SID))  # 写回时坏文件当空的

    def test_map_cache_invalidated_on_change(self):
        mirror_agy.record_pane("w3J:p1", SID)
        self.assertEqual(mirror_agy.pane_sid("w3J:p1"), SID)
        mirror_agy.record_pane("w3J:p2", SID2)
        self.assertEqual(mirror_agy.pane_sid("w3J:p2"), SID2)  # 改过文件要重读


class TestDiscovery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        mirror_agy._MAP.clear()
        patch = mock.patch.dict(os.environ, {"TOWER_AGY_PANES": str(self.dir / "agy-panes.json")})
        patch.start()
        self.addCleanup(patch.stop)

    def test_ledger_preferred_then_map(self):
        ledger = self.dir / "tasks.json"
        ledger.write_text(json.dumps({"tasks": [
            {"id": "5", "pane": "w1:p1", "state": "open", "runtime": "agy", "session": SID},
            {"id": "6", "pane": "w1:p2", "state": "open", "runtime": "claude", "session": SID2},
            {"id": "7", "pane": "w1:p3", "state": "open", "runtime": "agy", "session": "坏值"}]}), encoding="utf-8")
        mirror_agy.record_pane("w1:p3", SID2)  # 台账里 sid 不可用，用 hook 记的映射
        with mock.patch.dict(os.environ, {"TOWER_TASKS_FILE": str(ledger)}):
            self.assertEqual(disc.session_id({"pane_id": "w1:p1", "agent": "agy"}), SID)
            self.assertEqual(disc.session_id({"pane_id": "w1:p3", "agent": "agy"}), SID2)
            self.assertIsNone(disc.session_id({"pane_id": "w1:p2", "agent": "agy"}))  # 不是 agy 线
            self.assertIsNone(disc.session_id({"pane_id": "w1:p9", "agent": "agy"}))  # 什么都没有

    def test_agy_in_discovery_runtimes(self):
        self.assertIn("agy", disc.RUNTIMES)


class TestParkResume(unittest.TestCase):
    def test_resume_uses_conversation_flag(self):
        p = {"runtime": "agy", "session": SID, "model": "gemini-3.8-flash-high", "effort": "high", "cwd": "/"}
        self.assertEqual(park_resume.agent_args(p),
                         ["--conversation", SID, "--model", "gemini-3.8-flash-high", "--dangerously-skip-permissions"])
        self.assertEqual(park_resume.problem({"parked": p, "space": "w3J"}), "")

    def test_model_only(self):
        p = {"runtime": "agy", "session": SID, "model": "", "effort": "", "cwd": "/"}
        self.assertEqual(park_resume.agent_args(p), ["--conversation", SID, "--dangerously-skip-permissions"])

    def test_missing_session_is_not_auto_restored(self):
        p = {"runtime": "agy", "session": "", "cwd": "/"}
        self.assertTrue(park_resume.problem({"parked": p, "space": "w3J"}))


if __name__ == "__main__":
    unittest.main()
