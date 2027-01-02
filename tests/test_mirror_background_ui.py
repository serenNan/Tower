"""长命令小条：首屏转义、feed 移除和键盘动作；会话 IO 全 mock。"""
import importlib
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/central-hub/scripts"))
from tests.test_mirror_git_ui import GitPageTest, Tags

STATE = {"elapsed": "1m 53s", "command": 'python3 -c "<img src=x onerror=alert(1)>" && echo __TOK__'}


class BackgroundPageContract(GitPageTest):
    def setUp(self):
        super().setUp()
        self.bg = importlib.import_module("tower_app.features.web.chat.mirror_background")
        self.enterContext(mock.patch.object(self.bg, "state", return_value=STATE))

    def test_initial_strip_escaped_above_git_and_not_in_chat(self):
        source = self.ms._chat(self.ms.sessions()[0][1][0], "csrf")
        tags = Tags(source).tags
        self.assertEqual(tags["bgrun-text"]["title"], STATE["command"])
        self.assertIn(">命令运行中 1m 53s：", source)
        self.assertNotIn("⏳", source)  # 用线条图标，不用表情符号
        self.assertIn("转后台（⌃B）", source)
        self.assertNotIn('<img src=x', source)
        self.assertIn("&lt;img src=x", source)
        self.assertIn("echo __TOK__", source)
        self.assertLess(source.index('id="bgrun"'), source.index('id="gitbar"'))
        self.assertLess(source.index('id="latest"'), source.index('id="bgrun"'))

    def test_feed_carries_state_then_clears(self):
        self.assertEqual(self.ms.feed("w:p1")["bgrun"], STATE)
        self.bg.state.return_value = None
        self.assertIsNone(self.ms.feed("w:p1")["bgrun"])
        source = self.ms._chat(self.ms.sessions()[0][1][0], "csrf")
        self.assertIn("hidden", Tags(source).tags["bgrun"])

    def test_readonly_has_no_action_strip(self):
        self.assertNotIn('id="bgrun"', self.ms._chat(self.ms.sessions()[0][1][0]))


class BackgroundDynamicContract(unittest.TestCase):
    def run_js(self, source):
        result = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_updates_keyboard_button_and_session_switch(self):
        mod = importlib.import_module("tower_app.features.web.chat.mirror_ui_background")
        ui = importlib.import_module("tower_app.features.web.chat.mirror_sessions_ui")
        self.assertIn(mod.JS, ui.JS)
        source = """
var hooks=[],mounts=[],P="w1:p1",f={dataset:{tok:"csrf"}},note={textContent:""},calls=[],polls=0,handler;
var strip={hidden:true},text={textContent:"",title:""},button={disabled:false,addEventListener:(k,f)=>button.click=f};
var document={addEventListener:(k,f,capture)=>{handler=f;if(!capture)throw Error("must capture")}};
function $(id){return {bgrun:strip,"bgrun-text":text,"bgrun-btn":button,say:f}[id]||null}
function poll(){polls++}
function fetch(url,opts){calls.push({url,opts});return Promise.resolve({ok:true,text:()=>Promise.resolve("已转后台")})}
"""
        source += mod.JS
        source += "\nmounts.forEach(f=>f());hooks.forEach(f=>f({bgrun:" + json.dumps(STATE) + "}));"
        source += """
var shown={hidden:strip.hidden,text:text.textContent,title:text.title};
function key(extra){var e=Object.assign({key:"b",ctrlKey:true,preventDefault:()=>{},stopImmediatePropagation:()=>{}},extra);handler(e)}
key({metaKey:true});key({altKey:true});key({shiftKey:true});key({isComposing:true});key({keyCode:229});
key({repeat:true});key();key();
setImmediate(()=>{var afterKey=calls.length;button.click();setImmediate(()=>{
hooks.forEach(f=>f({bgrun:null}));key();var cleared={hidden:strip.hidden,text:text.textContent};
strip=null;text=null;button=null;f=null;mounts.forEach(f=>f());key();
console.log(JSON.stringify({shown,cleared,afterKey,calls,polls,note:note.textContent}));})});
"""
        result = self.run_js(source)
        self.assertFalse(result["shown"]["hidden"])
        self.assertIn(STATE["command"], result["shown"]["text"])
        self.assertEqual(result["shown"]["title"], STATE["command"])
        self.assertEqual(result["afterKey"], 1)
        self.assertEqual(len(result["calls"]), 2)
        for call in result["calls"]:
            self.assertEqual(call["url"], "/s/w1%3Ap1/background")
            self.assertEqual(call["opts"]["method"], "POST")
            self.assertEqual(call["opts"]["headers"]["X-Board-Token"], "csrf")
        self.assertEqual(result["cleared"], {"hidden": True, "text": ""})
        self.assertEqual(result["polls"], 2)


if __name__ == "__main__":
    unittest.main()
