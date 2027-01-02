"""历史页越过600条/16MiB仍可达，断线后按源序追补。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions as sess
import tower_app.features.web.chat.mirror_history as history


class TestHistory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "a.jsonl"
        self.pane = dict(id="w1:p1", sid="a", agent="claude")

    def write(self, count=700, padding=""):
        with self.path.open("w") as f:
            for n in range(count):
                row = dict(type="assistant", uuid="m"+str(n), timestamp=str(n), message=dict(content=[dict(type="text", text=f"message-{n}")]))
                row["nonpublic_padding"] = padding
                f.write(json.dumps(row) + "\n")

    def test_before_reaches_early_history_beyond_old_windows(self):
        self.write(700, "x" * 25000)
        self.assertGreater(self.path.stat().st_size, 16 * 1024 * 1024)
        anchor = sess._bubbles(sess._messages(str(self.path)), self.pane)[0][0]
        seen = []
        while True:
            page = history.page(str(self.path), self.pane, anchor, before=True)
            self.assertLessEqual(len(page["msgs"]), 80)
            seen[:0] = [m["id"] for m in page["msgs"]]
            if not page["more"]:
                break
            self.assertTrue(page["msgs"])
            anchor = page["msgs"][0]["id"]
        self.assertEqual(len(seen), 700 - sess.INITIAL_MSGS)
        self.assertIn("message-0", page["msgs"][0]["html"])

    def test_after_catches_all_gap_pages_in_source_order(self):
        self.write()
        with self.path.open() as f:
            all_items = sess._parse(f)
        ids = [sess._bubbles([m], self.pane)[0][0] for m in all_items]
        anchor, seen = ids[0], []
        while True:
            page = history.page(str(self.path), self.pane, anchor, before=False)
            self.assertEqual(page["order"], [m["id"] for m in page["msgs"]])
            self.assertLessEqual(len(page["msgs"]), 80)
            seen += page["order"]
            if not page["more_after"]:
                break
            anchor = page["order"][-1]
        self.assertEqual(seen, ids[1:])

    def test_missing_anchor_does_not_claim_end_of_history(self):
        self.write(2)
        page = history.page(str(self.path), self.pane, "a" * 12, before=False)
        self.assertTrue(page["reload"])
        self.assertIn("error", page)

    def test_old_image_remains_accessible_beyond_default_window(self):
        import base64
        self.write(700)
        rows = self.path.read_text().splitlines()
        first = json.loads(rows[0])
        data = base64.b64encode(b"image-bytes").decode()
        first["message"]["content"].append(dict(type="image", source=dict(type="base64", media_type="image/png", data=data)))
        rows[0] = json.dumps(first)
        self.path.write_text("\n".join(rows)+"\n")
        item = sess._parse([rows[0]])[0]
        bid = sess._bubbles([item], self.pane)[0][0]
        sess.mirror_img._seen.clear()  # 重启过、或记不得了：要能从会话记录里找回来
        with mock.patch.object(sess, "transcript_path", return_value=str(self.path)):
            self.assertEqual(sess.image(self.pane, bid, 0), (200, "image/png", b"image-bytes"))

    def tool_lines(self, count=3):
        return [json.dumps(dict(type="assistant", uuid="a"+str(i), timestamp="t"+str(i),
                               message=dict(content=[dict(type="tool_use", id="t"+str(i), name="Bash", input=dict(command="echo "+str(i)))])))
                for i in range(count)]

    def test_before_continuous_tools_across_tail_window(self):
        lines = self.tool_lines()
        anchor = sess._bubbles(sess._parse(lines[1:]), self.pane)[0][0]
        with mock.patch.object(history, "_tail_lines", side_effect=[(lines[1:], False), (lines, True)]):
            page = history.page(str(self.path), self.pane, anchor, before=True)
        self.assertNotIn("reload", page)
        self.assertEqual(len(page["msgs"]), 1)
        self.assertIn('data-k="t0"', page["msgs"][0]["html"])
        self.assertNotIn('data-k="t1"', page["msgs"][0]["html"])

    def test_after_continuous_tools_updates_anchor_and_has_no_gap(self):
        lines = self.tool_lines()
        anchor = sess._bubbles(sess._parse(lines[:2]), self.pane)[-1][0]
        result = json.dumps(dict(type="user", message=dict(content=[dict(type="tool_result", tool_use_id="t1", content="LATE_OK")])))
        with mock.patch.object(history, "_tail_lines", return_value=(lines+[result], True)):
            page = history.page(str(self.path), self.pane, anchor, before=False)
        self.assertFalse(page.get("reload", False))
        self.assertEqual(len(page["msgs"]), 2)
        self.assertEqual(page["msgs"][0]["id"], anchor)
        self.assertIn("LATE_OK", page["msgs"][0]["html"])
        self.assertEqual("".join(m["html"] for m in page["msgs"]).count('data-k="t2"'), 1)
        self.assertFalse(page["more_after"])

    def test_one_source_message_tools_are_bounded_and_stable(self):
        row = dict(type="assistant", uuid="many", timestamp="t", message=dict(content=[
            dict(type="tool_use", id="t"+str(i), name="Bash", input=dict(command="echo "+str(i))) for i in range(45)]))
        groups = sess._parse([json.dumps(row)])
        self.assertEqual([len(m[1]) for m in groups], [20, 20, 5])
        self.assertEqual(len({sess._bubbles([m], self.pane)[0][0] for m in groups}), 3)

    def test_same_text_source_ids_remain_distinct(self):
        self.write(3)
        rows = [json.loads(line) for line in self.path.read_text().splitlines()]
        for row in rows:
            row["timestamp"] = "same"
            row["message"]["content"][0]["text"] = "same"
        self.path.write_text("".join(json.dumps(row)+"\n" for row in rows))
        items = sess._messages(str(self.path))
        ids = [sess._bubbles([m], self.pane)[0][0] for m in items]
        self.assertEqual(len(set(ids)), 3)

    def test_questions_lists_only_latest_20_turns(self):
        with self.path.open("w") as f:
            for n in range(55):
                f.write(json.dumps(dict(type="user", uuid=f"u{n}", timestamp=f"2026-11-27T10:{n:02d}:00Z",
                                        message=dict(content=[dict(type="text", text=f"第{n}问内容")]))) + "\n")
                f.write(json.dumps(dict(type="assistant", uuid=f"a{n}", timestamp=f"2026-11-27T10:{n:02d}:01Z",
                                        message=dict(content=[dict(type="text", text=f"第{n}答")]))) + "\n")
        qs = history.questions(str(self.path), self.pane)["questions"]
        self.assertEqual(len(qs), 20)
        self.assertEqual(qs[0]["text"], "第35问内容")
        self.assertEqual(qs[-1]["text"], "第54问内容")
        # 最早一条仍可从首屏锚点一次直达
        anchor = sess._bubbles(sess._messages(str(self.path)), self.pane)[0][0]
        p = history.page(str(self.path), self.pane, anchor, before=True, until=qs[0]["id"])
        self.assertIn(qs[0]["id"], p["order"])
        # 文件追加新提问后缓存自动失效，窗口仍是最近 20 条
        with self.path.open("a") as f:
            f.write(json.dumps(dict(type="user", uuid="u55", timestamp="2026-11-27T11:00:00Z",
                                    message=dict(content=[dict(type="text", text="第55问内容")]))) + "\n")
        qs2 = history.questions(str(self.path), self.pane)["questions"]
        self.assertEqual(len(qs2), 20)
        self.assertEqual(qs2[0]["text"], "第36问内容")
        self.assertEqual(qs2[-1]["text"], "第55问内容")
        for _ in range(2):  # 头一次现算、第二次走缓存：总数都是整个会话的，不是列出来的 20
            self.assertEqual(history.questions(str(self.path), self.pane)["total"], 56)


if __name__ == "__main__":
    unittest.main()
