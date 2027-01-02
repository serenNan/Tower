"""待办页末尾的原生折叠箭头须能滚出性能圆圈的点击区。"""
import unittest
from unittest import mock

from tests import test_mirror_nav_perf as perf
import tower_plugins.todo.mirror_backlog_ui as todo_ui


@unittest.skipUnless(perf.NODE, '需要 node')
class PerfTodoLayoutTest(unittest.TestCase):
    run_browser = perf.PerfDockLayoutTest.run_browser

    def test_completed_arrow_scrolls_above_dot_and_still_toggles(self):
        items = [(i, False, f'待办 {i}') for i in range(20)] + [(20, True, '已处理')]
        with mock.patch.object(todo_ui.todo, 'items', return_value=items):
            fixture = todo_ui.get('/todo', 'fixture-token')[0]
        got = self.run_browser('''await page.evaluate(()=>window.scrollTo(0,document.body.scrollHeight));
let before=await page.evaluate(()=>{let s=document.querySelector('.fin>summary'),r=s.getBoundingClientRect(),n=document.querySelector('.tn').getBoundingClientRect();
return {gap:n.top-r.bottom,dot:getComputedStyle(document.querySelector('#tn-perf>summary')).display,hit:s.contains(document.elementFromPoint(r.left+4,r.bottom-4)),x:r.left+4,y:r.bottom-4}});
await page.mouse.click(before.x,before.y);return {before,open:await page.locator('.fin').evaluate(e=>e.open)};''', fixture=fixture)
        self.assertEqual(got['before']['dot'], 'none', got)
        self.assertGreaterEqual(got['before']['gap'], 0, got)
        self.assertTrue(got['before']['hit'], got)
        self.assertTrue(got['open'], got)

    def test_desktop_keeps_original_bottom_space(self):
        with mock.patch.object(todo_ui.todo, 'items', return_value=[]):
            fixture = todo_ui.get('/todo', 'fixture-token')[0].replace('<head>', '<head><script>localStorage.setItem("tn-rail","1")</script>', 1)  # 设置里选了左边竖条
        got = self.run_browser('''return await page.evaluate(()=>{let r=document.getElementById('tn-perf').getBoundingClientRect();
return [getComputedStyle(document.body).paddingBottom,r.left,innerHeight-r.bottom]});''',
                               {'width': 900, 'height': 844}, fixture=fixture)
        self.assertEqual(got, ['0px', 16, 2])
