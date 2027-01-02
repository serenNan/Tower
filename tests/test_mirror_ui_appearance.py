"""正式外观设置：共用 head、三档入口和各页路由回归。"""
import sys
import shutil
import subprocess
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.core.mirror_settings as settings


class AppearanceTest(unittest.TestCase):
    def test_shared_head_runs_before_styles(self):
        out = settings.inject('<html><head><style>body{color:red}</style></head></html>')
        self.assertLess(out.index('id="mirror-appearance"'), out.index('<style>'))

    def test_settings_offer_three_modes(self):
        self.assertIn('外观', settings.PANEL)
        for value, label in (('system', '跟随系统'), ('light', '浅色'), ('dark', '深色')):
            self.assertIn(f'data-appearance="{value}"', settings.PANEL)
            self.assertIn(label, settings.PANEL)

    def test_storage_and_dynamic_style_contract(self):
        import tower_app.features.web.core.mirror_ui_appearance as ui
        self.assertIn('try{', ui.JS)
        self.assertIn('catch(e)', ui.JS)
        self.assertIn('localStorage.getItem', ui.JS)
        self.assertIn('localStorage.setItem', ui.JS)
        for item in ('MutationObserver', 'document.styleSheets', 'prefers-color-scheme',
                     'colorScheme', 'WeakMap', 'cssRules'):
            self.assertIn(item, ui.JS)

    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_observer_only_watches_direct_style_insertions(self):
        import tower_app.features.web.core.mirror_ui_appearance as ui
        fixture = r'''
const assert=require('node:assert/strict');global.window=global;
const events={},observed=[];let callback,passes=0;
global.localStorage={getItem(){return 'dark'},setItem(){}};
global.addEventListener=()=>{};
global.matchMedia=()=>({matches:false,addEventListener(){}});
global.MutationObserver=class{constructor(fn){callback=fn}observe(node,options){observed.push([node,options])}};
global.document={head:{},body:null,documentElement:{style:{},dataset:{}},
 get styleSheets(){passes++;return []},querySelectorAll(){return []},
 addEventListener(name,fn){events[name]=fn}};
'''
        checks = r'''
assert.equal(observed.length,1);assert.equal(observed[0][0],document.head);
assert.deepEqual(observed[0][1],{childList:true});
document.body={};events.DOMContentLoaded();
assert.equal(observed.length,2);assert.equal(observed[1][0],document.body);
assert.deepEqual(observed[1][1],{childList:true});
const style={nodeType:1,matches(){return true}};
const div={nodeType:1,matches(){return false},querySelector(){throw Error('must not scan descendants')}};
let before=passes;callback([{addedNodes:[div]}]);assert.equal(passes,before);
callback([{addedNodes:[style]}]);assert.equal(passes,before+1);
'''
        result = subprocess.run(['node', '-e', fixture + ui.JS + ';' + checks],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_stylesheet_media_and_nested_rules_restore_original_conditions(self):
        import tower_app.features.web.core.mirror_ui_appearance as ui
        fixture = r'''
const assert=require('node:assert/strict');
global.window=global;
global.localStorage={getItem(){return 'system'},setItem(){}};
global.addEventListener=()=>{};
global.matchMedia=()=>({matches:false,addEventListener(){}});
global.MutationObserver=class{observe(){}};
const dark='(prefers-color-scheme: dark)',light='(prefers-color-scheme: light)';
const nested={type:4,media:{mediaText:light},cssRules:[]};
const linked={media:{mediaText:dark},cssRules:[nested]};
const styled={media:{mediaText:light},cssRules:[]};
const inaccessible={media:{mediaText:''},get cssRules(){throw Error('cross origin')}};
global.document={documentElement:{style:{},dataset:{}},styleSheets:[inaccessible,linked,styled],
 querySelectorAll(){return []},addEventListener(){}};
'''
        checks = r'''
tnAppearance.set('dark');
assert.equal(linked.media.mediaText,'all');
assert.equal(styled.media.mediaText,'not all');
assert.equal(nested.media.mediaText,'not all');
tnAppearance.set('light');
assert.equal(linked.media.mediaText,'not all');
assert.equal(styled.media.mediaText,'all');
tnAppearance.set('system');
assert.equal(linked.media.mediaText,dark);
assert.equal(styled.media.mediaText,light);
assert.equal(nested.media.mediaText,light);
assert.equal(document.documentElement.style.colorScheme,'light dark');
'''
        result = subprocess.run(['node', '-e', fixture + ui.JS + ';' + checks],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_effective_theme_tracks_system_without_changing_stored_preference(self):
        import tower_app.features.web.core.mirror_ui_appearance as ui
        fixture = r'''
const assert=require('node:assert/strict');
global.window=global;
let stored='system',changes=0,onChange;
global.localStorage={getItem(){return stored},setItem(key,value){assert.equal(key,'tn-appearance');stored=value;changes++}};
global.addEventListener=()=>{};
global.MutationObserver=class{observe(){}};
const system={matches:true,addEventListener(event,fn){assert.equal(event,'change');onChange=fn}};
global.matchMedia=query=>{assert.equal(query,'(prefers-color-scheme: dark)');return system};
global.document={documentElement:{style:{},dataset:{}},styleSheets:[],
 querySelectorAll(){return []},addEventListener(){}};
'''
        checks = r'''
assert.equal(document.documentElement.dataset.theme,'dark');
system.matches=false;onChange();
assert.equal(document.documentElement.dataset.theme,'light');
assert.equal(stored,'system');assert.equal(changes,0);
tnAppearance.set('dark');
assert.equal(document.documentElement.dataset.theme,'dark');
onChange();assert.equal(document.documentElement.dataset.theme,'dark');
tnAppearance.set('light');system.matches=true;onChange();
assert.equal(document.documentElement.dataset.theme,'light');
tnAppearance.set('system');
assert.equal(document.documentElement.dataset.theme,'dark');
assert.equal(stored,'system');
'''
        result = subprocess.run(['node', '-e', fixture + ui.JS + ';' + checks],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
