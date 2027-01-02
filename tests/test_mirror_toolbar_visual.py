"""会话页顶栏/输入区的视觉候选 A–D：断言真实拼接后的 CSS 里规则存在、顺序对、状态色与间距没被动。

只读 CSS 字符串，不启浏览器；几何数字来自 headless 实测，写在报告里不在这里复跑。
断言都写成「改坏了就失败」的形式：宽选择器漏掉 :not(.stop) / gap 被顺手改 / 40px 被 36px 盖回，都直接红。
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_app.features.web.chat.mirror_sessions_ui import CSS
import tower_app.features.web.chat.mirror_ui_a as mirror_ui_a


def rules(css):
    """[(selector, body)]：先去注释再取最内层声明块，@media 外壳不算规则。"""
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r'([^{}]+)\{([^{}]*)\}', css)]


def values(css, selector, prop):
    return [m.group(1) for sel, body in rules(css) if sel == selector
            for m in [re.search(prop + r':([^;}]+)', body)] if m]


class ToolbarVisualCssTest(unittest.TestCase):
    def test_a_top_icons_use_faint_and_hover_falls_back_to_fg(self):
        faint = [sel for sel, body in rules(CSS) if re.search(r'color:var\(--faint\)', body)]
        self.assertTrue(faint)
        # 三个入口（工具钮 / ⋯ 菜单 summary / 两枚折叠钮）都降到三级色
        for target in ('.head .acts>.pill', '.head .acts .menu>summary', '.head .foldbtn'):
            self.assertTrue([sel for sel in faint if target in sel], target)
        # 状态色不许被降噪吃掉：把 .pill 写宽、漏掉 :not(.stop)/:not(.on)/:not(.bark-btn) 就失败
        for sel in faint:
            if '.pill' in sel:
                for guard in (':not(.stop)', ':not(.on)', ':not(.bark-btn)'):
                    self.assertIn(guard, sel)
            self.assertNotIn('.stop', sel.replace(':not(.stop)', ''))
            self.assertNotIn('.on', sel.replace(':not(.on)', '').replace(':not(.bark-btn)', ''))
        # hover / 展开回一级色
        fg = [sel for sel, body in rules(CSS) if re.search(r'color:var\(--fg\)', body)]
        self.assertTrue([sel for sel in fg if '.head .acts>.pill' in sel and ':hover' in sel])
        self.assertTrue([sel for sel in fg if '.menu[open]>summary' in sel])
        # 两枚折叠钮同色：默认 faint、hover 一级，且 .off 态仍只靠充填表达
        self.assertTrue([sel for sel in faint if '.head .foldbtn' in sel])
        self.assertTrue([sel for sel in fg if '.head .foldbtn:hover' in sel])
        self.assertIn('fill:var(--sunk)', dict(rules(CSS))['.foldbtn.off svg rect'])
        self.assertFalse([sel for sel, body in rules(CSS) if '.foldbtn.off' in sel and 'color:' in body])
        # 停止键实心态未动
        self.assertIn('.pill.stop{justify-content:center;width:30px;padding:0;border-radius:50%;'
                      'background:var(--acc);color:var(--acc-fg)', CSS)

    def test_b_focus_visible_limited_to_toolbar_and_submit(self):
        self.assertIn('.head .acts>.pill:focus-visible,.head .acts .menu>summary:focus-visible,'
                      '.say button[type=submit]:focus-visible'
                      '{outline:2px solid var(--acc);outline-offset:2px}', CSS)
        # 不把 outline 撒到整个 .pill / .say button（加号键、圆环不抢焦点环）
        self.assertNotIn('.pill:focus-visible{', CSS)
        self.assertNotIn('.say button:focus-visible', CSS)

    def test_c_composer_focus_border_mixes_accent(self):
        # 45% 对 --card 只有 3.49:1 / 3.52:1，提到 70% 才够焦点可感知
        self.assertIn('.say:focus-within{border-color:color-mix(in srgb,var(--acc) 70%,transparent)}', CSS)
        self.assertNotIn('var(--acc) 45%,transparent)}', CSS)
        self.assertNotIn('.say:focus-within{border-color:var(--faint)}', CSS)

    def test_d_submit_40_after_a_style_override(self):
        rule = '.say button[type=submit]{width:40px;height:40px}'
        self.assertIn(rule, CSS)
        # A 风格里 36px 的覆写必须在前，否则会被它盖回 36
        older = '.say button[type=submit]{order:4;width:36px;height:36px;margin:0}'
        self.assertIn(older, mirror_ui_a.CSS)
        self.assertGreater(CSS.rindex(rule), CSS.index(older))
        # 加号键与圆环尺寸不变
        self.assertIn('.say .plus{order:2;width:36px;height:36px}', mirror_ui_a.CSS)
        self.assertIn('width:30px;height:30px', CSS)

    def test_gap_and_head_height_unchanged(self):
        # 只认选择器完全相等的那条，避免 @media 里的覆写蒙混过关
        self.assertEqual(values(CSS, '.acts', 'gap'), ['6px'])
        self.assertEqual(set(values(CSS, '.head', 'min-height')), {'46px'})
        # 既有覆写：窄屏收纳 2px、有 #sw 时 4px，都不许丢
        self.assertEqual(values(CSS, '.head .acts', 'gap'), ['2px'])
        self.assertEqual(values(CSS, 'body:has(#sw) .acts', 'gap'), ['4px'])
        # 折叠钮图标尺寸是它们唯一的几何声明，别在颜色改动里被顺手删
        self.assertEqual(values(CSS, '.foldbtn svg', 'width'), ['20px'])


if __name__ == '__main__':
    unittest.main()
