import subprocess
import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/central-hub/scripts'))
from tower_app.features.web.core import mirror_settings


class KeyboardSettings(unittest.TestCase):
    def test_modified_escape_does_not_close_diff(self):
        from tower_plugins.git_changes.mirror_ui_git_work import WORK_JS
        listener = WORK_JS[WORK_JS.rindex('document.addEventListener("keydown"'):]
        subprocess.run(['node', '-e', '''
const window={},TG={work:true},view=()=>"diff";let count=0;
function tgBack(){count++}
const document={addEventListener(name,handler){for(const modifier of ['ctrlKey','altKey','metaKey','none'])
 handler({key:'Escape',[modifier]:true,preventDefault(){}})}};
''' + listener + "require('node:assert/strict').equal(count,1)"], check=True)

    def test_search_and_editor(self):
        self.assertIn('id="stgSearch"', mirror_settings.PANEL)
        self.assertIn(('keys', '快捷键'), mirror_settings.CATS)

    def test_binding_policy(self):
        from tower_app.features.web.chat import keyboard_bindings
        subprocess.run(['node', '-e', '''
const assert=require('node:assert/strict'),window={},store={},self={},top=self;
store['tn-shortcuts-v1']=JSON.stringify({hubUp:'M+ArrowLeft',terminal:'M+ArrowDown',fold:'AM+g'});
const localStorage={getItem:key=>store[key],setItem:(key,value)=>store[key]=value};
function addEventListener(){}
''' + keyboard_bindings.RUNTIME + '''
const keys=window.towerKeys;
assert.equal(keys.changed('hubUp'),false);
assert.equal(keys.label('terminal'),'⌘↓');
assert.equal(keys.label('fold'),'⌥⌘G');
assert.equal(keys.label('sessRight'),'未绑定');
keys.save(null,null);
for(const [id,label] of Object.entries({hubUp:'⌘←',hubDown:'⌘→',sessLeft:'⌘↑',sessRight:'⌘↓'})){
 assert.equal(keys.label(id),label);keys.save(id,'');keys.save(id,null);assert.equal(keys.label(id),label);
}
assert.equal(keys.combo({metaKey:true,code:'KeyZ',key:'y'}),'M+y');
assert.equal(keys.combo({metaKey:true,shiftKey:true,code:'KeyY',key:'Z'}),'MS+z');
assert.equal(keys.combo({metaKey:true,code:'Slash',key:'-'}),'M+-');
assert.equal(keys.action({shiftKey:true,code:'Minus',key:'?'}),'help');
assert.equal(keys.action({metaKey:true,key:'p'}),'palette');
assert.equal(keys.action({ctrlKey:true,key:'p'}),'palette');
assert.match(keys.save('palette','M+k'),/会话/);
assert.match(keys.save('palette','M+q'),/保留/);
assert.equal(keys.save('palette','AM+p'),'');
assert.equal(keys.action({metaKey:true,key:'p'}),undefined);
assert.equal(keys.action({metaKey:true,altKey:true,code:'KeyP',key:'π'}),'palette');
assert.equal(keys.save('palette',''),'');
assert.equal(keys.action({ctrlKey:true,key:'p'}),undefined);
keys.save('palette',null);
assert.equal(keys.action({metaKey:true,key:'p'}),'palette');
assert.match(keys.save('tab1','M+f'),/网页查找/);
assert.equal(keys.save('tab1','M+j'),'');
assert.match(keys.save('tab2','M+j'),/标签/);
assert.ok(keys.rows.length>45);
'''], check=True)

    def test_save_preserves_unknown_keys_from_disabled_plugin(self):
        """番茄钟关着时改别的快捷键，已存的番茄钟自定义键原样保留不丢失。"""
        from unittest import mock
        from tower_app.features.web.chat import keyboard_bindings
        from tower_app.features.web.core import mirror_plugins as plugins
        with mock.patch.object(plugins, 'ask_all', return_value=[]), mock.patch.object(plugins, 'active_key', return_value=()):
            runtime = keyboard_bindings.runtime()
        subprocess.run(['node', '-e', '''
const assert=require('node:assert/strict'),window={},store={},self={},top=self;
store['tn-shortcuts-v1']=JSON.stringify({pomoOn:'AM+o',start:'AM+s',fold:'AM+g'});
const localStorage={getItem:key=>store[key],setItem:(key,value)=>store[key]=value};
function addEventListener(){}
''' + runtime + '''
const keys=window.towerKeys;
assert.equal(keys.rows.some(r=>r.id==='pomoOn'),false);
assert.equal(keys.save('terminal','AM+t'),'');
const saved=JSON.parse(store['tn-shortcuts-v1']);
assert.equal(saved.pomoOn,'AM+o');
assert.equal(saved.start,'AM+s');
assert.equal(saved.fold,'AM+g');
assert.equal(saved.terminal,'AM+t');
keys.save(null,null);
const afterReset=JSON.parse(store['tn-shortcuts-v1']);
assert.equal(afterReset.pomoOn,'AM+o');
assert.equal(afterReset.start,'AM+s');
assert.equal(afterReset.terminal,undefined);
'''], check=True)

    def test_reopen_plugin_conflict_only_yields_conflicting_key(self):
        """关番茄钟后把它占着的 AM+o 绑给别的动作，重开后只让冲突的那一个让位，其余自定义键保留。"""
        from unittest import mock
        from tower_app.features.web.chat import keyboard_bindings
        from tower_app.features.web.core import mirror_plugins as plugins
        with mock.patch.object(plugins, 'ask_all', return_value=[]), mock.patch.object(plugins, 'active_key', return_value=()):
            rt_off = keyboard_bindings.runtime()
        rt_on = keyboard_bindings.runtime()
        subprocess.run(['node', '-e', '''
const assert=require('node:assert/strict'),store={};
store['tn-shortcuts-v1']=JSON.stringify({pomoOn:'AM+o',fold:'AM+g'});
function run(code){
 const window={},self={},top=self;
 const localStorage={getItem:k=>store[k],setItem:(k,v)=>store[k]=v};
 function addEventListener(){}
 eval(code);
 return window.towerKeys;
}
const offKeys=run(''' + repr(rt_off) + ''');
assert.equal(offKeys.save('terminal','AM+o'),'');
const onKeys=run(''' + repr(rt_on) + ''');
assert.equal(onKeys.label('terminal'),'⌥⌘O');
assert.equal(onKeys.label('fold'),'⌥⌘G');
assert.equal(onKeys.label('pomoOn'),'未绑定');
assert.equal(onKeys.save('focus','AM+f'),'');
const saved=JSON.parse(store['tn-shortcuts-v1']);
assert.equal(saved.terminal,'AM+o');
assert.equal(saved.fold,'AM+g');
assert.equal(saved.focus,'AM+f');
'''], check=True)
