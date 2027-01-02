"""窄屏（右栏隐藏时）会话页顶栏「任务」按钮 + 底部弹层：同一份 goals HTML，不另立渲染。"""
import re
import unittest

from tower_plugins.task_list import mirror_goal_sheet as sh


class GoalSheetTest(unittest.TestCase):
    def test_button_hidden_until_js_and_labeled(self):
        b = sh.button()
        self.assertIn('id="gbtn"', b)
        self.assertIn(" hidden", b)
        self.assertIn('aria-label="任务"', b)
        self.assertIn('class="pill ico"', b)  # 跟顶栏现有图标按钮同款同尺寸

    def test_sheet_has_close_and_body(self):
        s = sh.sheet()
        for needle in ('id="gsheet"', 'id="gsx"', 'id="gsbody"', "<b>任务</b>"):
            self.assertIn(needle, s)

    def test_css_all_selectors_scoped_and_hidden_on_wide(self):
        css = sh.CSS
        self.assertIn("@media (min-width:1100px) and (orientation:landscape){#gbtn,.gsheet{display:none}}", css)
        self.assertIn("max-height:70dvh", css)
        self.assertIn("env(safe-area-inset-bottom)", css)
        self.assertIn("body.gsopen .scrim{opacity:1;pointer-events:auto}", css)
        # 新增类只有 gsheet/gsn/gsopen/gbtn；选择器不得出现无专属前缀的裸 .gc/.mbody 等全局规则
        for sel in re.findall(r"(?:^|\})\s*([^{}@]+)\{", css):
            for part in sel.split(","):
                self.assertRegex(part.strip(), r"^(#gbtn|\.gsheet|body\.gsopen|#gsheet)", part)

    def test_js_wiring(self):
        js = sh.JS
        for needle in ("function gsSync()", "function gsClose()", "GOALH", 'closest("#gbtn")', 'closest("#gsx")',
                       'id==="scrim"', '"Escape"', "mounts.push(", "hooks.push(", '.gl li'):
            self.assertIn(needle, js)

    def test_js_counts_unfinished_and_hides_when_empty(self):
        js = sh.JS
        self.assertIn('class="(?:td|ing|wt(?: wu)?)"', js)  # 未完成数 = 未完成 + 进行中 + 等别人 + 等你操作
        self.assertIn("""'class="gl'""", js)     # 有任务行（含全部已完成时只剩 class="gl gdl" 的折叠组）/ 终极目标才显示按钮
        self.assertIn('class="gm"', js)

    def test_esc_only_intercepts_when_open_and_click_keeps_sheet_if_not_added(self):
        js = sh.JS
        self.assertIn('e.key==="Escape"&&document.body.classList.contains("gsopen")', js)  # 没开不拦
        self.assertIn("e.stopImmediatePropagation()}},true)", js)                           # 开着：capture 阶段拦，只关弹层
        self.assertIn("gsInp()&&!gsInp().disabled)gsClose()", js)                           # 输入框没了/禁用 = 没放进去，不收


if __name__ == "__main__":
    unittest.main()
