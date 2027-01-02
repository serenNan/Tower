"""点开未读会话：真实 CTL_JS 的 go() 必须同步清掉蓝点与未读类、换选中行，0 等待。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_sessions import ms  # noqa: F401  初始化 scripts 导入路径
from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS

SETUP = r'''
var hooks=[],mounts=[],P="w1:p0",calls=[],now=1000,jobs=[],FEED="",TOK="",gen=0,mounted=0;
var c={addEventListener(){}},f=null,ctl=null,timer=0,errN=0,lastOk=0,LAST={},FPRE=null;
var bar={dataset:{statusLine:"null"},innerHTML:""};
var main={dataset:{pid:"w1:p0"},innerHTML:"",classList:{add(){},remove(){},toggle(){}}};
var swEl={innerHTML:"",addEventListener(){},querySelector:()=>null};
var railEl={innerHTML:"",hidden:false,dataset:{}};var RP=false;function rail(){}
function $(i){return {"main":main,"sw":swEl,"modelbar":bar,"rail":railEl}[i]||null}
function target(){return {listeners:{},addEventListener(k,f){(this.listeners[k]??=[]).push(f)}}}
var document=target(),window=target();document.body={classList:{toggle(){},remove(){}}};
document.querySelector=()=>null;var sl=null;function matchMedia(){return {matches:false}};function addEventListener(){};window.visualViewport=null;
var location={href:"http://mirror/s/w1:p0",pathname:"/s/w1:p0",search:""},performance={now:()=>now};
var history={pushState(u,t,url){location.pathname=String(url)}};
function mount(){mounted++;}
function gap(){return 999};function down(){};function tm(){};function sheet(){};function sideReveal(){};function poll(){}
function setTimeout(f,ms){var j={f,at:now+ms};jobs.push(j);return j}
function clearTimeout(j){jobs=jobs.filter(x=>x!==j)};Date.now=()=>now;
function fetch(){calls.push(1);return Promise.resolve({ok:true,text:()=>Promise.resolve("<html></html>"),json:()=>Promise.resolve({})})}
function DOMParser(){}
DOMParser.prototype.parseFromString=function(){return {getElementById:()=>null,querySelector:()=>null,body:{classList:{contains:()=>false}}}};
async function flush(){for(var i=0;i<20;i++)await new Promise(r=>setImmediate(r))}
'''


def fakeRow(pid, selected=False, unread=False):
    classes = set()
    if selected:
        classes.add("sel")
    if unread:
        classes.add("unread")
    uw = {"removed": False, "remove": lambda: uw.__setitem__("removed", True)}
    a = {"dataset": {"pid": pid}, "uw": uw if unread else None}

    class CL:
        def add(self, c): classes.add(c)
        def remove(self, c): classes.discard(c)
        def contains(self, c): return c in classes
        def toggle(self, c, on=None):
            if on if on is not None else c not in classes: classes.add(c)
            else: classes.discard(c)
    a["classList"] = CL()
    a["querySelector"] = lambda s: uw if s == ".uw" and a["uw"] else None
    return a, classes, uw


@unittest.skipUnless(shutil.which("node"), "需要 node")
class TestClickClearsUnread(unittest.TestCase):
    def test_go_clears_unread_and_blue_dot_synchronously(self):
        # 在 node 里构造两个假行，go() 执行后到任何 await 之前就检查状态
        setup = SETUP + r'''
function mk(pid, selected, unread){
 var cls={};if(selected)cls.sel=1;if(unread)cls.unread=1;var uw=null,removed=false;
 var a={dataset:{pid:pid},uw:null,
  classList:{add:function(c){cls[c]=1},remove:function(c){delete cls[c]},contains:function(c){return !!cls[c]},toggle:function(c,on){if(on)cls[c]=1;else delete cls[c]}}};
 if(unread){uw={remove:function(){removed=true}};a.uw=uw;}
 a.querySelector=function(s){return s===".uw"&&a.uw?a.uw:null};
 a.state=function(){return [cls.sel?1:0,cls.unread?1:0,!a.uw||removed,removed]};
 return a;
}
var oldA=mk("w1:p0",true,false),newA=mk("w1:p2",false,true);
function selectedRows(selector){return selector==='a.sel,.subw.subsel'?[oldA,newA].filter(row=>row.classList.contains('sel')):[]}
sl={addEventListener:function(){},querySelector:function(q){if(q==='a.sel')return oldA.classList.contains('sel')?oldA:null;if(q.indexOf('w1:p2')>=0)return newA;if(q.indexOf('w1:p0')>=0)return oldA;return null}};
sl.querySelectorAll=selectedRows;
'''
        body = r'''
go("/s/w1:p2", true, newA);
var sync = {old:oldA.state(), nu:newA.state(), oldSel:oldA.classList.contains("sel"), nuSel:newA.classList.contains("sel")};
console.log(JSON.stringify(sync));'''
        r = subprocess.run(["node", "-e", setup + CTL_JS + "\n" + body], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(got["old"], [0, 0, True, False])  # 旧选中行去掉 sel，未读行不被误改
        self.assertEqual(got["nu"], [1, 0, True, True])    # 新行同步选中、去 unread、移除蓝点
        self.assertTrue(got["nuSel"])
        self.assertFalse(got["oldSel"])


if __name__ == "__main__":
    unittest.main()
