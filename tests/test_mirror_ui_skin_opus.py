"""opus 皮肤：规则全部有守卫、明暗规则各自走对闸门；天空 SVG 确定且小；无动画、无滤镜、无独立合成层；颜色引用变量。"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))

from tests import _theme_fixtures as theme_fx
op = theme_fx.opus_fixture()

SKIN = 'html[data-skin="opus"]'


def rules(css, media=()):
    """递归展开 @media，产出 (外层条件链, 选择器, 声明)。"""
    css = re.sub(r'/\*.*?\*/', '', css, flags=re.S)
    pos = 0
    while True:
        start = css.find('{', pos)
        if start < 0:
            assert not css[pos:].strip(), '规则尾部未解析'
            return
        header, depth, end = css[pos:start].strip(), 1, start + 1
        while depth:
            depth += (css[end] == '{') - (css[end] == '}')
            end += 1
        if header.startswith('@'):
            assert header.startswith('@media'), header
            yield from rules(css[start + 1:end - 1], media + (header,))
        else:
            for sel in op._split(header):
                yield media, sel, css[start + 1:end - 1]
        pos = end


class OpusSkinTest(unittest.TestCase):
    def test_readable_text_does_not_inherit_dimmed_opacity(self):
        selectors = ('.hub-count', '.ab.pri .od', '.awbtn-sent',
                     '.aw .awbtn-controls button::before',
                     '.aw .awbtn-controls button.rec[data-hint]::after',
                     '.pend', '.pdi.stale', '.main.busy', '.dc-sm', '.dc-hd em',
                     '.dc-t[readonly]', '.qc.st')
        found = list(rules(op.CSS))
        for target in selectors:
            bodies = [body for _, sel, body in found if sel.endswith(' body ' + target)]
            with self.subTest(selector=target):
                self.assertTrue(bodies, target)
                self.assertIn('opacity:1!important', ';'.join(bodies))
        # 推荐按钮的键/提示必须继承按钮前景色，不能改成普通次级字色。
        for target in ('.aw .awbtn-controls button::before',
                       '.aw .awbtn-controls button.rec[data-hint]::after'):
            bodies = [body for _, sel, body in found if sel.endswith(' body ' + target)]
            self.assertNotRegex(';'.join(bodies), r'(?:^|;)color:')
        target = [body for _, sel, body in found if sel.endswith(' body .chat .tsum .to')]
        self.assertIn('color:var(--mute)!important', ';'.join(target))

    def test_every_rule_guarded(self):
        found = list(rules(op.CSS))
        self.assertGreater(len(found), 100)
        for _, sel, _ in found:
            self.assertTrue(sel.startswith(SKIN), sel)

    def test_theme_rules_use_matching_gate(self):
        gates = {'light': ('[data-theme="light"]', ':not([data-theme="dark"])', '@media (prefers-color-scheme:light)'),
                 'dark': ('[data-theme="dark"]', ':not([data-theme="light"])', '@media (prefers-color-scheme:dark)')}
        seen = set()
        for media, sel, body in rules(op.CSS):
            mode = ('light' if op.DAWN_URI in body or 'color-scheme:light' in body else
                    'dark' if op.NIGHT_URI in body or 'color-scheme:dark' in body else None)
            if not mode:
                continue
            forced, negated, query = gates[mode]
            seen.add(mode)
            self.assertTrue(sel.startswith(SKIN + forced) or (media[:1] == (query,) and sel.startswith(SKIN + negated)), sel)
        self.assertEqual(seen, {'light', 'dark'})

    def test_sky_deterministic_and_small(self):
        self.assertLessEqual(len(op.night_svg().encode()) + len(op.dawn_svg().encode()), 24 * 1024)
        self.assertEqual(op.CSS.count('night.svg') + op.CSS.count('dawn.svg'), 4)  # 两种明暗 × 两道闸门

    def test_no_motion_filter_or_layer_promotion(self):
        css = op.CSS.lower()
        for word in ('animation', '@keyframes', 'transition', 'will-change', 'background-attachment', 'contain:strict'):
            self.assertNotIn(word, css)
        for value in re.findall(r'backdrop-filter:([^;}!]+)', css):
            self.assertEqual(value.strip(), 'none')

    def test_font_sizes_follow_default_skin(self):
        # 观星台不自定字号，全部沿用原版（含设置里的字号倍率）
        self.assertNotIn('font-size', op.CSS)
        self.assertNotIn('--o-fz-', op.CSS)

    def test_hover_keeps_the_solid_recommended_button(self):
        # 建议按钮是实心底配反色字：悬停只换底不换字就看不清
        hovers = [sel for _, sel, body in rules(op.CSS) if '.awbtn-controls button:hover' in sel and 'background' in body]
        self.assertTrue(hovers)
        for sel in hovers:
            self.assertIn(':not(.rec)', sel)

    def test_status_colors_come_from_palette(self):
        for name in ('run', 'done', 'old', 'you', 'wait'):
            self.assertNotRegex(op.CSS, rf'--{name}:#')
        self.assertIn('var(--o-run0)', op.CSS)


if __name__ == '__main__':
    unittest.main()
