"""背景透明度滑块：设置面板里有它、键名和全局变量名固定、范围边界、存储读写都有 try/catch、无背景主题置灰、各皮肤消费同一变量。"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))

from tests import _theme_fixtures as theme_fx
import tower_app.features.web.core.mirror_settings as settings  # noqa: E402
import tower_app.features.web.core.mirror_ui_bgalpha as bga  # noqa: E402
import tower_app.features.web.core.mirror_themes as themes  # noqa: E402
import tower_app.features.web.core.mirror_ui_themes as ui_themes  # noqa: E402
opus = theme_fx.opus_fixture()
starry = theme_fx.starry_fixture()


class BgAlphaTest(unittest.TestCase):
    def test_slider_in_settings_panel_after_palette(self):
        self.assertIn('id="tnBgAlpha"', settings.PANEL)
        self.assertLess(settings.PANEL.index('tnThemePanel'), settings.PANEL.index('tnBgAlpha'))
        self.assertIn('type="range"', bga.PANEL)
        self.assertIn('关闭背景', bga.PANEL)
        self.assertIn('当前主题无背景', bga.PANEL)
        self.assertIn('[data-theme-bg=""]', bga.PANEL_CSS)
        self.assertIn("root.dataset.theme==='dark'", bga.JS)
        self.assertIn(bga.PANEL_CSS, settings.CSS)

    def test_key_and_range(self):
        self.assertEqual(bga.KEY, 'tn-bg-alpha')
        self.assertIn("'tn-bg-alpha'", bga.JS)
        self.assertIn(f'min="{bga.MIN}" max="{bga.MAX}"', bga.PANEL)
        self.assertEqual((bga.MIN, bga.MAX, bga.OFF), (0, 100, 100))
        self.assertTrue(bga.MIN < bga.DEFAULT < bga.OFF)
        self.assertEqual(bga.VAR, '--tn-bg-wash')
        self.assertIn("'--tn-bg-wash',Math.min(1,s/90)", bga.JS)  # 0–1；滑块 45 → 0.5 原样
        self.assertEqual(bga.DEFAULT / 90, 0.5)
        self.assertIn('.35 + 1.3', bga.FACTOR)  # 最透明档各层乘 .35，对比度在此档实测

    def test_storage_access_guarded(self):
        js = bga.JS
        for call in ('localStorage.getItem', 'localStorage.setItem'):
            for m in re.finditer(re.escape(call), js):
                self.assertIn('try{', js[max(0, m.start() - 12):m.start()], call)

    def test_head_applies_before_paint_and_no_motion(self):
        page = settings.inject('<html><head><style>a{font-size:12px}</style></head><body></body></html>')
        self.assertLess(page.index('mirror-bg-alpha'), page.index('</head>'))
        for word in ('animation', 'transition', 'filter:'):
            self.assertNotIn(word, bga.JS + bga.PANEL_CSS)
        self.assertIn("attributeFilter:['data-theme','data-theme-bg']", bga.JS)

    def test_skin_layers_follow_wash_and_off_drops_sky(self):
        self.assertGreaterEqual(opus.CSS.count('var(--o-wash,1)'), 8)
        off = [r for r in opus.CSS.split('\n') if r.startswith(opus.BG_OFF + '{')]
        self.assertEqual(len(off), 1)
        self.assertIn('none!important', off[0])
        self.assertNotIn('svg', off[0])
        for css in (opus.CSS, starry.CSS):
            self.assertIn('calc(.35 + 1.3 * var(--tn-bg-wash,.5))', css)
            self.assertIn('[data-bg-off]', css)

class FormalSkinsTest(unittest.TestCase):
    def test_theme_dropdown_order_and_shared_head(self):
        self.assertLess(settings.PANEL.index('stg-appearance'), settings.PANEL.index('tnThemePanel'))
        good, _ = themes.scan()
        ids = [t['id'] for t in good]
        for tid in ('opus', 'starry', 'tivano', 'breeze', 'aura', 'aura-soft'):
            self.assertIn(tid, ids)
        page = settings.inject('<html><head><style>body{color:red}</style></head></html>')
        for name in ('mirror-themes', 'mirror-bg-alpha'):
            self.assertLess(page.index(name), page.index('<style>'))
        for css in (opus.CSS, starry.CSS):
            self.assertNotIn('--tv-', css)
            self.assertNotIn('tv-wallpaper', css)

    def test_theme_storage_navigation_and_slider_runtime(self):
        import json
        import shutil
        import subprocess
        if not shutil.which('node'):
            self.skipTest('node unavailable')
        fixture = r'''
const assert=require('node:assert/strict'),vm=require('node:vm');
let themeChanged;
const docEvents={},winEvents={},store={'tn-theme':'opus'},root={dataset:{theme:'dark',themeBg:'both'},style:{setProperty(k,v){this[k]=v}}};
let slider={value:'',disabled:false};
const ctx={location:{search:''},URLSearchParams,Promise,MutationObserver:class {constructor(f){themeChanged=f}observe(){}},
 document:{documentElement:root,cookie:'',head:{appendChild(el){el.onload&&el.onload()}},createElement(){return{dataset:{},remove(){},getAttribute(){return null}}},getElementById(){return null},querySelectorAll(s){return s==='[data-bg-alpha]'?[slider]:[]},addEventListener(k,f){(docEvents[k]??=[]).push(f)}},
 localStorage:{getItem(k){return store[k]??null},setItem(k,v){store[k]=String(v)},removeItem(k){delete store[k]}}};
ctx.window=ctx;ctx.addEventListener=(k,f)=>(winEvents[k]??=[]).push(f);
vm.runInNewContext(THEME,ctx);vm.runInNewContext(BGA,ctx);
ctx.tnThemes.setBgMap({opus:'both',starry:'dark',tivano:'both'});
const fire=(name,event)=>(docEvents[name]||[]).forEach(f=>f(event));
fire('DOMContentLoaded',{});
assert.equal(slider.disabled,false);
ctx.tnThemes.set('default',{bg:''});assert.equal(slider.disabled,true);
ctx.tnThemes.set('starry',{bg:'dark'});assert.equal(slider.disabled,false);
root.dataset.theme='light';themeChanged();assert.equal(slider.disabled,true);
for(const v of [0,45,100]){
 fire('input',{target:{value:v,matches(){return true}}});
 assert.equal(store['tn-bg-alpha'],String(v));
}
assert.equal(root.dataset.bgOff,'1');
'''
        r = subprocess.run(['node', '-e', f'const THEME={json.dumps(ui_themes.HEAD_JS)},BGA={json.dumps(bga.JS)};{fixture}'],
                           capture_output=True, text=True, timeout=10)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == '__main__':
    unittest.main()
