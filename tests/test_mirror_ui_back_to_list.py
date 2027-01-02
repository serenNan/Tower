"""返回会话列表：从列表点进来的会话，历史项留来源标记，返回列表直接退回去。
真实 CTL_JS 在 node 里跑，history 用桩记录 pushState / replaceState / back。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_ui_warm import SETUP
from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS

HISTORY = r'''
var hist=[],histState=null,histLen=2;
var history={get length(){return histLen},get state(){return histState},
set length(v){histLen=v},
pushState:function(a,b,u){hist.push(['push',a,u]);histState=a},
replaceState:function(a,b,u){hist.push(['replace',a,u]);histState=a},
back:function(){hist.push(['back']);},go:function(n){hist.push(['go',n]);}};
var data={pid:'w1:p1',main:'<div>new</div>',nav:'nav',sw:'甲',bodyclass:'',tok:'first',msgs:[]};
function DOMParser(){};DOMParser.prototype.parseFromString=function(h){var part=h!=='whole list';
return {getElementById:id=>id==='main'?{innerHTML:'new',dataset:{pid:data.pid}}:null,querySelector:()=>null,
body:{classList:{contains:k=>!part}}}};
$=id=>id==='main'?{innerHTML:'old',dataset:{pid:'w1:p0'},classList:{add(){},remove(){},toggle(){}}}:null;
document.body.classList.toggle=function(){};
mount=function(){};
'''

FIX = SETUP.replace("var history={pushState(){}},FPRE,DPRE;", HISTORY + "\nvar FPRE,DPRE;")
FIX = FIX.replace("function fetch(u){calls.push(u);return network?Promise.resolve({ok:success,json:()=>Promise.resolve({}),text:()=>Promise.resolve('')}):Promise.reject('offline')}",
                  "function fetch(u){calls.push(u);return Promise.resolve({ok:true,json:()=>Promise.resolve(data),"
                  "text:()=>Promise.resolve('whole list')})}")


@unittest.skipUnless(shutil.which("node"), "需要 node 执行真实前端脚本")
class TestBackToList(unittest.TestCase):
    def run_js(self, code):
        source = (FIX + CTL_JS + "\n(async()=>{" + code +
                  ";console.log(JSON.stringify({hist,histState,histLen,calls,"
                  "location:location.pathname}))})().catch(e=>{console.error(e);process.exitCode=1})")
        result = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_list_click_marks_history_entry_as_from_list(self):
        data = self.run_js("go('/s/w1:p1',true,a);await flush();await flush()")
        pushed = [h for h in data["hist"] if h[0] == "push"]
        self.assertEqual(len(pushed), 1)
        self.assertEqual(pushed[0][1], {"u": "/s/w1:p1", "tnFrom": 1})
        self.assertEqual(pushed[0][2], "/s/w1:p1")

    def test_history_navigation_to_session_is_not_marked(self):
        # 前进/后退、待你指示、提醒进来（没有点左栏那行）：不标，返回列表照常压一条
        data = self.run_js("go('/s/w1:p1',false,null);await flush();await flush()")
        self.assertEqual([h for h in data["hist"] if h[0] == "push"], [])

    def test_header_link_goes_back_to_list_entry(self):
        data = self.run_js("histState={u:'/s/w1:p1',tnFrom:1};location.pathname='/s/w1:p1';backToList()")
        self.assertEqual(data["hist"], [["back"]])

    def test_header_link_pushes_list_when_session_not_from_list(self):
        data = self.run_js("histState=null;location.pathname='/s/w1:p1';backToList();await flush();await flush()")
        self.assertEqual([h[0] for h in data["hist"]], ["push"])
        self.assertEqual(data["hist"][0][2], "/s")
        self.assertIn("/s", data["calls"])
        self.assertNotIn("/s/w1:p1?part=main", data["calls"])

    def test_restart_on_session_replaces_history_with_list(self):
        # 重启后只落在会话这一条历史（App 不再记路径，也可能是深链）：就地换成列表，不留返回栈
        data = self.run_js("histState={u:'/s/w1:p1',tnFrom:1};histLen=1;location.pathname='/s/w1:p1';backToList()")
        self.assertEqual([h[0] for h in data["hist"]], ["replace"])
        self.assertEqual(data["hist"][0][2], "/s")
        self.assertIn("/s", data["calls"])

    def test_list_page_itself_still_loads_whole_page(self):
        data = self.run_js("histState=null;location.pathname='/s';backToList();await flush();await flush()")
        self.assertEqual([h[0] for h in data["hist"]], ["push"])
        self.assertEqual(data["hist"][0][2], "/s")


    def test_back_after_switching_sessions_returns_to_list(self):
        # 列表 → 会话A → 会话B → 点返回：必须退回列表，不能退回会话A
        data = self.run_js(
            "var lk=u=>({href:u,dataset:{},classList:{add(){},remove(){}}});"
            "location.href='http://mirror/s';location.pathname='/s';"
            "go('/s/w1:p1',true,lk('/s/w1:p1'));await flush();await flush();"
            "location.href='http://mirror/s/w1:p1';location.pathname='/s/w1:p1';"
            "go('/s/w1:p2',true,lk('/s/w1:p2'));await flush();await flush();"
            "backToList();await flush();await flush()")
        # 会话之间互切只换当前那条历史，不再往上叠：栈里始终是「列表 + 当前会话」，返回一步就到列表
        self.assertEqual([h[0] for h in data["hist"]], ["push", "replace", "back"])
        self.assertEqual(data["hist"][0][1], {"u": "/s/w1:p1", "tnFrom": 1})
        self.assertEqual(data["hist"][1][1], {"u": "/s/w1:p2", "tnFrom": 1})
        self.assertEqual(data["hist"][1][2], "/s/w1:p2")
