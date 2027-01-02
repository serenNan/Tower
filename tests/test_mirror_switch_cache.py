"""切会话浏览器缓存：会话页之间互切时，浏览器里有旧首包就先秒显，不等看板；新首包到了在你没打字/没上翻时无感换上。

执行真实 CTL_JS（go/paint/preload）+ 真实 mount 的 feed 选取，依赖用 test_mirror_ui_ctl_feed 的最小桩，不跑浏览器。
"""
import json
import re
import shutil
import subprocess
import unittest

from tests import test_mirror_ui_ctl_feed as F
from tower_app.features.web.chat.mirror_ui_diff import DIFF_CSS
from tower_app.features.web.chat.mirror_ui_ring import RING_JS
from tower_app.features.web.chat.mirror_ui_ctl import CTL_JS

EXTRA = r'''
var intervals=0;function setInterval(){intervals++};
var cls=new Set();main.classList={add(k){cls.add(k)},remove(k){cls.delete(k)},toggle(k,on){on?cls.add(k):cls.delete(k)}};
var txt={value:"",focus(){}};var _q=$;$=function(i){return i==="txt"?txt:_q(i)};
document.body.classList.contains=()=>false;
document.querySelector=s=>s.indexOf("aria-current")>-1?{getAttribute:()=>"/s"}:null;
DOMParser.prototype.parseFromString=function(h){var pid=(/data-pid="([^"]+)"/.exec(h)||[])[1];
 return {getElementById:i=>i==="main"?{innerHTML:h,dataset:{pid:pid}}:null,querySelector:()=>null,body:{classList:{contains:()=>false}}}};
var gate={};  // part=main 请求按 pid 手动放行，模拟看板很慢
fetch=function(u){u=String(u);calls.push(u);var m=/^\/s\/([^?]+)\?part=main$/.exec(u);
 if(m){var pid=decodeURIComponent(m[1]);return new Promise(function(ok,no){gate[pid]={ok:function(){ok({ok:true,json:()=>Promise.resolve(
   {pid:pid,main:"<i>"+pid+(gate[pid].v||"")+"</i>",nav:"",sw:"",bodyclass:"",tok:"part"})})},no:function(){no(0)}}})}
 return Promise.resolve({ok:true,json:()=>Promise.resolve({tok:"T",msgs:[]}),text:()=>Promise.resolve("")})};
async function visit(pid){go("/s/"+pid,true,null);await flush();gate[pid].ok();await flush()}
'''


