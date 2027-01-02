"""资料入口只在常驻右栏的宽度和朝向条件下隐藏。"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui
import tower_app.features.web.chat.mirror_ui_diff as diff
import tower_app.features.web.chat.mirror_ui_mat as mat


class TestMaterialsCss(unittest.TestCase):
    def test_mac_browser_closes_drawer_and_hides_its_entry(self):
        from tests.test_mirror_nav_perf import PerfDockLayoutTest

        markup = ('<style>' + ui.page_css() + '</style><div class="head"><div class="acts">'
                  '<button id="matbtn">资料</button></div></div><aside class="mat">资料正文</aside>'
                  '<script>var hooks=[],mounts=[];' + mat.MAT_JS + '</script>')
        result = PerfDockLayoutTest.run_browser(self, """
const button=page.locator('#matbtn'),drawer=page.locator('.mat'),root=page.locator('html');
await button.click();await drawer.waitFor({state:'visible'});
await root.evaluate(el=>el.classList.add('mac-browser-open'));
const states=[];
for (const width of [720,380]) {
 await page.setViewportSize({width,height:750});
 states.push([await button.isVisible(),await drawer.isVisible(),await page.locator('body.matopen').count()]);
}
await root.evaluate(el=>el.classList.remove('mac-browser-open'));
await page.setViewportSize({width:720,height:750});
return [states,await button.isVisible(),await drawer.isVisible()];
""", {'width': 720, 'height': 750}, markup)
        self.assertEqual(result, [[[False, False, 0]] * 2, True, False])

    def test_materials_button_hides_with_the_persistent_rail(self):
        condition = re.search(r'@media ([^{]+)\{\s*\.main\{', diff.DIFF_CSS).group(1)
        rule = re.search(r'@media ([^{]+)\{\.mat,#matbtn\{display:none\}\}', mat.MAT_CSS)
        self.assertIsNotNone(rule, "资料入口应与抽屉一起在常驻右栏布局隐藏")
        self.assertEqual(rule.group(1), condition)
        self.assertEqual(mat.MAT_CSS.count("#matbtn"), 1)
        self.assertIn(mat.MAT_CSS, ui.page_css())

    def test_core_css_keeps_shared_sheet_styles_without_docs_plugin(self):
        """任务弹层等核心组件共用的 .mh/.mx/.mbody/.mat/.rtab 样式必须在纯核心 CSS 中。"""
        for token in (".mh{", ".mx{", ".mbody{", ".mat{", ".rtab{"):
            self.assertIn(token, ui.CSS, token)


class TestRailHasNoMaterialsTab(unittest.TestCase):
    """右栏不再有「资料」页签；右栏本来藏着（无内容、无产物）时页签栏不画；老的 RT="mat"（资料）落回「任务和改动」。"""

    def test_no_materials_tab_button(self):
        import tower_app.features.web.chat.mirror_ui_subcards as codex
        body = re.search(r"function codexTabs\(\)\{.*?\n(?=function codexSheet)", codex.JS, re.S).group(0)
        self.assertNotIn("资料", body)
        self.assertNotIn('data-rt="mat"', body)
        self.assertIn("任务和改动", body)
        self.assertIn('return CXHTML?h+\'</div>\':""', body)  # 没有 Codex 时整条页签栏不画；产物/任务/改动是同屏分区，不是页签

    def test_rail_never_renders_materials_and_recovers_old_state(self):
        self.assertNotIn('RT==="mat"&&MATH', diff.DIFF_JS)
        self.assertIn('if(RT==="mat"||RT==="arts")RT="work"', diff.DIFF_JS)  # 老的「资料」「产物」页签状态落回分区视图
        self.assertNotIn('RT=RT==="mat"', mat.MAT_JS)  # 资料按钮不再切右栏页签

    def test_rail_has_no_old_todo_card(self):
        """右栏旧「任务 x/y」卡（feed 的 d.todo 回放）已删：下半区只剩 Git 面板；清单只在对话流末尾那张卡里。"""
        self.assertNotIn("if(TD)", diff.DIFF_JS)
        self.assertNotIn("titems", diff.DIFF_JS)
        self.assertNotIn("function titems", ui.JS)
        self.assertNotIn(".ti{", ui.CSS)

    def test_mobile_drawer_still_there(self):
        self.assertIn('toggle("matopen")', mat.MAT_JS)
