"""任务卡里已完成的任务归到最下面一组「已完成 N 件」，默认收起；右栏卡和窄屏弹层同一份 HTML，展开状态由前端 body.gdopen 控制。"""
import os
import tempfile
import unittest
from unittest.mock import patch

from tower_plugins.task_list import goal_store as gs
from tower_plugins.task_list import mirror_goal_card as card
from tests.recap_html import without_recap

LINE = {"id": 7, "created": "2026-11-19T10:00", "state": "working", "pane": "w1:p1"}
PANE = {"id": "w1:p1"}


class GoalFoldTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"TOWER_GOALS_DIR": os.path.join(tmp.name, "g")})
        env.start()
        self.addCleanup(env.stop)
        self.key = gs.line_key(LINE)

    def add(self, *titles):
        for t in titles:
            gs.add(self.key, t)

    def test_done_grouped_after_open_ones_order_kept(self):
        self.add("甲已完成", "乙进行中", "丙未开始", "丁已完成", "戊未开始")
        gs.done(self.key, 1)
        gs.done(self.key, 4)
        gs.doing(self.key, 2)
        out = without_recap(card.render(PANE, LINE))
        head = out.index('class="gdh"')
        order = [out.index(t) for t in ("乙进行中", "丙未开始", "戊未开始")]
        self.assertEqual(order, sorted(order))                 # 未完成（进行中 + 未开始）顺序不变
        self.assertLess(max(order), head)                      # 都在组头上面
        self.assertGreater(out.index("甲已完成"), head)         # 已完成的在组里
        self.assertLess(out.index("甲已完成"), out.index("丁已完成"))
        self.assertIn("已完成 2 件", out)
        self.assertEqual(out.count('class="gdh"'), 1)

    def test_done_rows_still_clickable_li(self):
        self.add("甲")
        gs.done(self.key, 1)
        out = card.render(PANE, LINE)
        self.assertIn('<ul class="gl gdl"><li class="dn" title="已完成 · 点一下放进输入框">', out)

    def test_no_done_no_header(self):
        self.add("只有未完成")
        out = without_recap(card.render(PANE, LINE))
        self.assertNotIn("gdh", out)
        self.assertNotIn("已完成", out)

    def test_all_done_single_row_and_main_goal_kept(self):
        gs.set_main(self.key, "总目标")
        self.add("甲", "乙")
        gs.done(self.key, 1)
        gs.done(self.key, 2)
        out = card.render(PANE, LINE)
        self.assertIn("已完成 2 件", out)
        self.assertIn('class="gm"', out)
        self.assertNotIn('<ul class="gl">', out)               # 没有「未完成」那组列表
        self.assertLess(out.index('class="gm"'), out.index('class="gdh"'))

    def test_css_and_js_contract(self):
        css, js = card.CSS, card.JS
        self.assertIn(".gc .gdl{display:none", css)
        self.assertIn("body.gdopen .gc .gdl{display:block}", css)
        self.assertIn('closest(".gc .gdh")', js)
        self.assertIn('"tn-gdone:"+P', js)                     # 按会话记
        self.assertIn("try{", js)
        self.assertIn("catch(e)", js)
        self.assertIn('classList.toggle("gdopen"', js)

    def test_group_header_keyboard_accessible(self):
        self.assertIn('role="button" tabindex="0"', open(card.__file__, encoding="utf-8").read())
        self.assertIn('e.key==="Enter"||e.key===" "', card.JS)
        self.assertIn("gdToggle()", card.JS)


if __name__ == "__main__":
    unittest.main()
