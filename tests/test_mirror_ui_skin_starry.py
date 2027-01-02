"""星空皮肤：每条规则都有皮肤守卫且只在深色生效；夜空 SVG 确定；无动画、无滤镜、体积受控。"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))

from tests import _theme_fixtures as theme_fx
st = theme_fx.starry_fixture()

SKIN = 'html[data-skin="starry"]'


def rules(css, media=()):
    """递归展开 @media/@supports，产出 (外层条件链, 选择器, 声明)。"""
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
        body = css[start + 1:end - 1]
        if header.startswith('@'):
            assert header.startswith(('@media', '@supports')), header
            yield from rules(body, media + (header,))
        else:
            for sel in st._split(header):
                yield media, sel, body
        pos = end


class StarrySkinTest(unittest.TestCase):
    def test_readable_text_does_not_inherit_dimmed_opacity(self):
        selectors = ('.hub-count', '.ab.pri .od', '.awbtn-sent',
                     '.aw .awbtn-controls button::before',
                     '.aw .awbtn-controls button.rec[data-hint]::after',
                     '.pend', '.pdi.stale', '.main.busy', '.dc-sm', '.dc-hd em',
                     '.dc-t[readonly]', '.qc.st')
        found = list(rules(st.CSS))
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

    def test_every_rule_guarded_and_dark_only(self):
        found = list(rules(st.CSS))
        self.assertGreater(len(found), 60)
        for media, sel, body in found:
            self.assertTrue(sel.startswith(SKIN), sel)
            if sel == SKIN:  # 唯一不带深色闸门的规则：只声明变量（夜空图、配色原值），不改任何外观
                self.assertTrue(all(d.split(':')[0].startswith('--st-') for d in body.split(';') if d), body[:80])
                continue
            forced = sel.startswith(SKIN + '[data-theme="dark"]')
            via_media = (sel.startswith(SKIN + ':not([data-theme="light"])')
                         and media and media[0] == '@media (prefers-color-scheme:dark)')
            self.assertTrue(forced or via_media, (media, sel))

    def test_svg_deterministic_and_small(self):
        self.assertLessEqual(len(st.sky_svg().encode()), 40 * 1024)
        self.assertNotIn('random', st.CSS)
        self.assertEqual(st.CSS.count('sky.svg'), 1)

    def test_no_animation_no_filter(self):
        css = st.CSS.lower()
        for word in ('animation', '@keyframes', 'transition', 'background-attachment', 'will-change'):
            self.assertNotIn(word, css)
        for value in re.findall(r'backdrop-filter:([^;}!]+)', css):
            self.assertEqual(value.strip(), 'none')
        self.assertIn('position:fixed', css)
        self.assertIn('contain:strict', css)

    def test_status_colors_stay_vivid_and_distinct(self):
        p = st.PALETTE
        keys = ('run', 'done', 'old', 'you', 'wait', 'acc')
        self.assertEqual(len({p[k] for k in keys}), len(keys))
        self.assertNotEqual(p['acc'], p['done'])


if __name__ == '__main__':
    unittest.main()
