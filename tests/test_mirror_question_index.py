"""提问目录的增量读：结果与整份解析一致；会话长大后只解新增的行，不再每来一条消息就重读整份。"""
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as sess  # noqa: E402,F401
import tower_app.features.web.chat.mirror_history as history  # noqa: E402
import tower_app.features.web.chat.mirror_question_index as index  # noqa: E402
import tower_app.features.web.chat.mirror_branch as branch  # noqa: E402
from tower_app.features.web.chat.mirror_transcript_parse import _parse  # noqa: E402

CARD = "AWAITING:\n1. 你拍 合不合：合（建议）/先不合"


class QuestionIndex(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "a.jsonl"
        self.pane = dict(id="w1:p1", sid="a", agent="claude")
        self.last, self.n = None, 0
        for c in (history._QCACHE, index._CACHE):
            c.clear()
            self.addCleanup(c.clear)

    def row(self, kind, content=None, parent="", **extra):
        self.n += 1
        uid = f"n{self.n}"
        o = dict(type=kind, uuid=uid, parentUuid=self.last if parent == "" else parent, sessionId="a",
                 timestamp=f"2026-12-25T00:{self.n // 60:02d}:{self.n % 60:02d}Z", **extra)
        if content is not None:
            o["message"] = dict(role=kind, content=content)
        self.last = uid
        return o

    def text(self, kind, text, **kw):
        return self.row(kind, [dict(type="text", text=text)], **kw)

    def add(self, *rows, end="\n"):
        with self.path.open("a") as f:
            f.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows[:-1])
                    + json.dumps(rows[-1], ensure_ascii=False) + end)

    def ask(self):
        return history.questions(str(self.path), self.pane)["questions"]

    def full(self):
        """整份解析的结果（agent 不写 claude 就走原来的读法）。"""
        with mock.patch.dict(history._QCACHE, clear=True):
            return history.questions(str(self.path), dict(self.pane, agent=""))["questions"]

    def mixed(self):
        png = base64.b64encode(b"\x89PNG" + b"0" * 50).decode()
        img = dict(type="image", source=dict(type="base64", media_type="image/png", data=png))
        return [
            self.text("user", "第一问"),
            self.row("assistant", [dict(type="tool_use", id="t1", name="Bash", input=dict(command="ls"))]),
            self.row("user", [dict(type="tool_result", tool_use_id="t1", content="很长" * 5000)], toolUseResult="很长" * 5000),
            self.text("assistant", "做完了\n\n" + CARD),
            self.text("user", "先不合"),
            self.text("assistant", "好"),
            self.row("user", [img, dict(type="text", text="看这张图")]),
            self.row("user", [img, img]),
            self.row("attachment", attachment=dict(type="queued_command", prompt="中途插一句")),
            self.row("attachment", attachment=dict(type="file", displayPath="a.py", content=dict(type="text"))),
            self.row("system", subtype="compact_boundary", compactMetadata=dict(trigger="auto")),
            self.row("user", "压缩摘要正文", isCompactSummary=True),
            self.row("attachment", attachment=dict(type="queued_command", prompt="压缩带回来的，不算新问")),
            self.row("user", "系统包装", isMeta=True),
            dict(self.row("system", subtype="informational", level="notice"), content="普通系统提示"),
            dict(self.row("system", subtype="informational", level="notice"), content=CARD),
            self.text("user", "合"),
            self.row("user", '<cross-session-message from="x" from-name="别的会话">转达一句</cross-session-message>', isMeta=True),
            self.row("user", '<channel source="telegram">渠道里问的</channel>', isMeta=True),
            self.row("user", "整段字符串的问法"),
            dict(self.text("user", "子代理里的话", parent=None), isSidechain=True),
            dict(type="custom-title", customTitle="标题"),
        ]

    def test_same_as_reading_the_whole_file(self):
        rows = self.mixed()
        for r in rows:  # 一行一行长出来，每一步都要跟整份解析一致
            self.add(r)
            self.assertEqual(self.ask(), self.full(), r)
        got = self.ask()
        self.assertEqual([q["text"] for q in got][:3], ["第一问", "先不合", "看这张图"])
        self.assertEqual((got[1]["mark"], got[2]["shots"], got[3]["shots"]), ("reply", 1, 2))
        self.assertEqual({q["text"]: q["mark"] for q in got[5:]}, {"合": "reply", "渠道里问的": "", "整段字符串的问法": ""})

    def test_growth_only_decodes_the_new_rows(self):
        self.add(*[self.text("user" if i % 2 else "assistant", f"第{i}条") for i in range(400)])
        self.ask()
        self.add(self.text("user", "新的一问"))
        with mock.patch.object(json, "loads", wraps=json.loads) as loads:
            got = self.ask()
        self.assertEqual(got[-1]["text"], "新的一问")
        self.assertLess(loads.call_count, 5)  # 原来是整份 401 行全解一遍

    def test_whole_file_is_never_pulled_into_memory(self):
        self.add(*self.mixed())
        with mock.patch.object(history, "_tail_lines", side_effect=AssertionError("整份读进内存")):
            self.assertTrue(self.ask())

    def test_kept_rows_drop_tool_output_and_images(self):
        self.add(*self.mixed())
        self.assertGreater(self.path.stat().st_size, 60000)
        self.assertLess(len(json.dumps(index.rows(str(self.path)), ensure_ascii=False)), 6000)

    def test_resubmitted_prompt_is_replaced_after_growth(self):
        """没等回答就改了重发：先前那条在后来的行里才被证明作废。"""
        first = self.text("user", "开头")
        reply = self.text("assistant", "答")
        self.add(first, reply, self.text("user", "写错的问法"))
        self.assertEqual([q["text"] for q in self.ask()], ["开头", "写错的问法"])
        self.add(self.text("user", "改好的问法", parent=reply["uuid"]))
        self.assertEqual([q["text"] for q in self.ask()], ["开头", "改好的问法"])
        self.assertEqual(self.ask(), self.full())

    def test_restore_evidence_refreshes_an_unchanged_file(self):
        a, b = self.text("user", "留下的"), self.text("assistant", "答")
        cut, end = self.text("user", "撤回的"), self.text("assistant", "已经答过")
        self.add(a, b, cut, end, self.text("user", "另起一支", parent=b["uuid"]))
        self.assertIn("撤回的", [q["text"] for q in self.ask()])
        self.addCleanup(branch._POINTS.pop, "a", None)
        branch.confirm(dict(sid="a", cut=cut["uuid"], parent=b["uuid"], end=end["uuid"]))
        self.assertEqual([q["text"] for q in self.ask()], ["留下的", "另起一支"])

    def test_unfinished_last_row_and_rewrite(self):
        self.add(self.text("user", "一"), self.text("user", "二"), end="")  # 末行还没写换行
        self.assertEqual([q["text"] for q in self.ask()], ["一", "二"])
        with self.path.open("a") as f:
            f.write("\n")
        self.add(self.text("user", "三"))
        self.assertEqual([q["text"] for q in self.ask()], ["一", "二", "三"])
        self.path.write_text("")
        self.add(self.text("user", "重写过的"))
        self.assertEqual([q["text"] for q in self.ask()], ["重写过的"])

    def test_cached_rows_are_not_changed_by_parsing(self):
        self.add(*self.mixed())
        before = json.dumps(index.rows(str(self.path)), ensure_ascii=False)
        self.ask()
        self.assertEqual(json.dumps(index.rows(str(self.path)), ensure_ascii=False), before)

    def test_cache_is_bounded(self):
        for i in range(index._CACHE_MAX + 5):
            p = Path(self.tmp.name) / f"b{i}.jsonl"
            p.write_text(json.dumps(self.text("user", "问")) + "\n")
            index.rows(str(p))
        self.assertEqual(len(index._CACHE), index._CACHE_MAX)
        self.assertIn(str(p), index._CACHE)

    def test_other_agents_keep_the_old_reader(self):
        self.add(*self.mixed())
        for agent in ("pi", "agy", "codex"):
            with mock.patch.object(index, "rows", side_effect=AssertionError(agent)):
                history._QCACHE.clear()
                history.questions(str(self.path), dict(self.pane, agent=agent))


if __name__ == "__main__":
    unittest.main()