@unittest.skipUnless(shutil.which("node"), "需要 node 执行真实前端脚本")
class TestSwitchCache(unittest.TestCase):
    def run_js(self, code):
        source = (F.SETUP + EXTRA + F.POLL + RING_JS + CTL_JS + "\n(async()=>{" + code +
                  "\n;console.log(JSON.stringify({main:main.dataset.pid,html:main.innerHTML,busy:cls.has('busy'),seen:cls.has('seen'),"
                  "mounted,calls,href:location.href,intervals}))})().catch(e=>{console.error(e);process.exitCode=1})")
        r = subprocess.run(["node", "-e", source], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_cached_session_paints_before_board_answers(self):
        got = self.run_js('''await visit("w2:p0");await visit("w1:p0");var m0=mounted;
go("/s/w2:p0",true,null);await flush();out0={main:main.dataset.pid,m:mounted-m0}''' + ';main.dataset.out=JSON.stringify(out0)')
        self.assertEqual(got["main"], "w2:p0")             # 看板还没回，已经换到 w2
        self.assertIn("w2:p0", got["html"])
        self.assertTrue(got["busy"] and got["seen"])       # 秒显的是存着的旧内容：标着还没取到新的，但不演加载
        self.assertIn("/t?w=c", "".join(got["calls"]))     # 记成「切会话秒显」

    def test_fresh_part_replaces_cached_view_when_calm(self):
        got = self.run_js('''await visit("w2:p0");await visit("w1:p0");
go("/s/w2:p0",true,null);await flush();var m0=mounted;gate["w2:p0"].v="-new";gate["w2:p0"].ok();await flush();
if(mounted!==m0+1)throw new Error("新首包没换上")''')
        self.assertIn("w2:p0-new", got["html"])
        self.assertFalse(got["busy"] or got["seen"])

    def test_identical_fresh_part_skips_second_dom_wipe(self):
        """缓存秒显后服务端返回相同骨架时，不再整块销毁重建 DOM（mounted 不再 +1），只清 busy 并增量推给 hooks。"""
        got = self.run_js('''var gotHooks=0;hooks.push(function(d){if(d&&d.tok==="part")gotHooks++});
await visit("w2:p0");await visit("w1:p0");
go("/s/w2:p0",true,null);await flush();var m0=mounted;var h0=gotHooks;
gate["w2:p0"].ok();await flush();
if(mounted!==m0)throw new Error("骨架未变却触发了二次重绘: "+mounted+" vs "+m0);
if(gotHooks<=h0)throw new Error("未做增量 hooks 更新")''')
        self.assertEqual(got["main"], "w2:p0")
        self.assertFalse(got["busy"] or got["seen"])

    SHELL = """var shell=(sid,pct,msg)=>'<b class="nm">甲</b><div class="chat" id="chat" data-send-sid="'+sid+'" data-history-rev="'+pct+'">'+msg+'</div><form class="say" id="say" data-tok="T"></form><div id="modelbar">已用'+pct+'%</div>';
var put=(pid,m)=>{gate[pid].ok=((ok)=>()=>ok({ok:true,json:()=>Promise.resolve({pid:pid,main:m,nav:"",sw:"S"+m.length,bodyclass:"",tok:"part"})}))(gate[pid].raw)};
var F0=fetch;fetch=function(u){u=String(u);var m=/^\\/s\\/([^?]+)\\?part=main$/.exec(u);if(!m)return F0(u);calls.push(u);
return new Promise(ok=>{gate[decodeURIComponent(m[1])]={raw:ok}})};
async function see(pid,m){go("/s/"+pid,true,null);await flush();put(pid,m);gate[pid].ok();await flush()}
"""

    def test_only_numbers_or_messages_changed_does_not_rebuild_the_view(self):
        """额度百分比是全账号共用的，隔一两分钟几乎每个会话都会变；为它把整块聊天拆掉重建，切一次就闪一次。"""
        got = self.run_js(self.SHELL + '''await see("w2:p0",shell("s1",32,"旧消息"));await see("w1:p0",shell("s9",32,""));
go("/s/w2:p0",true,null);await flush();var m0=mounted;put("w2:p0",shell("s1",35,"旧消息新消息"));gate["w2:p0"].ok();await flush();
if(mounted!==m0)throw new Error("只是数字和消息变了，却整块重建");
jobs.filter(j=>j.at<=now+1000).forEach(j=>j.f());await flush()''')
        self.assertFalse(got["busy"] or got["seen"])
        self.assertTrue(any("w2%3Ap0/m" in u for u in got["calls"]), got["calls"])  # 新消息照常由增量那条路取

    def test_new_session_in_the_same_pane_still_rebuilds(self):
        """同一个窗口里换成了另一条会话：旧内容不能留着增量补，必须整块换。"""
        self.run_js(self.SHELL + '''await see("w2:p0",shell("s1",32,"旧"));await see("w1:p0",shell("s9",32,""));
go("/s/w2:p0",true,null);await flush();var m0=mounted;put("w2:p0",shell("s2",32,"新"));gate["w2:p0"].ok();await flush();
if(mounted!==m0+1)throw new Error("换了会话却没重建")''')

    def test_first_packet_placeholders_do_not_blank_ring_and_git(self):
        """首包为了快，圆环和 Git 故意留空；留空不等于没有，切回来先用上次的，不能清掉再冒出来。"""
        got = self.run_js('''var seen=[];P="w1:p0";
var a=feedState({tok:"T1",ring:{pct:7},git:{text:"g"}},true);
var b=feedState({tok:"part",ring:null,git:null,status:"空闲"},true);
P="w9:p0";var c1=feedState({tok:"part",ring:null,git:null},true);
P="w1:p0";var d1=feedState({tok:"T2",ring:null,git:null},true);var e1=feedState({tok:"part",ring:null,git:null},true);
main.dataset.out=1;calls.push(JSON.stringify([b.ring,b.git,"ring" in c1,d1.ring,"ring" in e1]))''')
        self.assertEqual(json.loads(got["calls"][-1]), [{"pct": 7}, {"text": "g"}, False, None, False])  # 完整数据说没有，才真的没有

    def test_kept_values_do_not_outlive_the_session_or_the_truth(self):
        got = self.run_js('''P="w1:p0";c={dataset:{sendSid:"s1"}};feedState({tok:"T1",ring:{pct:7},git:{text:"g"}},true);
var a=feedState({tok:"part",ring:null,git:null},true).ring;var b=feedState({tok:"T2",git:{text:"h"}},false);
feedState({tok:"T3",ring:{pct:8},git:null},true);c={dataset:{sendSid:"s2"}};var d=feedState({tok:"part",ring:null,git:null},true);c=null;
calls.push(JSON.stringify([a,b.ring,b.git,"_fill" in b,"ring" in d]))''')
        # 垫上去的旧圆环，服务端差量没再提就是真没有；同一窗口换了会话不垫
        self.assertEqual(json.loads(got["calls"][-1]), [{"pct": 7}, None, {"text": "h"}, False, False])

    def test_messages_that_arrived_meanwhile_are_not_lost(self):
        """服务端按「刚到的新首包」算差量会把中间的新消息省掉；屏上却是旧首包。所以要重新要一份不带 since 的完整数据。"""
        for typing in ("", "写了一半"):
            with self.subTest(typing=typing):
                got = self.run_js(self.SHELL + '''var F1=fetch;fetch=function(u){u=String(u);if(!/\\/m(\\?|$)/.test(u))return F1(u);calls.push(u);
return Promise.resolve({ok:true,json:()=>Promise.resolve(/since=part/.test(u)?{tok:"T"}:{tok:"T",history_rev:"r2",msgs:[{id:"new"}]})})};
var got=[],revs=[];hooks.push(function(d){if(d.tok==="part")revs.push(d.history_rev);if(d.msgs&&d.msgs.length)got.push(d.msgs[0].id)});
await see("w2:p0",shell("s1",32,"旧消息"));await see("w1:p0",shell("s9",32,""));
go("/s/w2:p0",true,null);await flush();got.length=revs.length=0;txt.value="''' + typing + '''";put("w2:p0",shell("s1",35,"旧消息新消息"));gate["w2:p0"].ok();await flush();
jobs.filter(j=>j.at<=now+1000).forEach(j=>j.f());await flush();
if(got.join()!=="new")throw new Error("新消息没到屏上: "+JSON.stringify([got,calls.slice(-3)]));
if(revs.some(function(x){return typeof x==="string"}))throw new Error("消息还没到就先按新版本清空了聊天区")''')
                self.assertFalse(got["busy"])

    def test_header_changes_rebuild_but_status_text_does_not(self):
        self.run_js('''var H=(pin,st,t)=>({bodyclass:"",main:'<div class="hl"><span class="dot" title="'+st+'"></span><span id="st">'+st+'</span> · '+t+' 更新<button class="pill" id="stop"'+(st==="空闲"?" hidden":"")+'>停止</button><button data-on="'+pin+'">置顶</button></div><div class="chat" id="chat"></div>'});
if(shell(H(0,"在跑","10:01"))!==shell(H(0,"空闲","10:22")))throw new Error("状态变了就重建");
if(shell(H(0,"在跑","10:01"))===shell(H(1,"在跑","10:01")))throw new Error("别处改了置顶，按钮却没换")''')

    def test_left_session_is_refetched_on_hover(self):
        """离开一条会话后，手上那份首包还是进去那一刻的：鼠标指回去就先取新的，不受「刚取过」限制。"""
        got = self.run_js('''now=1e6;await visit("w2:p0");var fresh=!!PT["w2:p0"];await visit("w1:p0");
var n=calls.length;document.body.classList.contains=()=>false;warm({dataset:{pid:"w2:p0"}},true);await flush();
main.dataset.pid=JSON.stringify([fresh,!!PT["w2:p0"],!!PC["w2:p0"],calls.slice(n).filter(u=>/w2%3Ap0\\?part=main/.test(u)).length])''')
        self.assertEqual(json.loads(got["main"]), [True, False, True, 1])   # 旧内容还留着垫底

    def test_painted_event_fires_after_mount(self):
        """顶栏整块换过后当场通知挂件（番茄钟）补回来，和聊天同一帧。"""
        got = self.run_js('''var ev=[];document.dispatchEvent=e=>ev.push([e.type,mounted]);var m0=mounted;
await visit("w2:p0");main.dataset.pid=JSON.stringify([ev.length,ev[0][0],ev[0][1]-m0])''')
        self.assertEqual(json.loads(got["main"]), [1, "tower-painted", 1])

    def test_every_listed_session_is_prepared_once_and_kept(self):
        got = self.run_js('''var rows=[];for(var i=0;i<30;i++)rows.push({dataset:{pid:"w5:p"+i}});
sl={querySelectorAll:()=>rows,addEventListener(){},querySelector:()=>null};P="w1:p0";document.hidden=false;now=1e6;preload();
for(var k=0;k<40;k++){await flush();Object.keys(gate).forEach(p=>gate[p].ok());await flush();var js=jobs.filter(j=>j.at>now&&j.at<=now+2000);now+=2000;jobs=jobs.filter(j=>js.indexOf(j)<0);js.forEach(j=>j.f())}
main.dataset.pid="w1:p0";main.innerHTML=String(Object.keys(PC).length)''')
        self.assertEqual(got["html"], "30")

    def test_scroll_memory_restores_and_caps_at_pmax(self):
        """切走再切回记住非底部滚动位置；SC 缓存受 PMAX 上限约束不无限增长。"""
        got = self.run_js('''var cObj={scrollTop:120,scrollHeight:1000,clientHeight:400,classList:{add(){},remove(){}},addEventListener(){},removeEventListener(){},querySelector:()=>null};
var _q2=$;$=function(i){return i==="chat"?cObj:_q2(i)};c=cObj;
function gap(){return cObj.scrollHeight-cObj.scrollTop-cObj.clientHeight}
await visit("w2:p0");cObj.scrollTop=120;
await visit("w1:p0");cObj.scrollTop=600;
go("/s/w2:p0",true,null);await flush();
if(cObj.scrollTop!==120)throw new Error("未恢复滚动位置: "+cObj.scrollTop);
for(var i=0;i<25;i++)scrollPut("k"+i,{top:i,bot:false});
if(Object.keys(SC).length>PMAX)throw new Error("SC 超上限: "+Object.keys(SC).length)''')
        self.assertEqual(got["main"], "w2:p0")

    def test_mouse_pointerdown_warms_immediately(self):
        """桌面鼠标 pointerdown 立即触发预取，不等 150ms。"""
        got = self.run_js('''now=100000;await visit("w1:p0");
warm({dataset:{pid:"w7:p0"}},true);await flush()''')
        part = [u for u in got["calls"] if "w7" in u and "part=main" in u]
        self.assertEqual(len(part), 1)

    def test_typing_in_cached_view_is_not_wiped_by_fresh_part(self):
        got = self.run_js('''await visit("w2:p0");await visit("w1:p0");
go("/s/w2:p0",true,null);await flush();var m0=mounted;txt.value="写了一半";gate["w2:p0"].v="-new";gate["w2:p0"].ok();await flush();
if(mounted!==m0)throw new Error("打字时被整块换掉")''')
        self.assertNotIn("-new", got["html"])
        self.assertFalse(got["busy"] or got["seen"])

    def test_failed_fresh_part_keeps_cached_view_without_reload(self):
        got = self.run_js('''await visit("w2:p0");await visit("w1:p0");
go("/s/w2:p0",true,null);await flush();gate["w2:p0"].no();await flush()''')
        self.assertEqual(got["href"], "http://mirror/s/w1:p0")  # 没有整页重载
        self.assertEqual(got["main"], "w2:p0")
        self.assertFalse(got["busy"])

    def test_ctl_does_not_shadow_send_store_scput(self):
        """mirror_sessions_ui.JS 顶层 IIFE 中，scPut/scRead/scReserve/sendText 不得被重复定义覆盖。"""
        from tower_app.features.web.chat import mirror_sessions_ui

        js = mirror_sessions_ui.JS
        for name in ("scPut", "scRead", "scReserve", "sendText"):
            hits = re.findall(rf"\bfunction\s+{name}\s*\(", js)
            self.assertEqual(len(hits), 1, f"{name} 定义了 {len(hits)} 次，存在同名覆盖风险")

    def test_history_bubbles_never_use_guessed_height(self):
        """历史气泡一律按真实高度排：按估高占位的话，往上滚时每条现出真高，苹果内核会把眼前内容猛推一截。滚动监听走 rAF+passive，触控无延迟。"""
        from tower_app.features.web.chat import mirror_sessions_ui

        self.assertNotIn("content-visibility:auto", mirror_sessions_ui.CSS)
        self.assertNotIn("contain-intrinsic-size", mirror_sessions_ui.CSS)
        self.assertIn("touch-action:manipulation", mirror_sessions_ui.CSS)
        self.assertIn("requestAnimationFrame(run)", mirror_sessions_ui.JS)
        self.assertIn("{passive:true});  // 往上翻到离顶五屏就先取", mirror_sessions_ui.JS)

    def test_scroll_anchor_restores_via_scrollIntoView_when_present(self):
        """切回曾上翻的会话时，若记住了锚点气泡 id，优先按锚点 scrollIntoView + 偏移恢复，避免离屏估算高度偏差。"""
        got = self.run_js('''var jumped=null;
var anchorEl={dataset:{id:"m9"},getBoundingClientRect:()=>({top:70,bottom:150}),scrollIntoView:function(opt){jumped=opt;cObj.scrollTop=500}};
var cObj={scrollTop:120,scrollHeight:1000,clientHeight:400,classList:{add(){},remove(){}},addEventListener(){},removeEventListener(){},
  getBoundingClientRect:()=>({top:100}),querySelectorAll:()=>[anchorEl],querySelector:s=>s==='.b[data-id="m9"]'?anchorEl:null};
var _q2=$;$=function(i){return i==="chat"?cObj:_q2(i)};c=cObj;
function gap(){return cObj.scrollHeight-cObj.scrollTop-cObj.clientHeight}
await visit("w2:p0");cObj.scrollTop=120;
await visit("w1:p0");cObj.scrollTop=600;
go("/s/w2:p0",true,null);await flush();
if(!jumped||jumped.block!=="start"||cObj.scrollTop!==530)throw new Error("未按锚点恢复: "+JSON.stringify([jumped,cObj.scrollTop]))''')
        self.assertEqual(got["main"], "w2:p0")

    def test_switching_shows_no_loading_unless_it_drags_on(self):
        """用户：「切换页面一定会有个加载动画，体验好差」。九成切换不到两秒就换好：对话不变淡，细条只在拖久了才出，已经秒显的再晚些。"""
        css = "".join(re.findall(r"\.main\.busy[^{]*\{[^}]*\}", DIFF_CSS))
        self.assertNotIn("opacity", css)
        self.assertIn("visibility:hidden;animation:mbar .9s .8s", css)
        self.assertIn(".main.busy.seen::after{animation:mbar2 .9s 4s", css)
        got = self.run_js('await visit("w2:p0");await visit("w1:p0");go("/s/w2:p0",true,null);await flush();go("/s/w3:p0",true,null);await flush()')
        self.assertTrue(got["busy"] and not got["seen"])   # 接着去一条没存过的：不沿用上一条的宽限

    def test_uncached_session_still_waits_for_board(self):
        got = self.run_js('''go("/s/w3:p0",true,null);await flush()''')
        self.assertEqual(got["main"], "w1:p0")
        self.assertTrue(got["busy"])

    def test_preload_fetches_rail_sessions_one_by_one(self):
        got = self.run_js('''var rows=["w1:p0","w4:p0","w5:p0"].map(p=>({dataset:{pid:p}}));
sl={querySelectorAll:()=>rows,addEventListener(){},querySelector:()=>null};P="w1:p0";document.hidden=false;
preload();await flush();var c1=calls.filter(u=>u.indexOf("part=main")>-1).length;gate["w4:p0"].ok();await flush();
jobs.filter(j=>j.at>=now+350).forEach(j=>j.f());await flush();main.dataset.c1=c1''')
        part = [u for u in got["calls"] if "part=main" in u]
        self.assertEqual(part, ["/s/w4%3Ap0?part=main", "/s/w5%3Ap0?part=main"])  # 跳过当前会话、逐个取

    def test_hover_prefetch_makes_first_click_instant(self):
        got = self.run_js('''now=100000;await visit("w1:p0");warm({dataset:{pid:"w6:p0"}});
jobs.filter(j=>j.at<=now+150).forEach(j=>j.f());await flush();gate["w6:p0"].ok();await flush();
warm({dataset:{pid:"w1:p0"}});warm({dataset:{pid:"w6:p0"}});jobs.filter(j=>j.at<=now+150).forEach(j=>j.f());await flush();
go("/s/w6:p0",true,null);await flush()''')
        part = [u for u in got["calls"] if "w6" in u and "part=main" in u]
        self.assertEqual(len(part), 2)                     # 悬停取一次（20 秒内再悬停不重取）+ 点下去取新的
        self.assertNotIn("/s/w6%3Ap0/m?warm=1", got["calls"])
        self.assertEqual(got["main"], "w6:p0")             # 看板还没回第二次，已用悬停取到的首包秒显
        self.assertTrue(got["busy"])


if __name__ == "__main__":
    unittest.main()
