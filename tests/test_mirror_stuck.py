import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "central-hub", "scripts"))
import tower_app.features.web.home.mirror_list as mirror_list  # noqa: E402
import tower_app.features.notify.reminders.mirror_stuck as mirror_stuck  # noqa: E402
import tower_app.features.web.home.mirror_summary as mirror_summary  # noqa: E402

ERR = "API Error: Connection lost mid-response. The response above may be incomplete."


def line(role, content, **kw):
    return json.dumps({"type": role, "message": {"role": role, "content": content}, **kw}).encode()


def asst(text):
    return line("assistant", [{"type": "text", "text": text}])


class StuckTest(unittest.TestCase):
    def test_error_last_is_stuck(self):
        self.assertEqual(mirror_stuck.error_of([line("user", "hi"), asst("好的"), asst(ERR)]), ERR)

    def test_new_output_after_error_not_stuck(self):
        self.assertEqual(mirror_stuck.error_of([asst(ERR), line("user", "继续")]), "")
        self.assertEqual(mirror_stuck.error_of([asst(ERR), asst("好的，接着做")]), "")
        self.assertEqual(mirror_stuck.error_of([asst(ERR), line("user", [{"type": "tool_result", "content": "x"}])]), "")

    def test_non_message_lines_ignored(self):
        junk = [json.dumps({"type": "system", "content": "x"}).encode(), b"", b"{broken"]
        self.assertEqual(mirror_stuck.error_of([asst(ERR)] + junk), ERR)
        self.assertEqual(mirror_stuck.error_of([]), "")

    def test_file_and_enrich_cache(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "t.jsonl")
            open(p, "wb").write(b"\n".join([line("user", "hi"), asst(ERR)]))
            self.assertEqual(mirror_stuck.stuck(p), ERR)
            self.assertEqual(mirror_stuck.stuck(os.path.join(d, "none")), "")
            g = [("s", [{"id": "w1:p1", "name": "总管", "status": "空闲", "color": "#888", "sid": "x"}])]
            mirror_summary.enrich(g, lambda pane: p, lambda path: "")
            self.assertEqual(g[0][1][0]["stuck"], ERR)
            open(p, "ab").write(b"\n" + asst("恢复了"))
            mirror_summary.enrich(g, lambda pane: p, lambda path: "")
            self.assertEqual(g[0][1][0]["stuck"], "")

    def test_views_mark_stuck(self):
        pane = {"id": "w1:p1", "name": "#5 测试", "status": "空闲", "color": "#888", "sid": "x", "stuck": ERR}
        self.assertIn('class="stk"', mirror_list.side([("s", [pane])], None))
        self.assertNotIn('class="stk"', mirror_list.side([("s", [{**pane, "stuck": ""}])], None))


if __name__ == "__main__":
    unittest.main()
