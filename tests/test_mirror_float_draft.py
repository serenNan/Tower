"""主窗口和会话浮窗共用没发出去的草稿：两页用同一个频道，各自的输入框跟着变。"""
import json
import shutil
import subprocess
import unittest

from tower_app.features.web.chat.mirror_float_draft import JS

PAGE = r"""
function page(pane,agent){
 const on={},kept={},hooks={},t={value:'',isConnected:true},f={},doc={focus:false,activeElement:null,hasFocus(){return doc.focus},addEventListener(n,g){on[n]=g}};
 let mounts=[],P=pane;const c={};
 const w={navigator:{userAgent:agent},document:doc,sessionStorage:{setItem(k,v){kept[k]=v},removeItem(k){delete kept[k]}},BroadcastChannel:class{constructor(n){this.n=n;line.push(this)}postMessage(m){line.forEach(o=>{if(o!==this)o.onmessage({data:JSON.parse(JSON.stringify(m))})})}}};
 new Function('w','t','f','mounts','P','dk','grow','ready','with(w){'+SRC+'}')(w,t,f,mounts,P,()=>'draft:'+pane,()=>{},()=>{});
 return {t,f,doc,kept,mount(){mounts.forEach(g=>g())},type(v){t.value=v;on.input({target:t})},send(){on.submit({target:f});t.value=''}}}
const tick=()=>new Promise(r=>setTimeout(r,5));let line=[];
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class FloatDraft(unittest.TestCase):
    def run_js(self, body, agent="TowerLite/0.1"):
        code = f"const SRC={json.dumps(JS)};{PAGE}(async()=>{{const A={json.dumps(agent)};let out;{body};console.log(JSON.stringify(out))}})()"
        p = subprocess.run(["node", "-e", code], capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr[-800:])
        return json.loads(p.stdout)

    def test_the_other_window_follows_typing_and_sending(self):
        got = self.run_js("const a=page('1',A),b=page('1',A),other=page('2',A);a.doc.focus=true;a.doc.activeElement=a.t;"
                          "a.type('半句');const seen=[b.t.value,b.kept['draft:1'],other.t.value];a.send();await tick();out=[seen,b.t.value,b.kept]")
        self.assertEqual(got, [["半句", "半句", ""], "", {}])

    def test_sending_a_kept_draft_clears_the_other_window(self):
        # 切回来时自动填上的旧草稿没经过打字，发出去也要告诉另一边
        got = self.run_js("const a=page('1',A),b=page('1',A);a.t.value='上次的';b.t.value='上次的';a.send();await tick();out=b.t.value")
        self.assertEqual(got, "")

    def test_enter_on_an_empty_box_keeps_the_other_draft(self):
        got = self.run_js("const a=page('1',A),b=page('1',A);b.t.value='还没发';a.send();await tick();out=b.t.value")
        self.assertEqual(got, "还没发")

    def test_opening_later_gets_the_draft(self):
        self.assertEqual(self.run_js("const a=page('1',A);a.type('先写的');const b=page('1',A);b.mount();out=b.t.value"), "先写的")

    def test_never_changes_the_box_being_typed_in(self):
        got = self.run_js("const a=page('1',A),b=page('1',A);b.doc.focus=true;b.doc.activeElement=b.t;b.t.value='正在打';a.type('别的');out=b.t.value")
        self.assertEqual(got, "正在打")

    def test_plain_browsers_do_not_share(self):
        self.assertEqual(self.run_js("page('1',A);out=line.length", agent="Chrome"), 0)
