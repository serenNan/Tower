"""公开正文和工具内容按需读取：不改源、不泄内部Read、页间仍遮码。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_img as mirror_img
import tower_app.features.web.chat.mirror_content as content
import tower_app.features.web.chat.mirror_transcript_parse as parse


class TestContent(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "a.jsonl"
        self.path.touch()
        self.pane = dict(id="w1:p1", sid="s1", agent="claude")
        patch = mock.patch.object(content, "transcript_path", return_value=str(self.path))
        patch.start()
        self.addCleanup(patch.stop)

    def put(self, obj):
        with self.path.open("a") as f:
            f.write(json.dumps(obj) + "\n")

    def body(self, text, **kw):
        self.put(dict(type="assistant", uuid="m1", timestamp="t1", message=dict(role="assistant", content=[dict(type="text", text=text)]), **kw))
        msgs = parse._parse(self.path.read_text().splitlines())
        m = msgs[0]
        return m[6]["id"] if len(m) > 6 else mirror_img.bid(*[m[i] for i in (0, 2, 3)])

    def tool(self, name="Bash", text="ok", command="echo ok"):
        self.put(dict(type="assistant", uuid="call", message=dict(content=[dict(type="tool_use", id="t1", name=name, input=dict(command=command))])))
        self.put(dict(type="user", uuid="result", message=dict(content=[dict(type="tool_result", tool_use_id="t1", content=text)])))

    def read_all(self, kind, ref):
        pages, cursor = [], None
        while True:
            code, data = content.get(self.pane, kind, ref, cursor)
            self.assertEqual(code, 200, data)
            self.assertFalse(data["masked"])  # 本地展示原文
            pages.append(data["text"])
            self.assertLessEqual(len(data["text"].encode()), content.PAGE_BYTES)
            if data["eof"]:
                self.assertIsNone(data["next"])
                return "".join(pages)
            self.assertTrue(data["next"])
            cursor = data["next"]

    def test_complete_long_body_and_unicode_pages(self):
        text = "正文" * 5000 + "UNIQUE_AFTER_CUT"
        ref = self.body(text)
        with mock.patch.object(content, "PAGE_BYTES", 127):
            self.assertEqual(self.read_all("text", ref), text)

    def test_tool_full_input_middle_and_long_lines(self):
        text = "\n".join(str(n) for n in range(20)) + "\n" + "长" * 500 + "TAIL_MARKER"
        command = "echo " + "x" * 300 + "ARGUMENT_TAIL"
        self.tool(text=text, command=command)
        self.assertEqual(self.read_all("output", "t1"), text)
        self.assertEqual(json.loads(self.read_all("input", "t1"))["command"], command)

    def test_raw_text_across_page_boundary(self):
        ref = self.body("x" * 61 + " password=not-for-page <script>done</script>")
        with mock.patch.object(content, "PAGE_BYTES", 64):
            text = self.read_all("text", ref)
        self.assertIn("not-for-page", text)  # 本地展示按原文
        self.assertIn("password=not-for-page", text)
        self.assertIn("<script>", text)  # JSON纯文本，由前端textContent渲染。

    def test_read_private_sidechain_and_invalid_refs_refused(self):
        self.tool(name="Read", text="PRIVATE_READ")
        for kind in ("input", "output"):
            self.assertEqual(content.get(self.pane, kind, "t1")[0], 404)
        self.assertEqual(content.get(self.pane, "output", "/etc/passwd")[0], 400)
        self.assertEqual(content.get(self.pane, "private", "t1")[0], 400)
        self.assertEqual(content.get(None, "text", "a" * 12)[0], 404)
        self.path.write_text("")
        ref = mirror_img.bid("ai", "SIDECHAIN", "t1")
        self.put(dict(type="assistant", timestamp="t1", isSidechain=True, message=dict(content=[dict(type="text", text="SIDECHAIN")])))
        self.assertEqual(content.get(self.pane, "text", ref)[0], 404)

    def test_forged_cursor_other_pane_and_source_rewrite(self):
        ref = self.body("public " * 200)
        with mock.patch.object(content, "PAGE_BYTES", 64):
            code, first = content.get(self.pane, "text", ref)
            self.assertEqual(code, 200)
            self.assertEqual(content.get(self.pane, "text", ref, "forged")[0], 400)
            other = dict(self.pane, id="w1:p2")
            self.assertEqual(content.get(other, "text", ref, first["next"])[0], 400)
            self.path.write_text(self.path.read_text().replace("public", "edited"))
            self.assertEqual(content.get(self.pane, "text", ref, first["next"])[0], 409)


class TestAgyContent(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "transcript_full.jsonl"
        self.path.touch()
        self.pane = dict(id="w3J:p14K", sid="851d8833-e253-447b-bc41-e1f5320c836b", agent="agy")
        patch = mock.patch.object(content, "transcript_path", return_value=str(self.path))
        patch.start()
        self.addCleanup(patch.stop)

    def put(self, obj):
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")

    def read_all(self, kind, ref):
        pages, cursor = [], None
        while True:
            code, data = content.get(self.pane, kind, ref, cursor)
            self.assertEqual(code, 200, data)
            pages.append(data["text"])
            if data["eof"]:
                self.assertIsNone(data["next"])
                return "".join(pages)
            cursor = data["next"]

    def test_agy_long_user_and_assistant_body_paging(self):
        utext = "用户长文" * 600 + "USER_TAIL"
        atext = "助手长文" * 600 + "AI_TAIL"
        self.put(dict(step_index=0, source="USER_EXPLICIT", type="USER_INPUT", status="DONE",
                      created_at="2026-11-22T04:00:00Z", content=f"<USER_REQUEST>\n{utext}\n</USER_REQUEST>"))
        self.put(dict(step_index=1, source="MODEL", type="PLANNER_RESPONSE", status="DONE",
                      created_at="2026-11-22T04:00:01Z", content=atext))
        msgs = parse._parse(self.path.read_text(encoding="utf-8").splitlines())
        uref, aref = msgs[0][6]["id"], msgs[1][6]["id"]
        with mock.patch.object(content, "PAGE_BYTES", 127):
            self.assertEqual(self.read_all("text", uref), utext)
            self.assertEqual(self.read_all("text", aref), atext)

    def test_agy_public_tool_input_output_paging_and_private_read_refused(self):
        cmd = "echo " + "a" * 300 + "CMD_TAIL"
        out = "\n".join(f"line-{i}" for i in range(40)) + "\nOUT_TAIL"
        self.put(dict(step_index=2, source="MODEL", type="PLANNER_RESPONSE", status="DONE",
                      tool_calls=[dict(name="run_command", args=dict(CommandLine=cmd))]))
        self.put(dict(step_index=3, source="MODEL", type="GENERIC", status="DONE",
                      content=f"Created At: 2026-11-22T04:00:02Z\nCompleted At: 2026-11-22T04:00:03Z\n{out}"))
        self.put(dict(step_index=4, source="MODEL", type="PLANNER_RESPONSE", status="DONE",
                      tool_calls=[dict(name="read_file", args=dict(Path="/etc/secret"))]))
        self.put(dict(step_index=5, source="MODEL", type="GENERIC", status="DONE",
                      content="Created At: t\nCompleted At: t\nPRIVATE_BODY"))
        with mock.patch.object(content, "PAGE_BYTES", 127):
            self.assertEqual(json.loads(self.read_all("input", "agy-2:t0"))["command"], cmd)
            self.assertEqual(self.read_all("output", "agy-2:t0"), out)
        for kind in ("input", "output"):
            self.assertEqual(content.get(self.pane, kind, "agy-4:t0")[0], 404)


if __name__ == "__main__":
    unittest.main()
