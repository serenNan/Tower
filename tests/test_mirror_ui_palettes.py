"""正式配色的 token、存储与全站设置入口回归。"""
import colorsys
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tests import _theme_fixtures as theme_fx
import tower_app.features.web.core.mirror_settings as settings
import tower_app.features.web.core.mirror_ui_themes as ui_themes
palettes = theme_fx.palettes_fixture()


def contrast(a, b):
    def lum(color):
        color = color.lstrip('#')
        if len(color) == 3:
            color = ''.join(c * 2 for c in color)
        rgb = [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        return sum((v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4) * w
                   for v, w in zip(rgb, (.2126, .7152, .0722)))
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + .05) / (lo + .05)


class PaletteTest(unittest.TestCase):
    def test_all_palettes_have_light_and_dark_without_default_rules(self):
        self.assertEqual(set(palettes.PALETTES), {'breeze', 'aura', 'aura-soft'})
        for modes in palettes.PALETTES.values():
            self.assertEqual(set(modes), {'light', 'dark'})
        self.assertNotIn('data-palette="default"', palettes.CSS)
        for name, modes in palettes.PALETTES.items():
            for mode, tokens in modes.items():
                self.assertIn(f'html[data-palette="{name}"][data-theme="{mode}"] body', palettes.CSS)
                for key in ('sans', 'mono', 'serif', 'r', 'r-sm', 'r-lg', 'sh'):
                    self.assertNotIn(key, tokens)

    def test_new_dark_statuses_and_text_are_readable(self):
        for name in ('aura', 'aura-soft'):
            tokens = palettes.PALETTES[name]['dark']
            for bg in ('bg', 'card', 'side', 'sunk', 'waitbg'):
                for fg in ('fg', 'mute', 'run', 'done', 'old', 'wait', 'you', 'oth', 'idle'):
                    with self.subTest(palette=name, bg=bg, fg=fg):
                        self.assertGreaterEqual(contrast(tokens[fg], tokens[bg]), 4.5)
                for fg in ('run', 'done', 'old', 'wait', 'you', 'oth', 'idle'):
                    self.assertGreaterEqual(contrast(tokens[fg], tokens[bg]), 3)
            self.assertGreaterEqual(contrast(tokens['faint'], tokens['bg']), 4.5)
            self.assertNotEqual(tokens['acc'], tokens['run'])
            self.assertNotEqual(tokens['acc'], tokens['done'])

    def test_waiting_on_user_is_a_lighter_purple_readable_everywhere(self):
        """「等你操作」：跟着主题的紫，但和总目标那行的强调色、进行中、等别人都要一眼分得开。"""
        def lab(color):
            r, g, b = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
                       for v in (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
            l, m, s = ((.4122 * r + .5363 * g + .0515 * b) ** (1 / 3), (.2119 * r + .6807 * g + .1074 * b) ** (1 / 3),
                       (.0883 * r + .2817 * g + .6300 * b) ** (1 / 3))
            return .2105 * l + .7936 * m - .0041 * s, 1.978 * l - 2.4286 * m + .4506 * s, .0259 * l + .7828 * m - .8087 * s

        for name, modes in palettes.PALETTES.items():
            for mode, tokens in modes.items():
                self.assertGreaterEqual(contrast(tokens['ask'], tokens['card']), 4.5)
                for other, least in (('acc', 8), ('wait', 15), ('oth', 14), ('run', 20)):
                    with self.subTest(palette=name, mode=mode, other=other):
                        gap = sum((x - y) ** 2 for x, y in zip(lab(tokens['ask']), lab(tokens[other]))) ** .5 * 100
                        self.assertGreaterEqual(gap, least)

    def test_status_background_foregrounds_are_readable(self):
        for name in ('aura', 'aura-soft'):
            for mode, tokens in palettes.PALETTES[name].items():
                for status in ('you', 'run', 'old', 'done', 'acc'):
                    with self.subTest(palette=name, mode=mode, status=status):
                        self.assertGreaterEqual(contrast(tokens[status], tokens[status + '-fg']), 4.5)
        for tokens in palettes.PALETTES['breeze'].values():
            for status in ('you', 'run', 'old', 'done'):
                self.assertEqual(tokens[status + '-fg'], '#fff')

    def test_running_is_yellow_green_distinct_from_done_and_idle(self):
        def hsl(color):
            rgb = tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
            return colorsys.rgb_to_hls(*rgb)

        for name, color in (('aura', '#9dff65'), ('aura-soft', '#b9e39a')):
            tokens = palettes.PALETTES[name]['dark']
            self.assertEqual(tokens['run'], color)
            hue, _, _ = hsl(tokens['run'])
            self.assertTrue(60 <= hue * 360 <= 120)
            for key in ('done', 'oth'):
                self.assertEqual(tokens[key], '#82e2ff')
                distance = abs(hue - hsl(tokens[key])[0]) * 360
                self.assertGreaterEqual(min(distance, 360 - distance), 60)
            _, _, idle_saturation = hsl(tokens['idle'])
            self.assertLess(idle_saturation, .03)
            self.assertGreaterEqual(contrast(tokens['run'], tokens['idle']), 1.2)
        self.assertLess(hsl(palettes.PALETTES['aura-soft']['dark']['run'])[2],
                        hsl(palettes.PALETTES['aura']['dark']['run'])[2])

    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_first_visit_defaults_to_aura_and_preserves_every_saved_choice(self):
        fixture = r'''
const assert=require('node:assert/strict'), vm=require('node:vm');
for(const saved of [null,'default','breeze','aura','aura-soft']) {
 const dataset={}, headChildren=[];
 const context={location:{search:''},URLSearchParams,Promise,document:{documentElement:{dataset},cookie:'',head:{appendChild(el){headChildren.push(el)}},createElement(){return{dataset:{},remove(){}}},getElementById(){return null},querySelectorAll(){return []},addEventListener(){}},
  localStorage:{getItem(k){return k==='tn-palette'?saved:null},setItem(){},removeItem(){}}};
 context.window=context;context.addEventListener=()=>{};
 vm.runInNewContext(SCRIPT,context);
 assert.equal(dataset.palette,saved===null?'aura':saved);
}
'''
        result = subprocess.run(['node', '-e', 'const SCRIPT=' + json.dumps(ui_themes.HEAD_JS) + ';' + fixture],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_nearest_aura_gray_and_light_purple(self):
        tokens = palettes.PALETTES['aura']['dark']
        gray = int(tokens['faint'][1:3], 16)
        self.assertGreaterEqual(contrast(tokens['faint'], tokens['bg']), 4.5)
        self.assertLess(contrast('#' + f'{gray - 1:02x}' * 3, tokens['bg']), 4.5)
        self.assertGreaterEqual(contrast(palettes.PALETTES['aura']['light']['acc'], '#fff'), 4.5)

    def test_breeze_preserves_tower_status_and_aura_light_baseline(self):
        for mode in ('light', 'dark'):
            for key in ('run', 'done', 'old', 'wait', 'you', 'oth', 'idle', 'waitbg'):
                self.assertEqual(palettes.PALETTES['breeze'][mode][key], palettes._BASE[mode][key])
        for key, value in palettes._BASE['light'].items():
            if key not in ('acc', 'acc-fg', 'acc-soft', 'you-fg', 'run-fg'):
                self.assertEqual(palettes.PALETTES['aura']['light'][key], value)

    def test_shared_head_and_dropdown_contract(self):
        page = settings.inject('<html><head><style>:root{--bg:red}</style></head></html>')
        self.assertLess(page.index('id="mirror-themes"'), page.index('<style>'))
        self.assertIn('id="tnThemeGrid"', settings.PANEL)
        for item in ('try{', 'catch(e)', 'localStorage.getItem', 'localStorage.setItem', 'tn-palette'):
            self.assertIn(item, ui_themes.HEAD_JS)
        for item in ('MutationObserver', 'requestAnimationFrame', 'setInterval', 'filter:', 'animation:'):
            self.assertNotIn(item, ui_themes.HEAD_JS + palettes.CSS)

    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_storage_failure_invalid_values_and_theme_orthogonality(self):
        fixture = r'''
const assert=require('node:assert/strict');global.window=global;
let events={},store={};
global.location={search:''};
global.document={documentElement:{dataset:{theme:'dark'}},cookie:'',head:{appendChild(el){el.onload&&el.onload()}},
 createElement(){return{dataset:{},remove(){},getAttribute(){return null}}},getElementById(){return null},
 querySelectorAll(){return []},addEventListener(k,v){events[k]=v}};
global.addEventListener=(k,v)=>events[k]=v;
global.localStorage={getItem(){throw Error('blocked')},setItem(){throw Error('blocked')},removeItem(){}};
'''
        checks = r'''
assert.equal(document.documentElement.dataset.palette,'aura');
tnThemes.set('breeze');
assert.equal(document.documentElement.dataset.theme,'dark');
assert.equal(document.documentElement.dataset.palette,'breeze');
'''
        result = subprocess.run(['node', '-e', fixture + ui_themes.HEAD_JS + ';' + checks],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
