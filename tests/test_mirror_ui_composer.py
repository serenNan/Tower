"""双端统一 Alma 融合风格输入框样式与纯文字上下文标签回归测试。"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from feature_file import FeatureFile  # noqa: E402
from tower_app.features.web.chat import mirror_sessions_ui as ui  # noqa: E402
from tower_app.features.web.chat import mirror_ui_ring as ring_ui  # noqa: E402


class ComposerLayoutTest(FeatureFile):
    def test_two_row_card_neutral_focus_and_monochrome_send(self):
        self.set("{}")
        css = ui.page_css()
        self.assertIn("#say:not(.st-say-main){", css)
        self.assertIn("#say:not(.st-say-main) .atts{", css)
        self.assertIn("flex-wrap:wrap", css)
        self.assertIn("#say:not(.st-say-main)::before{display:none}", css)
        self.assertIn("flex:0 0 100%;width:100%", css)
        # 柔和中性焦框 + 单色高对比发送按钮，不画刺眼紫框/大紫圆
        self.assertIn("border-color:color-mix(in srgb,var(--fg) 22%,var(--line))", css)
        self.assertIn("background:var(--fg);color:var(--bg)", css)

    def test_strips_above_input_share_its_width(self):
        from tower_plugins.bots import memo_ui
        from tower_plugins.hub_answer import ui as answer_ui
        from tower_plugins.quota import tip_ui
        from tower_plugins.sleep import mirror_sleep_ui as sleep_ui
        self.set("{}")
        self.assertIn(":root{--col:" + ui.COL + "}", ui.page_css())
        self.assertRegex(ui.page_css(), r"@media \(max-width:899px\),\(pointer:coarse\)\{\s*:root\{--col:10px\}")  # 手机上输入框左右各 10
        for name, css in ((".ha", answer_ui.CSS), (".ha-tbar", answer_ui.CSS), (".bma", memo_ui.CSS),
                          (".qt", tip_ui.CSS), (".sl-sug", sleep_ui.CSS)):
            rules = re.findall(r"(?:^|[{},])" + re.escape(name) + r"(?:,[^{}]*)?\{([^}]*)\}", css, re.M)
            self.assertTrue(any("var(--col)" in r for r in rules), name)
            self.assertFalse([r for r in rules if re.search(r"(?<![-\w])(?:max-)?width:", r)], name)  # 再写死宽度就会跟输入框对不齐

    def test_no_dual_rings_no_green_dot_and_in_card_model_effort(self):
        self.set("{}")
        css = ui.page_css()
        js = ui.page_js()
        self.assertIn("#say:not(.st-say-main) .ctxr>svg{display:none}", css)
        self.assertNotIn(".ctx-v::before", css)
        self.assertIn('class="ctx-ic"', ring_ui.RING_JS)
        self.assertIn("cp-meta", js)
        self.assertLess(js.index("cp-btn cp-model"), js.index("cp-btn cp-eff"))
        self.assertIn("cp-top", js)
        self.assertIn(".cp-top{", css)
        self.assertIn("#act .obs-estimate{", css)
        self.assertIn("data-cp-lifted", css)
        self.assertIn("#say:not(.st-say-main) .obs-estimate{", css)
        self.assertIn("align-self:center", css)
        self.assertIn("mask:none", css)
        self.assertIn("#say:not(.st-say-main) .po-btn{", css)
        self.assertIn("#say:not(.st-say-main) .po-btn.busy{", css)
        self.assertIn("#say:not(.st-say-main) .po-undo:hover{", css)
        self.assertIn("order:5", css)
        self.assertIn("order:6", css)

    def test_mobile_touch_targets_keyboard_guards_and_plugin_isolation(self):
        self.set("{}")
        css = ui.page_css()
        self.assertIn("width:40px;height:40px", css)
        self.assertIn("order:-1;flex:0 0 100%", css)
        self.assertIn("env(safe-area-inset-bottom)", css)
        self.assertIn("body.kb:has(.own textarea:focus) #say:not(.st-say-main),body.kb:has(.own textarea:focus) .cp-top{display:none}", css)
        self.assertIn("#say.st-say-main .cp-meta,#say.st-say-main .cp-sp{display:none!important}", css)
        self.assertIn("#say:not(.st-say-main) .cp-meta{flex:1 1 0;min-width:0;overflow:hidden}", css)
        self.assertIn("#act:not([hidden]) .ak{flex:0 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}", css)
        self.assertIn("#say:not(.st-say-main).multi textarea{max-height:calc(var(--composer-limit,40vh) - 47px)}", css)
        self.assertIn("html[data-tabs] body #say:not(.st-say-main){margin-bottom:2px}", css)
        # 上移到 #cp-top 的 #stbar[data-cp-moved="1"] 不能再吃掉手机底部安全区
        self.assertIn('.stbar:not([data-cp-moved="1"])', css)
        self.assertIn("padding:10px 10px 6px 14px;border-radius:18px;gap:4px 2px", css)
        # 关掉插件后核心输入框样式零残留插件选择器
        self.set('{"forecast": false, "prompt_opt": false}')
        off_css = ui.page_css()
        self.assertNotIn(".obs-estimate", off_css)
        self.assertNotIn(".po-btn", off_css)
        self.assertIn("#say:not(.st-say-main){", off_css)


if __name__ == "__main__":
    unittest.main()
