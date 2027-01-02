"""Tivano 正式主题：隔离、静态、原字号、配色状态与背景滑块。"""
import re
import unittest

from tests import _theme_fixtures as theme_fx
from tests.test_mirror_ui_skin_opus import rules
import tower_app.features.web.core.mirror_themes as themes
import tower_app.features.web.core.mirror_ui_bgalpha as alpha
tivano = theme_fx.tivano_fixture()


CONTROL_COLORS = r"""(e,pseudo) => {
 const canvas=document.createElement('canvas');canvas.width=canvas.height=1;
 const ctx=canvas.getContext('2d'),pixel=()=>Array.from(ctx.getImageData(0,0,1,1).data).slice(0,3);
 const ancestors=[];for(let p=e;p;p=p.parentElement)ancestors.unshift(p);
 ctx.fillStyle='#000';ctx.fillRect(0,0,1,1);
 for(const p of ancestors){ctx.fillStyle=getComputedStyle(p).backgroundColor;ctx.fillRect(0,0,1,1)}
 const bg=pixel(),style=getComputedStyle(e,pseudo||null);
 const opacity=ancestors.reduce((n,p)=>n*Number(getComputedStyle(p).opacity),1)*(pseudo?Number(style.opacity):1);
 ctx.globalAlpha=opacity;ctx.fillStyle=style.color;ctx.fillRect(0,0,1,1);
 return {bg,fg:pixel(),color:style.color,opacity};
}"""

