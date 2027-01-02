"""执行真实 CTL_JS，以虚拟时钟验证预热调度；无真实浏览器或会话。"""
import json
import shutil
import subprocess
import unittest

from tests.test_mirror_sessions import ms  # 初始化 scripts 导入路径
from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS

SETUP = r'''
var hooks=[],mounts=[],P="w1:p0",calls=[],now=100000,jobs=[],success=true,network=true;
function target(){return {listeners:{},addEventListener(k,f){(this.listeners[k]??=[]).push(f)}}}
var c=null,sl=target(),document=target(),window=target();sl.querySelector=()=>null;document.body={classList:{toggle(){},remove(){}}};
document.querySelector=()=>null;function $(){return null};function matchMedia(){return {matches:false}};
function addEventListener(){};window.visualViewport=null;
var location={href:'http://mirror/s/w1:p0',pathname:'/s/w1:p0'},performance={now:()=>now};
var history={pushState(){}},FPRE,DPRE;function mount(){};function sideReveal(){};function gap(){return 0};function down(){};
function setTimeout(f,ms){var j={f,at:now+ms};jobs.push(j);return j};
function clearTimeout(j){jobs=jobs.filter(x=>x!==j)};Date.now=()=>now;
function fetch(u){calls.push(u);return network?Promise.resolve({ok:success,json:()=>Promise.resolve({}),text:()=>Promise.resolve('')}):Promise.reject('offline')}
function link(p){return {dataset:{pid:p},classList:{contains:()=>false,add(){}},getAttribute:()=>'/s/'+p,
 closest(s){return s==='a'?this:null},contains(x){return x===this}}}
var a=link('w1:p1'),b=link('w1:p2');
function emit(k,x=a,extra={}){(sl.listeners[k]||[]).forEach(f=>f(Object.assign({target:x,button:0,preventDefault(){}},extra)))};
async function flush(){for(var i=0;i<12;i++)await Promise.resolve()};
async function tick(ms){now+=ms;var due=jobs.filter(x=>x.at<=now);jobs=jobs.filter(x=>x.at>now);due.forEach(j=>j.f());await flush()}
'''


@unittest.skipUnless(shutil.which("node"), "需要 node 执行真实前端脚本")
class TestWarmScheduling(unittest.TestCase):
    def run_js(self, code):
        source = SETUP + CTL_JS + "\n(async()=>{" + code + ";console.log(JSON.stringify(calls))})().catch(e=>{console.error(e);process.exitCode=1})"
        result = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_50ms_and_20s_dedup(self):
        self.assertEqual(self.run_js("emit('mouseover');await tick(49);if(calls.length)throw 'early';await tick(1);"
                                     "emit('mouseover');await tick(150);await tick(20000);emit('mouseover');await tick(150)"),
                         ["/s/w1%3Ap1/m?warm=1"] * 2)

    def test_fast_sweep_replaces_previous_target(self):
        self.assertEqual(self.run_js("emit('mouseover');await tick(30);emit('mouseover',b);await tick(150)"),
                         ["/s/w1%3Ap2/m?warm=1"])

    def test_mouse_leave_cancels(self):
        self.assertEqual(self.run_js("emit('mouseover');await tick(30);emit('mouseout',a,{relatedTarget:null});await tick(200)"), [])

    def test_movement_inside_same_link_does_not_restart(self):
        self.assertEqual(self.run_js("emit('mouseover');await tick(30);emit('mouseout',a,{relatedTarget:a});"
                                     "emit('mouseover');await tick(20)"), ["/s/w1%3Ap1/m?warm=1"])

    def test_click_only_uses_go(self):
        calls = self.run_js("emit('mouseover');await tick(30);emit('click');await tick(200)")
        self.assertEqual(calls, ["/s/w1:p1/diff", "/s/w1:p1?part=main"])

    def test_touch_end_move_cancel(self):
        for event in ("touchend", "touchmove", "touchcancel"):
            with self.subTest(event=event):
                self.assertEqual(self.run_js(f"emit('touchstart');await tick(30);emit('{event}');await tick(200)"), [])

    def test_failed_warm_can_retry(self):
        for failure in ("success=false", "network=false"):
            with self.subTest(failure=failure):
                self.assertEqual(self.run_js(f"{failure};emit('mouseover');await tick(150);success=network=true;"
                                             "emit('mouseover');await tick(150)"), ["/s/w1%3Ap1/m?warm=1"] * 2)

    def test_selected_pane_is_not_warmed(self):
        self.assertEqual(self.run_js("P='w1:p1';emit('mouseover');await tick(200)"), [])
