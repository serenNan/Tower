"""光标快捷键回归：页面接入、选区锚点、事件保护和输入框滚动。"""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
import tower_app.features.web.chat.mirror_sessions_ui as ui
from tower_app.features.web.chat.mirror_ui_input import INP_JS

CARET_JS = getattr(ui, "CARET_JS", "")
NODE = shutil.which("node")
SETUP = r'''
var mounts=[],handler=()=>{},markerY=0,removed=0,created=0;
var t={value:"abc\ndef\nghi",selectionStart:5,selectionEnd:5,selectionDirection:"none",
 disabled:false,readOnly:false,scrollTop:0,scrollLeft:0,clientHeight:40,clientWidth:200,
 addEventListener:(name,fn)=>{if(name==="keydown")handler=fn},
 setSelectionRange:function(s,e,d){this.selectionStart=s;this.selectionEnd=e;this.selectionDirection=d}};
var document={body:{appendChild:()=>{}},createElement:()=>{created++;return {
 style:{},appendChild:()=>{},remove:()=>removed++,offsetTop:markerY,offsetHeight:20}}};
function getComputedStyle(){return {fontSize:"16px",lineHeight:"20px",paddingTop:"0px",
 paddingBottom:"0px",paddingLeft:"0px",paddingRight:"0px"}}
function press(key,extra={}){var e=Object.assign({key,defaultPrevented:false,
 preventDefault(){this.defaultPrevented=true}},extra);handler(e);
 return [t.selectionStart,t.selectionEnd,t.selectionDirection,e.defaultPrevented,t.scrollTop]}
'''


class CaretWiringTest(unittest.TestCase):
    def test_wired_once_after_input_layer(self):
        self.assertTrue(CARET_JS, "会话页缺少光标快捷键脚本")
        self.assertEqual(ui.JS.count(CARET_JS), 1)
        self.assertGreater(ui.JS.index(CARET_JS), ui.JS.index(INP_JS))

    def test_key_and_guard_branches_present(self):
        for text in ('"PageUp"', '"PageDown"', '"Home"', '"End"',
                     "e.shiftKey", "e.metaKey", "e.ctrlKey", "e.altKey",
                     "e.isComposing", "e.keyCode===229", "e.defaultPrevented",
                     "selectionDirection", "preventDefault()", "scrollTop"):
            with self.subTest(text=text):
                self.assertIn(text, CARET_JS)


