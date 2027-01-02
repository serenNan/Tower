"""真实 go 脚本消费 part 首包，兼容列表返回和 history 导航。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_ui_warm import SETUP
from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS


@unittest.skipUnless(shutil.which("node"), "需要 node 执行 go")
class TestMainNavigation(unittest.TestCase):
    def run_js(self, code):
        setup = SETUP + r'''
var mounted=[],pages=[],classes={},main={innerHTML:'old',dataset:{pid:P},classList:{add(){},remove(){},toggle(){}}};
$=id=>id==='main'?main:null;
document.body.classList.toggle=(k,v)=>classes[k]=v;
var data={pid:'w1:p1',main:'<div>new</div>',nav:'nav',sw:'甲',bodyclass:'',tok:'first',msgs:[{id:'one',html:'hello'}]};
fetch=function(u){calls.push(u);return Promise.resolve({ok:true,json:()=>Promise.resolve(data),text:()=>Promise.resolve('whole list')})};
function DOMParser(){};DOMParser.prototype.parseFromString=function(h){pages.push(h);var part=h!=='whole list',pid=(h.match(/data-pid="([^"]*)"/)||[])[1]||'w1:p1';return {
getElementById:id=>id==='main'?{innerHTML:part?'new':'list',dataset:{pid:part?pid:''}}:null,
querySelector:()=>null,body:{classList:{contains:k=>!part&&(k==='home'||k==='tn-pad')}}}}
history.pushState=function(a,b,u){pages.push(u)};
'''
        finish = r'''
mount=function(){mounted.push({pid:main.dataset.pid,pre:FPRE&&FPRE.u});P=main.dataset.pid};
(async()=>{CODE;await flush();await flush();var pre=FPRE&&await FPRE.q;
console.log(JSON.stringify({calls,mounted,pre,main:main.innerHTML,classes,pages,location:location.href}))})().catch(e=>{console.error(e);process.exitCode=1});
'''.replace("CODE", code)
        result = subprocess.run(["node", "-e", setup + CTL_JS + finish], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_switch_consumes_same_part_feed_with_canonical_url(self):
        data = self.run_js("go('/s/w1:p1',true,null)")
        self.assertEqual([p for p in data["calls"] if not p.startswith("/t?")],
                         ["/s/w1:p1/diff", "/s/w1:p1?part=main"])
        self.assertEqual(data["mounted"], [{"pid": "w1:p1", "pre": "/s/w1%3Ap1/m"}])
        self.assertEqual(data["pre"]["tok"], "first")
        self.assertEqual(data["main"], "new")
        self.assertEqual(data["classes"], {"home": False, "tn-pad": False, "sheet": False})

    def test_return_to_list_keeps_whole_page_navigation(self):
        data = self.run_js("go('/s',true,null)")
        self.assertEqual([p for p in data["calls"] if not p.startswith("/t?")], ["/s"])
        self.assertEqual(data["mounted"], [{"pid": "", "pre": None}])
        self.assertEqual(data["main"], "list")
        self.assertEqual(data["classes"], {"home": True, "tn-pad": True, "sheet": False})

    def test_existing_query_and_history_navigation_are_preserved(self):
        data = self.run_js("go('/s/w1%3Ap1?embed=1',false,null)")
        self.assertIn("/s/w1%3Ap1?embed=1&part=main", data["calls"])
        self.assertNotIn("/s/w1%3Ap1?embed=1", data["pages"])

    def test_reversed_responses_keep_latest_main_and_first_feed_together(self):
        data = self.run_js(r'''
var pending={};fetch=function(u){calls.push(u);if(u.indexOf('part=main')>=0)return new Promise(ok=>pending[u]=ok);
return Promise.resolve({ok:true,json:()=>Promise.resolve({})})};
go('/s/w1:p1',true,null);go('/s/w1:p2',true,null);
pending['/s/w1:p2?part=main']({ok:true,json:()=>Promise.resolve({...data,pid:'w1:p2',tok:'second'})});await flush();await flush();
pending['/s/w1:p1?part=main']({ok:true,json:()=>Promise.resolve(data)});
''')
        self.assertEqual(data["mounted"], [{"pid": "w1:p2", "pre": "/s/w1%3Ap2/m"}])
        self.assertEqual(data["pre"]["tok"], "second")
        self.assertEqual(data["location"], "http://mirror/s/w1:p0")

    def test_current_navigation_failure_keeps_whole_page_fallback(self):
        data = self.run_js("fetch=function(){return Promise.reject('offline')};go('/s/w1:p1',true,null)")
        self.assertEqual(data["location"], "/s/w1:p1")

    def test_stale_navigation_failure_does_not_trigger_fallback(self):
        data = self.run_js(r'''
var pending={};fetch=function(u){calls.push(u);if(u.indexOf('part=main')>=0)return new Promise((ok,no)=>pending[u]={ok,no});
return Promise.resolve({ok:true,json:()=>Promise.resolve({})})};
go('/s/w1:p1',true,null);go('/s/w1:p2',true,null);
pending['/s/w1:p2?part=main'].ok({ok:true,json:()=>Promise.resolve({...data,pid:'w1:p2',tok:'second'})});await flush();await flush();
pending['/s/w1:p1?part=main'].no('old request failed');
''')
        self.assertEqual(data["mounted"], [{"pid": "w1:p2", "pre": "/s/w1%3Ap2/m"}])
        self.assertEqual(data["location"], "http://mirror/s/w1:p0")
