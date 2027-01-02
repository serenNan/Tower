"""待办事项：.local/待办事项.md 的增删勾选、并发改动对不上就拒绝、页面转义和 POST 白名单。"""
import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_plugins.todo.mirror_backlog as bl
import tower_plugins.todo.mirror_backlog_ui as ui

DAY = datetime.date(2026, 10, 20)


class Env(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.f = Path(d) / "todo.md"
        p = mock.patch.dict(os.environ, {"TOWER_TODO_FILE": str(self.f)})
        p.start()
        self.addCleanup(p.stop)


class TestStore(Env):
    def test_add_creates_file_with_head(self):
        self.assertTrue(bl.change("add", text="  想法   一 ", today=DAY))
        s = self.f.read_text(encoding="utf-8")
        self.assertTrue(s.startswith("# 待办事项"))
        self.assertIn("- [ ] 想法 一（10-20 加）\n", s)
        self.assertEqual(bl.items(), [(0, False, "想法 一（10-20 加）")])

    def test_done_undo_del_keep_other_lines(self):
        self.f.write_text("# 待办事项\n\n手写说明\n- [ ] 甲\n- [x] 乙\n", encoding="utf-8")
        self.assertTrue(bl.change("done", 0, "甲"))
        self.assertTrue(bl.change("undo", 1, "乙"))
        self.assertEqual(bl.items(), [(0, True, "甲"), (1, False, "乙")])
        self.assertTrue(bl.change("del", 0, "甲"))
        self.assertEqual(self.f.read_text(encoding="utf-8"), "# 待办事项\n\n手写说明\n- [ ] 乙\n")

    def test_rejects_stale_or_bad(self):
        self.f.write_text("- [ ] 甲\n", encoding="utf-8")
        for args in (("done", 0, "别的"), ("done", 3, "甲"), ("done", "0", "甲"), ("boom", 0, "甲"), ("add", None, ""), ("add", None, "x" * 501)):
            with self.subTest(args=args):
                self.assertFalse(bl.change(*args))
        self.assertEqual(self.f.read_text(encoding="utf-8"), "- [ ] 甲\n")


class TestUi(Env):
    def test_escape_and_done_folded(self):
        self.f.write_text("- [ ] <b>甲</b>\n- [x] 乙\n", encoding="utf-8")
        h = ui.body()
        self.assertIn('data-t="&lt;b&gt;甲&lt;/b&gt;"', h)
        self.assertNotIn("<b>甲", h)
        self.assertIn("<summary>已完成 1</summary>", h)
        self.f.write_text("", encoding="utf-8")
        self.assertIn("还没有待办", ui.body())

    def test_post_whitelist(self):
        self.assertEqual(ui.post({"op": "add", "t": "x", "evil": 1})[0], 400)
        self.assertEqual(ui.post(None)[0], 400)
        self.assertEqual(ui.post({"op": "add", "t": 5})[0], 400)
        code, body = ui.post({"op": "add", "t": "新想法"})
        self.assertEqual(code, 200)
        self.assertIn("新想法", json.loads(body)["html"])
        self.assertEqual(ui.post({"op": "done", "i": 0, "t": "不对"})[0], 409)

    def test_page_and_feed(self):
        page, ctype = ui.get("/todo", "tok")
        self.assertTrue(ctype.startswith("text/html"))
        self.assertIn('aria-current=page', page.split('<a href="/todo"', 1)[1][:20])
        self.assertIn("<title>待办事项</title>", page)
        self.assertEqual(ui.get("/todo/m")[1], "application/json")

    def test_phone_moves_reminder_and_session_under_the_text(self):
        """手机上提醒时间、会话号换到第二行，正文不被挤成一条；没有这两样的行照旧。"""
        self.assertIn("@media(max-width:600px){.td li:has(>:is(.td-remind,.td-session))>.tx{flex:1 1 calc(100% - 112px)}"
                      ".td li>:is(.td-remind,.td-session){order:1}", ui.editor_ui.CSS)

    def test_touch_targets_reach_forty_pixels(self):
        """触屏上圈、改、叉的点按范围 ≥40px；改和叉中间那 10px 空隙各占一半，不会想改却删掉。"""
        css = ui.editor_ui.CSS
        self.assertIn("@media(pointer:coarse){.td li>button{position:relative}", css)
        self.assertIn(".td li>.td-edit::after{inset:-8px -5px -8px -15px}.td li>.rm::after{inset:-10px -15px -10px -5px}", css)
        self.assertIn(".td li{display:flex;align-items:flex-start;gap:10px;", ui.CSS)  # 空隙改了，上面的 5px 要跟着改


if __name__ == "__main__":
    unittest.main()