@unittest.skipUnless(NODE, "需要 node 模拟键盘事件")
class CaretBehaviorTest(unittest.TestCase):
    def run_js(self, actions):
        source = SETUP + CARET_JS + "\nmounts.forEach(fn=>fn());\n" + actions
        result = subprocess.run([NODE, "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_page_keys_go_to_whole_text_boundaries(self):
        self.assertEqual(self.run_js('console.log(JSON.stringify([press("PageDown"),press("PageUp")]));'),
                         [[11, 11, "none", True, 0], [0, 0, "none", True, 0]])

    def test_home_end_use_logical_line(self):
        self.assertEqual(self.run_js('console.log(JSON.stringify([press("Home"),press("End")]));'),
                         [[4, 4, "none", True, 0], [7, 7, "none", True, 0]])

    def test_shift_preserves_anchor_while_crossing(self):
        self.assertEqual(self.run_js('''
console.log(JSON.stringify([press("PageUp",{shiftKey:true}),press("PageDown",{shiftKey:true}),
 press("PageUp",{shiftKey:true}),press("End",{shiftKey:true}),press("Home",{shiftKey:true})]));
'''), [[0, 5, "backward", True, 0], [5, 11, "forward", True, 0],
       [0, 5, "backward", True, 0], [3, 5, "backward", True, 0], [0, 5, "backward", True, 0]])

    def test_shift_retains_anchor_after_selection_collapses(self):
        self.assertEqual(self.run_js('''
t.selectionStart=4;t.selectionEnd=6;t.selectionDirection="forward";
console.log(JSON.stringify([press("Home",{shiftKey:true}),press("PageDown",{shiftKey:true}),
 press("PageUp",{shiftKey:true})]));
'''), [[4, 4, "forward", True, 0], [4, 11, "forward", True, 0], [0, 4, "backward", True, 0]])

    def test_existing_backward_selection_uses_active_start(self):
        self.assertEqual(self.run_js('''
t.selectionStart=2;t.selectionEnd=6;t.selectionDirection="backward";
console.log(JSON.stringify([press("End",{shiftKey:true}),press("Home")]));
'''), [[3, 6, "backward", True, 0], [0, 0, "none", True, 0]])

    def test_pure_range_handles_empty_lines_edges_and_unicode(self):
        cases = [
            ["", 0, 0, "none", "End", False, [0, 0, "none"]],
            ["\nabc\n", 0, 0, "none", "Home", False, [0, 0, "none"]],
            ["\nabc\n", 0, 0, "none", "End", False, [0, 0, "none"]],
            ["\nabc\n", 5, 5, "none", "Home", False, [5, 5, "none"]],
            ["ab\n\ncd", 3, 3, "none", "End", False, [3, 3, "none"]],
            ["abc\ndef", 3, 3, "none", "Home", False, [0, 0, "none"]],
            ["abc\ndef", 4, 4, "none", "End", False, [7, 7, "none"]],
            ["中文😀\n尾", 2, 2, "none", "PageDown", True, [2, 6, "forward"]],
            ["abcdef", 2, 4, "forward", "Home", True, [0, 2, "backward"]],
            ["abcdef", 2, 4, "backward", "End", True, [4, 6, "forward"]],
            ["abcdef", 2, 4, "backward", "PageUp", False, [0, 0, "none"]],
            ["abc", 0, 2, "backward", "PageDown", True, [2, 3, "forward"]],
        ]
        args = json.dumps([case[:-1] for case in cases], ensure_ascii=False)
        got = self.run_js('console.log(JSON.stringify(' + args +
                          '.map(a=>typeof caRange==="function"?caRange(...a):null)));')
        for case, result in zip(cases, got):
            with self.subTest(case=case[:-1]):
                self.assertEqual(result, case[-1])

    def test_combinations_ime_consumed_and_other_keys_are_untouched(self):
        guards = [{"metaKey": True}, {"ctrlKey": True}, {"altKey": True},
                  {"isComposing": True}, {"keyCode": 229}, {"defaultPrevented": True}]
        data = self.run_js('console.log(JSON.stringify(' + json.dumps(guards) + '''
.map(g=>press("PageDown",g)).concat(["ArrowUp","ArrowDown","Escape","Tab","Enter"].map(k=>press(k)))));
''')
        for index, result in enumerate(data):
            self.assertEqual(result, [5, 5, "none", index == 5, 0])

    def test_disabled_and_readonly_inputs_are_untouched(self):
        self.assertEqual(self.run_js('''
t.readOnly=true;var a=press("End");t.readOnly=false;t.disabled=true;
console.log(JSON.stringify([a,press("PageDown"),created]));
'''), [[5, 5, "none", False, 0], [5, 5, "none", False, 0], 0])

    def test_scrolls_active_end_into_view_and_removes_measurement(self):
        self.assertEqual(self.run_js('''
markerY=100;var a=press("PageDown",{shiftKey:true});markerY=0;
console.log(JSON.stringify([a,press("PageUp",{shiftKey:true}),removed]));
'''), [[5, 11, "forward", True, 80], [0, 5, "backward", True, 0], 2])

    def test_repeated_mount_binds_current_session_input(self):
        self.assertEqual(self.run_js('''
t=Object.assign({},t,{value:"new",selectionStart:1,selectionEnd:1});
mounts.forEach(fn=>fn());console.log(JSON.stringify(press("PageDown")));
'''), [3, 3, "none", True, 0])


if __name__ == "__main__":
    unittest.main()