class TivanoSkinTest(unittest.TestCase):
    def test_landscape_has_blue_layers_and_visible_alpha_range(self):
        from tests.test_mirror_ui_skin_contrast import rgb, mix
        for mode in ('light', 'dark'):
            colors = [rgb(c) for c in tivano.WALL_COLORS[mode]]
            self.assertGreater(max(c[2] for c in colors) - min(c[2] for c in colors), .20)
            self.assertGreater(max(c[2] for c in colors), .50)
            surface = rgb('#fff' if mode == 'light' else '#1e1e20')
            for name, (base, floor) in tivano.MATERIALS[mode].items():
                strongest = max(colors, key=lambda c: sum(abs(a-b) for a,b in zip(surface,c)))
                normal = mix(surface, strongest, base)
                clear = mix(surface, strongest, max(floor, base * .35))
                self.assertGreater(sum(abs(a-b) for a,b in zip(normal, clear)) * 255 / 3, 12, (mode, name))
        found = list(rules(tivano.CSS))
        self.assertTrue(any(sel.endswith(' body .main') and 'background:var(--ti-reading)!important' in body for _, sel, body in found))
        self.assertTrue(any(sel.endswith(' body .say') and 'background:var(--ti-panel)!important' in body for _, sel, body in found))

    def test_formal_registration_and_no_preview(self):
        meta = themes.get_theme('tivano')
        self.assertIsNotNone(meta)
        self.assertEqual(meta['name'], 'Tivano')
        self.assertEqual(meta['background'], 'both')
        for word in ('tv-', 'preview', 'MutationObserver', 'skeleton'):
            self.assertNotIn(word, tivano.CSS)

    def test_every_rule_is_guarded_and_themes_are_independent(self):
        found = list(rules(tivano.CSS))
        self.assertGreater(len(found), 50)
        for media, selector, body in found:
            self.assertTrue(selector.startswith(tivano.SKIN), selector)
            for mode in ('light', 'dark'):
                if 'color-scheme:' + mode in body:
                    self.assertTrue('[data-theme="' + mode + '"]' in selector or
                                    (':not([data-theme="' + ('light' if mode == 'dark' else 'dark') + '"])' in selector and
                                     '@media (prefers-color-scheme:' + mode + ')' in media), selector)

    def test_no_motion_or_font_sizes(self):
        for word in ('animation', '@keyframes', 'transition', 'will-change',
                     'background-attachment', 'font-size'):
            self.assertNotIn(word, tivano.CSS.lower())
        self.assertNotRegex(tivano.CSS, r'(?:^|[;{])font:')
        filters = [(media, selector, value.strip()) for media, selector, body in rules(tivano.CSS)
                   for value in re.findall(r'(?<!-)backdrop-filter:([^;}!]+)', body)]
        for media, selector, value in filters:
            if value != 'none':
                self.assertTrue(selector.endswith(' body .wrap>.side'), selector)
        self.assertIn('prefers-reduced-transparency:reduce', tivano.CSS)

    def test_opaque_controls_keep_readable_background_and_opacity(self):
        found = list(rules(tivano.CSS))
        for selector in ('.bd.hot', '.aw .awbtn-controls button.rec'):
            bodies = [body for _, sel, body in found if sel.endswith(' body ' + selector)]
            self.assertIn('background:var(--card)!important', ';'.join(bodies))
        for selector in ('.aw .awbtn-controls button::before',
                         '.aw .awbtn-controls button.rec[data-hint]::after', '.ab.pri .od'):
            bodies = [body for _, sel, body in found if sel.endswith(' body ' + selector)]
            self.assertIn('opacity:1!important;color:inherit!important', ';'.join(bodies))
        self.assertNotIn('.head .pill.stop', tivano.CSS)

    def test_status_tokens_are_never_overridden(self):
        for name in ('run', 'done', 'you', 'old', 'wait'):
            self.assertNotRegex(tivano.CSS, rf'--{name}(?:-fg)?:')
            self.assertIn('var(--' + name + ')', tivano.CSS)
        for name in ('light', 'dark'):
            self.assertFalse(set(tivano.NEUTRALS[name]) & {'run', 'done', 'you', 'old', 'wait'})

    def test_background_alpha_and_off(self):
        self.assertIn('calc(.35 + 1.3 * var(--tn-bg-wash,.5))', tivano.CSS)
        self.assertIn("root.dataset.themeBg", alpha.JS)
        off = [body for _, selector, body in rules(tivano.CSS) if selector == tivano.BG_OFF]
        self.assertEqual(off, ['background:var(--bg) none!important'])
        self.assertLess(len(tivano.wallpaper('light')) + len(tivano.wallpaper('dark')), 12 * 1024)
        self.assertNotIn('<image', tivano.wallpaper('light'))

    def test_real_controls_include_filled_badges_hover_and_pseudo_text(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as error:
            self.skipTest(f'no playwright: {error}')
        from tests.test_mirror_ui_skin_contrast import contrast
        import tower_app.features.web.chat.mirror_sessions_ui as sessions
        import tower_plugins.docs.mirror_docs_ui as docs
        palettes = theme_fx.palettes_fixture()
        import tower_app.features.web.chat.mirror_ui_cc as mirror_ui_cc
        html = ('<div class="bd hot">急件</div>'
                '<div class="aw"><div class="awbtn-controls"><button class="rec" data-k="1" data-hint="推荐">推荐</button></div></div>'
                '<div class="head"><div class="acts"><button class="pill stop"><span>停止</span></button></div></div><button class="ab pri"><small class="od">说明</small></button>')
        html += '<div class="modelbar">模型 <b>Opus</b></div><div class="say"><textarea placeholder="回复这个会话"></textarea></div>'
        css = sessions.CSS + docs.CSS + mirror_ui_cc.CSS + palettes.CSS + tivano.CSS
        targets = (('.bd.hot', ''), ('.pill.stop', ''),
                   ('.rec', ''), ('.rec', '::before'), ('.rec', '::after'), ('.ab.pri .od', ''), ('.modelbar', ''), ('.modelbar b', ''), ('.say textarea', '::placeholder'))
        minimum, by_mode = 21, {'light': 21, 'dark': 21}
        with sync_playwright() as pw:
            try:
                browser = pw.chromium.launch()
            except Exception as error:
                self.skipTest(f'no chromium: {error}')
            page = browser.new_page()
            for mode in ('light', 'dark'):
                for palette in ('default', 'aura', 'breeze', 'aura-soft'):
                    page.emulate_media(color_scheme=mode)
                    page.set_content(f'<html data-skin="tivano" data-theme="{mode}" data-palette="{palette}"><style>{css}</style><body>{html}</body></html>')
                    page.evaluate("color=>{const s=document.documentElement.style;s.setProperty('background',color,'important');s.setProperty('--tn-bg-wash','0')}", tivano.WALL_COLORS[mode][-1 if mode == 'light' else 0])
                    for hovered in (False, True):
                        if hovered:
                            page.locator('.rec').hover(timeout=3000)
                        else:
                            page.mouse.move(1000, 700)
                        for selector, pseudo in targets:
                            colors = page.locator(selector).evaluate(CONTROL_COLORS, pseudo)
                            value = contrast(tuple(c / 255 for c in colors['fg']), tuple(c / 255 for c in colors['bg']))
                            minimum = min(minimum, value)
                            by_mode[mode] = min(by_mode[mode], value)
                            with self.subTest(mode=mode, palette=palette, hovered=hovered, selector=selector, pseudo=pseudo):
                                self.assertGreaterEqual(value, 4.5, colors)
            browser.close()
        print(f'Tivano real controls minimum contrast: {minimum:.6f}:1; {by_mode}', flush=True)


if __name__ == '__main__':
    unittest.main()
