"""切会话/回主会话后 feed 不陈旧：真实 CTL_JS 的 go()/popstate 要同步 #main 的 data-feed，mount 据此选 feed。

机制（只读已复现）：子会话页 #main 带 data-feed=/s/<pane>/a/<aid>/m；go() 只换 innerHTML/pid，旧 feed 留着；
popstate 回到主会话时若不同步，mount 仍轮子 feed，子 feed 没有 status_line，状态行一直未知。
这里执行真实 controller 源码 + 真实 mount 的 feed 选取语句，其余依赖用最小桩，不跑浏览器。
"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_sessions import ms  # noqa: F401  初始化 scripts 导入路径
import tower_app.features.web.chat.mirror_sessions_ui as ui
from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS
from tower_app.features.web.chat.mirror_ui_ring import RING_JS

# mount() 里真实的 feed 选取语句（取自 mirror_sessions_ui.JS，不复制语义）
_M = ui.JS.split('FEED=$("main").dataset.feed||')
assert _M[1].startswith('("/s/"+encodeURIComponent(P)+"/m")')     # mount 用 P 先取 #main 的 pid
POLL = ui.JS[ui.JS.index('function feedState('):ui.JS.index('document.addEventListener("visibilitychange"')]
PICK = 'P=$("main").dataset.pid||"";FEED=$("main").dataset.feed||' + _M[1].split(";unseen")[0]

SETUP = r'''
var hooks=[],mounts=[],P="w1:p0",calls=[],now=1000,jobs=[],FEED="",TOK="",gen=0,mounted=0;
var c={addEventListener(){}},f=null,ctl=null,timer=0,errN=0,lastOk=0,LAST={},FPRE=null;
var bar={dataset:{statusLine:"null"},innerHTML:""};
var main={dataset:{pid:"w1:p0",feed:"/s/w1%3Ap0/a/A1/m"},innerHTML:"",classList:{add(){},remove(){},toggle(){}}};
var swEl={innerHTML:"",addEventListener(){},querySelector:()=>null};
var railEl={innerHTML:"<b>OLD</b>",hidden:false,dataset:{}};var RP=false;function rail(){};
function $(i){return {"main":main,"sw":swEl,"modelbar":bar,"rail":railEl}[i]||null}
function target(){return {listeners:{},addEventListener(k,f){(this.listeners[k]??=[]).push(f)}}}
var document=target(),window=target();document.body={classList:{toggle(){},remove(){}}};
document.querySelector=()=>null;
var sl=null;function matchMedia(){return {matches:false}};function addEventListener(){};window.visualViewport=null;
var location={href:"http://mirror/s/w1:p0",pathname:"/s/w1:p0",search:""},performance={now:()=>now};
var history={pushState(u,t,url){location.pathname=String(url)}};
function mount(){mounted++;''' + PICK + r''';mounts.forEach(f=>f());poll()}
function gap(){return 999};function down(){};function tm(){};function sheet(){};
function setTimeout(f,ms){var j={f,at:now+ms};jobs.push(j);return j}
function clearTimeout(j){jobs=jobs.filter(x=>x!==j)};Date.now=()=>now;
var reply={};
function fetch(u){calls.push(String(u));var r={ok:true,status:200,
 json:()=>Promise.resolve(String(u).endsWith("part=main")?reply.part||{}:
   String(u).includes("/a/")?{tok:"child",msgs:[]}:reply.feed||{}),
 text:()=>Promise.resolve("<html></html>")};
 if(String(u).startsWith("/t?"))return Promise.resolve({ok:true,text:()=>Promise.resolve("")});
 if(String(u).indexOf(".js")>-1)return Promise.resolve({ok:true,text:()=>Promise.resolve("")});
 return Promise.resolve(r)}
function DOMParser(){}
DOMParser.prototype.parseFromString=function(){
 var d=reply.dom||{};return {getElementById:i=>i==="main"?d.main:null,querySelector:()=>null,
  body:{classList:{contains:()=>false}}}};
var emitPop=function(){(window.listeners.popstate||[]).forEach(f=>f({}))};
async function flush(){for(var i=0;i<20;i++)await new Promise(r=>setImmediate(r))}
'''


@unittest.skipUnless(shutil.which("node"), "需要 node 执行真实前端脚本")
class TestFeedSync(unittest.TestCase):
    def run_js(self, code):
        source = (SETUP + POLL + RING_JS + CTL_JS + "\n(async()=>{" + code +
                  "\n;console.log(JSON.stringify({rail:railEl.innerHTML,rp:RP,feed:FEED,datafeed:main.dataset.feed,main:main.dataset.pid,mounted,calls,model:bar.innerHTML}))})()"
                  ".catch(e=>{console.error(e);process.exitCode=1})")
        r = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads(r.stdout)
        self.assertEqual(got["mounted"], 1, "真实 go 必须完成到 mount，不能以 mock 异常制造红灯")
        return got

    def test_go_to_main_page_drops_stale_child_feed(self):
        got = self.run_js('''
reply={part:{pid:"w1:p0",main:"<div class='head'></div>",nav:"",sw:"",bodyclass:"",tok:"T"},
       dom:{main:{innerHTML:"<div class='head'></div>",dataset:{pid:"w1:p0"}}}};
go("/s/w1:p0",true,null);await flush();''')
        self.assertEqual(got["feed"], "/s/w1%3Ap0/m")      # 新主页无 data-feed：旧子 feed 必须删，落回主 feed
        self.assertEqual(got["main"], "w1:p0")

    def test_go_keeps_explicit_new_feed(self):
        got = self.run_js('''
reply={part:{pid:"w1:p0",main:"<div class='head'></div>",nav:"",sw:"",bodyclass:"",tok:"T"},
       dom:{main:{innerHTML:"<div class='head'></div>",
                  dataset:{pid:"w1:p0",feed:"/s/w1%3Ap0/a/A2/m"}}}};
go("/s/w1:p0/a/A2",true,null);await flush();''')
        self.assertEqual(got["feed"], "/s/w1%3Ap0/a/A2/m")  # 新页明确给 feed 时同步新值

    def test_popstate_back_to_main_drops_child_feed(self):
        got = self.run_js('''
main.dataset.feed="/s/w1%3Ap0/a/A1/m";
reply={part:{pid:"w1:p0",main:"<div class='head'></div>",nav:"",sw:"",bodyclass:"",tok:"T"},
       dom:{main:{innerHTML:"<div class='head'></div>",dataset:{pid:"w1:p0"}}}};
emitPop();await flush();''')
        self.assertEqual(got["feed"], "/s/w1%3Ap0/m")

    def test_poll_uses_synced_feed(self):
        got = self.run_js('''
main.dataset.feed="/s/w1%3Ap0/a/A1/m";
reply={part:{pid:"w1:p0",main:"<div class='head'></div>",nav:"",sw:"",bodyclass:"",tok:"T"},
       dom:{main:{innerHTML:"<div class='head'></div>",dataset:{pid:"w1:p0"}}}};
go("/s/w1:p0",true,null);await flush();
reply.feed={tok:"T",status_line:{model:"Opus 5.5",effort:null,five:{pct:13,kind:"used"},
  seven:{pct:75,kind:"used"},source:"terminal",runtime:"claude"}};
poll();await flush();''')
        self.assertIn("Opus 5.5", got["model"])
        self.assertEqual(got["feed"], "/s/w1%3Ap0/m")
        self.assertIn("/s/w1%3Ap0/m", got["calls"])       # 轮询打到主 feed，而不是子 feed
        self.assertIn("已用13%", got["model"])

    def test_main_feed_status_restores_real_renderer(self):
        got = self.run_js('''main.dataset={pid:"w1:p0"};
reply.feed={tok:"T",status_line:{model:"Opus 5.5",effort:null,five:{pct:13,kind:"used"},
 seven:{pct:75,kind:"used"},source:"terminal",runtime:"claude"}};
mount();await flush();''')
        self.assertEqual(got["feed"], "/s/w1%3Ap0/m")
        self.assertIn("Opus 5.5", got["model"])
        self.assertIn("已用13%", got["model"])

    def test_switch_session_does_not_carry_old_rail(self):
        got = self.run_js('''
reply={part:{pid:"w2:p0",main:"<div class='head'></div>",nav:"",sw:"",bodyclass:"",tok:"T"},
       dom:{main:{innerHTML:"<div class='head'></div>",dataset:{pid:"w2:p0"}}}};
go("/s/w2:p0",true,null);await flush();''')
        self.assertNotIn("OLD", got["rail"])              # 换了会话：右栏不能先显示上一个会话的内容
        self.assertIn("读取中", got["rail"])
        self.assertTrue(got["rp"])                        # 首包到之前由 RP 守住，不被空数据冲掉

    def test_same_session_keeps_rail_content(self):
        got = self.run_js('''
reply={part:{pid:"w1:p0",main:"<div class='head'></div>",nav:"",sw:"",bodyclass:"",tok:"T"},
       dom:{main:{innerHTML:"<div class='head'></div>",dataset:{pid:"w1:p0"}}}};
go("/s/w1:p0",true,null);await flush();''')
        self.assertIn("OLD", got["rail"])                 # 同会话局部刷新保持旧内容


@unittest.skipUnless(shutil.which("node"), "需要 node 执行真实前端脚本")
class TestHomeScreenSize(unittest.TestCase):
    """「整页打开」上报：真跑页面脚本里那一行。主屏网页等画面撑满再量、附上大小，普通浏览器和嵌在别的页里的照旧马上报。"""

    def run_js(self, standalone, top="window"):
        line = next(x for x in CTL_JS.splitlines() if x.startswith('addEventListener("load"'))
        r = subprocess.run(["node", "-e", '''(function(){
var load,later,wait,url,window={},top=%s,navigator={standalone:%s},innerWidth=401,innerHeight=812,screen={width:402,height:900},location={pathname:"/s"};
var performance={getEntriesByType:()=>[{domContentLoadedEventEnd:97.4}]},document={documentElement:{getBoundingClientRect:()=>({height:1199.6})}};
function addEventListener(k,f){load=f} function setTimeout(f,ms){later=f;wait=ms} function fetch(u){url=u;return Promise.resolve()}
%s
load();innerHeight=874;location.pathname="/s/w1:p0";later();console.log(JSON.stringify([url,wait]))})()''' % (top, standalone, line)],
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_only_home_screen_pages_report_sizes_and_wait_first(self):
        url, wait = self.run_js("true")
        self.assertEqual(url, "/t?w=n&ms=97&p=%2Fs&h=401x874/402x900/1200")  # 记打开的那一页，不记后来切去的
        self.assertGreaterEqual(wait, 1000)
        for args in (("undefined",), ("true", "{}")):  # 普通浏览器；嵌在管家、看板里的对话（量到的是小框，不是屏幕）
            url, wait = self.run_js(*args)
            self.assertNotIn("&h=", url)
            self.assertEqual(wait, 0)


if __name__ == "__main__":
    unittest.main()
